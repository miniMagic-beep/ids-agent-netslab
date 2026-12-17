"""Investigation agent: one LLM, two tools (intrusion detector, traffic inspector), one LangGraph loop.

How an investigation runs
-------------------------
0. The harness runs the detector first and gives its result (with an evidence ID) to the LLM.
1. The LLM decides which tool to call next, and with which arguments.
2. The harness runs the tool, gives the result an evidence ID, and sends it back to the LLM.
3. Steps 1-2 repeat until the LLM stops asking for tools (no budgets for now).
4. The LLM writes a structured final assessment that cites evidence IDs.
5. The harness validates the assessment and saves everything to runs/<config>/<investigation-id>/.

The LLM only decides and writes. The harness (this file) owns everything that must be
trustworthy: evidence IDs, retries, caching, the trace and validation.

Reading order of this file
--------------------------
    1. Settings and prompts       what the LLM is told
    2. Final assessment format    what the LLM must return
    3. LLM connection             DeepSeek (dev) or a local Ollama model
    4. Investigation record       evidence store, counters, trace files
    5. The graph                  the five nodes and how they connect
    6. Validator                  checks on the final assessment
    7. Command line               python -m src.agent.main_agent --case C002

Usage
-----
    python -m src.agent.main_agent --case C002                 # run one investigation
    python -m src.agent.main_agent --case C002 --show-llm      # ... and print the raw prompts and replies
    python -m src.agent.main_agent --show runs/main_agent/<run-id>    # print the raw prompts of an earlier run
    python -m src.agent.main_agent --list                      # list the case IDs
"""
import argparse
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal, TypedDict

import yaml
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

from src.agent.flow_source import flow_from_case
from src.tools.common import ToolError, cases
from src.tools.detect import run_detector
from src.tools.flow import Flow
from src.tools.inspect import inspect_traffic


# =============================================================================
# 1. Settings and prompts
# =============================================================================

# Tools the agent may call: name -> plain Python function (see src/tools/).
AVAILABLE_TOOLS = {
    'run_detector': run_detector,
    'inspect_traffic': inspect_traffic,
}


# The arguments the LLM may choose for each tool. `flow` is not one of them: the harness passes it.
class RunDetectorArgs(BaseModel):
    """The LLM passes nothing: the harness adds the flow under investigation."""


class InspectTrafficArgs(BaseModel):
    """The LLM picks which likelihoods to see; the harness adds the flow."""
    type: Literal['bruteforce', 'ddos', 'dos', 'probe', 'web', 'all'] | None = Field(
        None, description="None: benign only; an attack class: benign and that attack; 'all': benign and every attack class")
    fields: list[str] | None = Field(None, description='fields to report; default: the most informative')
    top_k: int = Field(6, ge=1, le=19, description='how many fields to report when fields is not given')

LLM_ARGS = {
    'run_detector': RunDetectorArgs,
    'inspect_traffic': InspectTrafficArgs,
}

# The first user message of every investigation.
FIRST_MESSAGE = 'Investigate case {case_id}.'

# Sent when it is time to write the final answer.
FINALIZE_INSTRUCTION = (
    'Write the final assessment now, using only the evidence collected so far. '
    'Case ID: {case_id}. Evidence IDs you may cite: {evidence_ids}.'
)


def load_system_prompt(config):
    """Read the system prompt file and fill in the decision thresholds from the config."""
    policy = config['policy']
    text = Path(config['prompt']).read_text()
    text = text.replace('{attack_min_score}', str(policy['attack_min_score']))
    text = text.replace('{attack_min_margin}', str(policy['attack_min_margin']))
    return text


# =============================================================================
# 2. Final assessment format (the LLM must fill in exactly these fields)
# =============================================================================

class Finding(BaseModel):
    claim: str = Field(description='one factual statement, numbers copied from the evidence')
    evidence_ids: list[str] = Field(description='evidence IDs that support the claim')


class Assessment(BaseModel):
    case_id: str
    decision: Literal['benign', 'attack', 'insufficient_evidence']
    suspected_class: str | None = Field(None, description='attack class, only when decision is attack')
    severity: Literal['none', 'low', 'medium', 'high']
    key_findings: list[Finding]
    alternatives: list[str] = Field(description='plausible other explanations')
    limitations: list[str]
    recommended_response: str
    confidence: Literal['low', 'medium', 'high'] = Field(
        description='confidence in this assessment, separate from the detector score')


# =============================================================================
# 3. LLM connection
# =============================================================================

def load_dotenv(path='.env'):
    """Copy KEY=value lines from .env into the environment. Variables already set are kept."""
    env_file = Path(path)
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"\''))


def make_llm(config):
    """Create the chat model named in the config."""
    load_dotenv()
    settings = config['llm']

    if settings['provider'] == 'deepseek':          # hosted API, for development only
        from langchain_openai import ChatOpenAI
        api_key = os.environ.get(settings['api_key_env'])
        if not api_key:
            raise SystemExit(f'{settings["api_key_env"]} is empty: add it to .env or set it in your shell')
        return ChatOpenAI(model=settings['model'], base_url=settings['base_url'],
                          api_key=api_key, temperature=settings['temperature'])

    if settings['provider'] == 'ollama':            # local model, required for the submission
        from langchain_ollama import ChatOllama
        return ChatOllama(model=settings['model'], temperature=settings['temperature'], reasoning=False)

    raise SystemExit(f'unknown llm provider {settings["provider"]!r}')


# =============================================================================
# 4. Investigation record: evidence, counters and trace files for one run
# =============================================================================

def now():
    return datetime.now(timezone.utc).isoformat()


def message_to_dict(message):
    """A LangChain message as plain JSON: role, text, and any tool calls or tool-call ID."""
    result = {'role': message.type, 'content': message.content}
    if getattr(message, 'tool_calls', None):
        result['tool_calls'] = [{'id': call['id'], 'name': call['name'], 'args': call['args']}
                                for call in message.tool_calls]
    if getattr(message, 'tool_call_id', None):
        result['tool_call_id'] = message.tool_call_id
    return result


class Investigation:
    """Everything the harness records about one investigation.

    Files written to runs/<config>/<investigation-id>/:
        trace.jsonl       one line per event (LLM call, tool call, validation)
        llm_calls.jsonl   the exact prompt and raw reply of every LLM call
        conversation.json the whole conversation once, in order (system prompt ... final reply)
        assessment.json   the final assessment
        validation.json   the validator's result
    """

    def __init__(self, case_id, config):
        self.case_id = case_id
        self.config = config
        self.id = f'{case_id}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}'
        self.folder = Path(config['runs_dir']) / self.id
        self.folder.mkdir(parents=True, exist_ok=True)
        self.trace_path = self.folder / 'trace.jsonl'
        self.start_time = time.time()

        self.evidence = {}               # evidence ID -> {tool, args, call_id, result}
        self.cache = {}                  # (tool, args) -> evidence ID of the first identical call
        self.successes_per_tool = {}     # tool name -> number of successful calls
        self.failures = []               # failed tool calls
        self.incomplete_reasons = []     # why the investigation is incomplete, if it is

        self.tool_call_count = 0
        self.llm_call_count = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def seconds_elapsed(self):
        return time.time() - self.start_time

    # ---- writing the trace ----------------------------------------------------

    def log(self, **event):
        """Append one event to trace.jsonl."""
        event = {'investigation_id': self.id, 'timestamp': now(), **event}
        with self.trace_path.open('a') as f:
            f.write(json.dumps(event, default=str) + '\n')

    def log_llm_call(self, node, prompt, reply, tools_offered=None, output_schema=None):
        """Record one LLM call: a summary in trace.jsonl, the full prompt and reply in llm_calls.jsonl."""
        usage = getattr(reply, 'usage_metadata', None) or {}
        self.llm_call_count += 1
        self.tokens_in += usage.get('input_tokens', 0)
        self.tokens_out += usage.get('output_tokens', 0)
        llm_call_id = f'llm-{self.llm_call_count:02d}'

        full_record = {
            'llm_call_id': llm_call_id,
            'node': node,
            'model': self.config['llm']['model'],
            'timestamp': now(),
            'tools_offered': tools_offered,
            'output_schema': output_schema,
            'prompt': [message_to_dict(m) for m in prompt],
            'response': message_to_dict(reply),
            'response_metadata': getattr(reply, 'response_metadata', None),
            'usage': usage,
        }
        with (self.folder / 'llm_calls.jsonl').open('a') as f:
            f.write(json.dumps(full_record, default=str) + '\n')

        self.log(event='llm_call', llm_call_id=llm_call_id, node=node,
                 input_tokens=usage.get('input_tokens'), output_tokens=usage.get('output_tokens'),
                 tool_calls=[call['name'] for call in getattr(reply, 'tool_calls', None) or []],
                 full_record='llm_calls.jsonl')

    # ---- running tools ----------------------------------------------------------

    def call_tool(self, tool_name, args, flow):
        """Run one tool call requested by the LLM and return what the LLM gets back.

        - unknown tool                -> error message to the LLM
        - same tool + args as before  -> cached result, marked with where it came from
        - invalid input (bad case ID) -> error message to the LLM, no retry
        - unexpected crash            -> retried once, then reported as failed
        - success                     -> result stored under a new evidence ID
        """
        self.tool_call_count += 1
        call_id = f'call-{self.tool_call_count:02d}'
        event = {'event': 'tool_call', 'call_id': call_id, 'tool': tool_name, 'args': args}

        if tool_name not in AVAILABLE_TOOLS:
            self.log(**event, status='invalid_tool', error=f'no tool named {tool_name}')
            return {'error': f'no tool named {tool_name}; available: {list(AVAILABLE_TOOLS)}'}

        cache_key = (tool_name, json.dumps(args, sort_keys=True))
        if cache_key in self.cache:
            evidence_id = self.cache[cache_key]
            self.log(**event, status='ok', cached=True, cached_from=evidence_id,
                     evidence_ids=[evidence_id], duration_ms=0)
            return {'evidence_id': evidence_id, 'cached': True,
                    'result': self.evidence[evidence_id]['result']}

        for attempt in (1, 2):
            started = time.time()
            try:
                result = AVAILABLE_TOOLS[tool_name](flow=flow, **args)   # flow from the harness, args from the LLM
            except (ToolError, TypeError) as error:          # the LLM sent bad arguments
                self._record_failure(event, attempt, started, 'invalid_input', str(error))
                return {'error': str(error)}
            except Exception as error:                       # the tool itself crashed
                self._record_failure(event, attempt, started, 'error', repr(error))
                continue                                     # try once more

            evidence_id = self._store_evidence(tool_name, args, call_id, result)
            self.cache[cache_key] = evidence_id
            self.log(**event, attempt=attempt, status='ok', cached=False, evidence_ids=[evidence_id],
                     duration_ms=milliseconds_since(started), result=result)
            return {'evidence_id': evidence_id, 'result': result}

        return {'error': f'{tool_name} failed twice; continue without it'}

    def _store_evidence(self, tool_name, args, call_id, result):
        """Give a tool result its evidence ID, e.g. EV-<investigation>-run_detector-1."""
        number = self.successes_per_tool.get(tool_name, 0) + 1
        self.successes_per_tool[tool_name] = number
        evidence_id = f'EV-{self.id}-{tool_name}-{number}'
        self.evidence[evidence_id] = {'tool': tool_name, 'args': args, 'call_id': call_id, 'result': result}
        return evidence_id

    def _record_failure(self, event, attempt, started, status, error):
        self.log(**event, attempt=attempt, status=status, error=error,
                 duration_ms=milliseconds_since(started))
        self.failures.append({'call_id': event['call_id'], 'tool': event['tool'], 'error': error})

    def missing_required_tools(self):
        """Required tools that have not succeeded even once."""
        return [tool for tool in self.config['required_tools'] if tool not in self.successes_per_tool]

    def save_json(self, filename, data):
        (self.folder / filename).write_text(json.dumps(data, indent=2))


def milliseconds_since(started):
    return round((time.time() - started) * 1000, 1)


# =============================================================================
# 5. The graph
#
#    START -> agent --(LLM asked for a tool)--> tools --> agent ...
#               |
#               +--(no tool requested)--> finalize -> validate -> END
# =============================================================================

class State(TypedDict):
    """The data passed from node to node."""
    messages: Annotated[list, add_messages]     # the conversation; LangGraph appends new messages
    flow: Flow                                  # the flow under investigation; never sent to the LLM
    assessment: dict | None                     # filled in by the finalize node


class InvestigationAgent:
    """The four graph nodes and the one routing decision, for one investigation."""

    def __init__(self, investigation, llm):
        self.investigation = investigation
        self.config = investigation.config
        self.system_prompt = load_system_prompt(self.config)

        tools = [StructuredTool.from_function(AVAILABLE_TOOLS[name], args_schema=LLM_ARGS[name])
                 for name in self.config['tools']]
        self.llm = llm
        self.llm_with_tools = llm.bind_tools(tools)
        self.tool_definitions = [convert_to_openai_tool(t) for t in tools]   # as the API receives them

    # ---- nodes --------------------------------------------------------------------

    def detector(self, state):
        """Run the detector before the LLM starts. The harness makes this call, not the LLM.

        It goes through call_tool like any LLM tool call, so it gets an evidence ID, a trace
        line, the retry and the cache. The result is sent as a HumanMessage: a ToolMessage is
        only allowed as the answer to a tool call the LLM made itself.
        """
        content = self.investigation.call_tool('run_detector', {}, state['flow'])
        message = HumanMessage('Detector result (run by the system):\n' + json.dumps(content))
        return {'messages': [message]}

    def agent_node(self, state):
        """Ask the LLM what to do next: call a tool, or stop."""
        prompt = [SystemMessage(self.system_prompt)] + state['messages']
        reply = self.llm_with_tools.invoke(prompt)
        self.investigation.log_llm_call('agent', prompt, reply, tools_offered=self.tool_definitions)
        return {'messages': [reply]}

    def tools_node(self, state):
        """Run every tool call the LLM asked for, and answer each one."""
        answers = []
        for tool_call in state['messages'][-1].tool_calls:
            content = self.investigation.call_tool(tool_call['name'], tool_call['args'], state['flow'])
            answers.append(ToolMessage(json.dumps(content), tool_call_id=tool_call['id'],
                                       name=tool_call['name']))
        return {'messages': answers}

    def finalize_node(self, state):
        """Ask the LLM for the structured final assessment, using only the evidence collected."""
        inv = self.investigation
        evidence_ids = ', '.join(inv.evidence) or '(none: no evidence was collected)'
        instruction = HumanMessage(FINALIZE_INSTRUCTION.format(case_id=inv.case_id,
                                                               evidence_ids=evidence_ids))
        prompt = [SystemMessage(self.system_prompt)] + state['messages'] + [instruction]

        # The assessment comes back as a tool call. The default ('json_schema') is OpenAI-only:
        # DeepSeek ignores it and may wrap the JSON in ``` fences, which crashes the parser.
        structured_llm = self.llm.with_structured_output(Assessment, method='function_calling',
                                                         include_raw=True)
        output = structured_llm.invoke(prompt)
        inv.log_llm_call('finalize', prompt, output['raw'], output_schema=Assessment.model_json_schema())
        # The finalize prompt holds the whole conversation; add the reply and save it once, in order.
        inv.save_json('conversation.json', [message_to_dict(m) for m in prompt + [output['raw']]])
        if output['parsed'] is None:
            raise RuntimeError(f'LLM returned no valid assessment: {output.get("parsing_error")}')

        # The harness, not the LLM, decides whether the investigation is complete.
        missing = inv.missing_required_tools()
        if missing:
            inv.incomplete_reasons.append(f'required tools never succeeded: {missing}')
        assessment = output['parsed'].model_dump()
        assessment['incomplete'] = bool(inv.incomplete_reasons)
        assessment['incomplete_reasons'] = inv.incomplete_reasons
        return {'assessment': assessment}

    def validate_node(self, state):
        """Check the assessment and save the output files."""
        inv = self.investigation
        validation = validate_assessment(state['assessment'], inv)
        inv.save_json('assessment.json', state['assessment'])
        inv.save_json('validation.json', validation)
        inv.log(event='validation', **validation)
        return {}

    # ---- routing decisions ------------------------------------------------------------

    def after_agent(self, state):
        """Did the LLM ask for a tool? Then run it. Otherwise write the final answer."""
        last_message = state['messages'][-1]
        return 'tools' if getattr(last_message, 'tool_calls', None) else 'finalize'



##This code builds the langgraph graph 
def build_graph(investigation, llm):
    """Connect the nodes into a LangGraph graph (drawn in docs/agent_graph.png)."""
    agent = InvestigationAgent(investigation, llm)
    graph = StateGraph(State)

    graph.add_node('detector', agent.detector)
    graph.add_node('agent', agent.agent_node)
    graph.add_node('tools', agent.tools_node)
    graph.add_node('finalize', agent.finalize_node)
    graph.add_node('validate', agent.validate_node)

    graph.add_edge(START, 'detector')
    graph.add_edge('detector', 'agent')
    graph.add_conditional_edges('agent', agent.after_agent, ['tools', 'finalize'])
    graph.add_edge('tools', 'agent')                     # tool results always go back to the LLM
    graph.add_edge('finalize', 'validate')
    graph.add_edge('validate', END)
    return graph.compile()


# =============================================================================
# 6. Validator
# =============================================================================

def validate_assessment(assessment, investigation):
    """Check the final assessment against what the harness actually recorded.

    Checks: required tools succeeded; case ID matches; every cited evidence ID exists;
    every finding cites something; the decision follows the policy in the config.
    Not yet checked: whether numbers inside claims match the evidence.
    """
    inv = investigation
    issues = []

    # Required tools
    missing = inv.missing_required_tools()
    if missing:
        issues.append(f'required tools did not succeed: {missing}')
    if assessment['case_id'] != inv.case_id:
        issues.append(f'case_id mismatch: {assessment["case_id"]} != {inv.case_id}')

    # Citations
    findings = assessment['key_findings']
    cited_ids = [eid for finding in findings for eid in finding['evidence_ids']]
    unknown_ids = sorted({eid for eid in cited_ids if eid not in inv.evidence})
    findings_without_citation = [f['claim'] for f in findings if not f['evidence_ids']]
    if unknown_ids:
        issues.append(f'cited evidence IDs that do not exist: {unknown_ids}')
    if findings_without_citation:
        issues.append(f'{len(findings_without_citation)} finding(s) without an evidence ID')

    # Decision policy
    issues += check_decision_policy(assessment, inv)

    return {
        'valid': not issues,
        'issues': issues,
        'required_tools_ok': not missing,
        'cited_ids': len(cited_ids),
        'resolved_ids': sum(eid not in unknown_ids for eid in cited_ids),
        'tool_calls': inv.tool_call_count,
        'llm_calls': inv.llm_call_count,
        'tokens_in': inv.tokens_in,
        'tokens_out': inv.tokens_out,
        'elapsed_s': round(inv.seconds_elapsed(), 2),
        'note': 'validator: numbers inside claims are not yet checked against the evidence',
    }


def check_decision_policy(assessment, investigation):
    """'attack' or 'benign' only when the detector is confident about that answer."""
    policy = investigation.config['policy']
    decision = assessment['decision']

    detector_results = [e['result'] for e in investigation.evidence.values()
                        if e['tool'] == 'run_detector']
    if not detector_results:
        if decision != 'insufficient_evidence':
            return [f'policy: decision {decision!r} with no detector evidence']
        return []

    detector = detector_results[-1]
    predicted = detector['predicted_class']
    confident = (detector['score'] >= policy['attack_min_score']
                 and detector['margin_top1_top2'] >= policy['attack_min_margin'])

    issues = []
    if decision == 'attack':
        if not confident or predicted == 'benign':
            issues.append('policy: "attack" while the detector is not confident about an attack class')
        if assessment['suspected_class'] != predicted:
            issues.append(f'suspected_class {assessment["suspected_class"]} != detector {predicted}')
    if decision == 'benign' and (not confident or predicted != 'benign'):
        issues.append('policy: "benign" while the detector is not confident about benign')
    return issues


# =============================================================================
# 7. Command line
# =============================================================================

def show_llm_calls(path):
    """Print every LLM call of a run: the messages sent and the raw reply."""
    def print_tool_calls(message):
        for call in message.get('tool_calls', []):
            print(f'  -> tool call {call["id"]}: {call["name"]}({json.dumps(call["args"])})')

    for line in Path(path).read_text().splitlines():
        record = json.loads(line)
        print(f'\n{"=" * 30} {record["llm_call_id"]} ({record["node"]}, {record["model"]}) {"=" * 30}')
        if record['tools_offered']:
            print('[tools offered]', ', '.join(t['function']['name'] for t in record['tools_offered']))
        if record['output_schema']:
            print('[output schema]', record['output_schema']['title'])

        for message in record['prompt']:
            answers = f' (answers {message["tool_call_id"]})' if 'tool_call_id' in message else ''
            print(f'\n--- {message["role"]}{answers}')
            print(message['content'])
            print_tool_calls(message)

        usage = record['usage']
        print(f'\n>>> RESPONSE ({usage.get("input_tokens")} in / {usage.get("output_tokens")} out tokens)')
        print(record['response']['content'] or '(no text)')
        print_tool_calls(record['response'])


def main():
    parser = argparse.ArgumentParser(description='Run the investigation agent on one case.')
    parser.add_argument('--case', help='case ID, e.g. C002 (test-split cases in artifacts/cases.parquet)')
    parser.add_argument('--config', default='configs/main_agent.yaml')
    parser.add_argument('--list', action='store_true', help='list available case IDs')
    parser.add_argument('--show-llm', action='store_true', help='print the raw prompts and replies after the run')
    parser.add_argument('--show', metavar='RUN_DIR', help='print the raw prompts and replies of an earlier run')
    args = parser.parse_args()

    if args.show:
        show_llm_calls(Path(args.show) / 'llm_calls.jsonl')
        return
    if args.list or not args.case:
        print('cases:', ', '.join(cases().index))
        return

    # Load the flow ONCE, here. This is the only place the agent reads stored records.
    try:
        flow = flow_from_case(args.case)
    except ValueError as error:                      # unknown case, or a record that fails Flow validation
        raise SystemExit(f'cannot load the flow: {error}')

    config = yaml.safe_load(open(args.config))
    investigation = Investigation(args.case, config)
    investigation.log(event='start', case_id=args.case, flow=flow.model_dump(mode='json'),
                      config=args.config, llm=config['llm']['model'])

    graph = build_graph(investigation, make_llm(config))
    first_message = HumanMessage(FIRST_MESSAGE.format(case_id=args.case))
    final_state = graph.invoke({'messages': [first_message], 'flow': flow, 'assessment': None})
    
    if args.show_llm:
        show_llm_calls(investigation.folder / 'llm_calls.jsonl')
        print('\n' + '=' * 70)
    print(json.dumps(final_state['assessment'], indent=2))
    print('\nvalidation:', (investigation.folder / 'validation.json').read_text())
    print(f'outputs in {investigation.folder}/')


if __name__ == '__main__':
    main()
