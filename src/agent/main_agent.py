"""Investigation agent: one LLM, two tools (intrusion detector, traffic inspector), one LangGraph loop.

How an investigation runs
-------------------------
0. The harness runs the detector first and gives its result (with an evidence ID) to the LLM.
1. The LLM decides which tool to call next, and with which arguments.
2. The harness runs the tool, gives the result an evidence ID, and sends it back to the LLM.
3. Steps 1-2 repeat until the LLM stops asking for tools, or the budget runs out (configs: budget:).
   Before the last two turns the LLM gets a warning; when the budget is used up it goes to step 4.
4. The LLM writes a structured final assessment that cites evidence IDs.
5. The harness validates the assessment and saves everything to runs/<config>/<investigation-id>/.
6. The harness writes report.md from the assessment and validation (code only, no LLM call).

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
    7. Report                     report.md built from the assessment (no LLM)
    8. Command line               python -m src.agent.main_agent --case C002

Usage
-----
    python -m src.agent.main_agent --case C002                 # run one investigation
    python -m src.agent.main_agent --case C002 --batch knowledge   # ... into runs/main_agent/<date>_<time>_<model>_knowledge/
    python -m src.agent.run_batch --batch rerun                # all 12 cases, 4 at a time, one shared folder
    python -m src.agent.main_agent --case C002 --show-llm      # ... and print the raw prompts and replies
    python -m src.agent.main_agent --show runs/main_agent/<run-id>    # print the raw prompts of an earlier run
    python -m src.agent.main_agent --list                      # list the case IDs
"""
import argparse
import hashlib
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
from src.tools.explain import explain_prediction
from src.tools.retrieve_knowledge import KNOWLEDGE_FILE, retrieve_knowledge


# =============================================================================
# 1. Settings and prompts
# =============================================================================

# Tools the agent may call: name -> plain Python function (see src/tools/).
AVAILABLE_TOOLS = {
    'run_detector': run_detector,
    'inspect_traffic': inspect_traffic,
    'explain_prediction': explain_prediction,
    'retrieve_knowledge': retrieve_knowledge,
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


class ExplainPredictionArgs(BaseModel):
    """The LLM picks which class to explain; the harness adds the flow."""
    target_class: Literal['benign', 'bruteforce', 'ddos', 'dos', 'probe', 'web'] | None = Field(
        None, description="class to explain; default: the class the detector predicted")
    top_k: int = Field(6, ge=1, le=20, description='how many features to report')


class RetrieveKnowledgeArgs(BaseModel):
    """The LLM writes the query; the harness adds max_chars and the library path from the config."""
    query: str = Field(description='plain description of the observed traffic; never a class name')
    k: int = Field(3, ge=1, le=10, description='how many passages to return, best match first')


LLM_ARGS = {
    'run_detector': RunDetectorArgs,
    'inspect_traffic': InspectTrafficArgs,
    'explain_prediction': ExplainPredictionArgs,
    'retrieve_knowledge': RetrieveKnowledgeArgs,
}

# The first user message of every investigation.
FIRST_MESSAGE = 'Investigate case {case_id}.'

# Sent when it is time to write the final answer.
FINALIZE_INSTRUCTION = (
    'Write the final assessment now, using only the evidence collected so far. '
    'Case ID: {case_id}. Evidence IDs you may cite: {evidence_ids}.'
)

# Sent by the budget_warning node before the last two agent turns (see Investigation.turns_left).
BUDGET_WARNING = {
    2: ('Budget: the investigation is about to end. You have 2 turns left, including this one. '
        'Collect only the most important missing evidence, then finish.'),
    1: ('Budget: this is your last turn. A tool you request now will still run, but you will get '
        'no further turn: the final assessment will then be written from the evidence collected so far.'),
}

# Added by Claude (2026-12-19): sent when the validator rejected the last assessment and the graph
# goes back to finalize (see after_validate). The previous assessment is included so the LLM fixes it
# rather than starting over.
REWRITE_INSTRUCTION = (
    'Your previous final assessment failed validation. Rewrite it and fix these issues:\n{issues}\n\n'
    'Previous assessment:\n{previous}\n\n'
    'Keep everything that was correct. Cite only evidence IDs from the list above.'
)

# Validator issues a rewrite cannot fix (the evidence is missing, not the wording): no rewrite for these.
UNFIXABLE_ISSUE_PREFIXES = ('required tools did not succeed',)

# Put before FINALIZE_INSTRUCTION when the budget ended the investigation, not the LLM.
BUDGET_EXHAUSTED_NOTE = (
    'The investigation budget is used up ({exhausted_by}): the investigation was stopped by the system, '
    'not because you finished. No more tools can be called. Under limitations, name the evidence you '
    'could not collect. '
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


class KnowledgeCheck(BaseModel):
    matches_detector: Literal['matches', 'partial', 'conflicts', 'not_checked'] = Field(
        description='do the returned passages have the detector\'s class? not_checked: no passages or failed call')
    passage_ids: list[str] = Field(description='passage IDs compared, e.g. MITRE-T1498-01')
    reason: str = Field(description='one sentence')


class Assessment(BaseModel):
    case_id: str
    decision: Literal['benign', 'attack', 'insufficient_evidence']
    # Changed by Claude (2026-12-18): required, fixed values, 'none' instead of null. With the old
    # `str | None = None` the field was not in the schema's `required` list, so Ollama's grammar let
    # qwen3.5:9b skip it: suspected_class was missing in 12/12 runs (10 attacks became invalid).
    suspected_class: Literal['none', 'bruteforce', 'ddos', 'dos', 'probe', 'web'] = Field(
        description="the attack class when decision is attack, otherwise 'none'")
    severity: Literal['none', 'low', 'medium', 'high']
    key_findings: list[Finding]
    alternatives: list[str] = Field(description='plausible other explanations')
    limitations: list[str]
    recommended_response: str
    knowledge_check: KnowledgeCheck = Field(
        description='retrieved reference passages compared with the detector\'s class')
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
        # Changed by Claude (2026-12-19): num_ctx, seed, keep_alive and base_url were in the configs but
        # never passed on, so Ollama used its own defaults. Settings missing from a config stay at Ollama's.
        optional = {key: settings[key] for key in ('num_ctx', 'seed', 'keep_alive', 'base_url') if key in settings}
        return ChatOllama(model=settings['model'], temperature=settings['temperature'], reasoning=False,
                          **optional)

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

    Files written to <runs_dir>/<batch folder>/<investigation-id>/, e.g.
    runs/main_agent/2026-12-18_0917_deepseek-chat_rerun/C012-20261218-091736-6a0d/:
        trace.jsonl       one line per event (LLM call, tool call, validation)
        llm_calls.jsonl   the exact prompt and raw reply of every LLM call
        conversation.json the whole conversation once, in order (system prompt ... final reply)
        assessment.json   the final assessment
        validation.json   the validator's result
        report.md         human-readable report built from assessment + validation
    """

    def __init__(self, case_id, config, batch=None, batch_started=None):
        self.case_id = case_id
        self.config = config
        self.id = f'{case_id}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}'
        self.folder = Path(config['runs_dir']) / batch_folder_name(config, batch, batch_started) / self.id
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
        self.last_turn_tokens = 0        # input + output tokens of the last agent call (budget estimate)
        self.agent_turns = 0             # agent LLM calls so far (budget estimate of seconds per turn)
        self.budget_exhausted = False    # set by budget_check when the budget, not the LLM, ended the loop
        self.budget_exhausted_by = []    # which limits ran out, e.g. ['max_tokens']
        self.rewrites = 0                # finalize calls repeated because validation failed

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
        if node == 'agent':
            self.agent_turns += 1
            self.last_turn_tokens = usage.get('input_tokens', 0) + usage.get('output_tokens', 0)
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
                # args from the LLM; harness arguments (flow, config settings) win over them
                result = AVAILABLE_TOOLS[tool_name](**{**args, **self.harness_args(tool_name, flow)})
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

    def harness_args(self, tool_name, flow):
        """Arguments the harness adds to a tool call. The LLM never sees or sets them."""
        if tool_name == 'retrieve_knowledge':                # searches the library, not the flow
            knowledge = self.config.get('knowledge') or {}
            return {'path': knowledge.get('path') or KNOWLEDGE_FILE, 'max_chars': knowledge.get('max_chars')}
        return {'flow': flow}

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

    def turns_left(self):
        """How many more agent turns the budget allows: the smallest over the limits; None = no budget.
        One LLM call is always kept back for finalize, which sends the whole conversation once more.

        max_tool_calls  each agent turn uses at least one tool call (run_detector counts too)
        max_llm_calls   every agent turn and the finalize call count
        max_tokens      the next turn is estimated to cost what the last agent call cost;
                        no estimate before the first agent call
        max_wall_s      the next turn is estimated to take the average time of a turn so far
                        (LLM call + tools); no estimate before the first agent call. A check runs
                        only between turns: one slow LLM call can still go past the limit.
        """
        estimates = self.turns_left_per_limit()
        return min(estimates.values()) if estimates else None

    def turns_left_per_limit(self):
        """Turns left for each configured limit, e.g. {'max_tool_calls': 6, 'max_tokens': 2}."""
        budget = self.config.get('budget') or {}
        estimates = {}
        if budget.get('max_tool_calls') is not None:
            estimates['max_tool_calls'] = budget['max_tool_calls'] - self.tool_call_count
        if budget.get('max_llm_calls') is not None:
            estimates['max_llm_calls'] = budget['max_llm_calls'] - self.llm_call_count - 1
        if budget.get('max_tokens') is not None and self.last_turn_tokens:
            remaining = budget['max_tokens'] - (self.tokens_in + self.tokens_out)
            estimates['max_tokens'] = remaining // self.last_turn_tokens - 1
        if budget.get('max_wall_s') is not None and self.agent_turns:
            remaining = budget['max_wall_s'] - self.seconds_elapsed()
            seconds_per_turn = self.seconds_elapsed() / self.agent_turns
            estimates['max_wall_s'] = int(remaining // seconds_per_turn) - 1
        return estimates

    def save_json(self, filename, data):
        (self.folder / filename).write_text(json.dumps(data, indent=2))


def batch_folder_name(config, batch=None, started=None):
    """<date>_<time>_<model>[_<batch>], e.g. 2026-12-18_0917_deepseek-chat_rerun.

    started: when the batch started, as 'YYYY-MM-DD_HHMM'. src/agent/run_batch.py passes the same
    value to every case of a batch, so they share one folder. A single run uses its own start time.
    """
    model = config['llm']['model'].replace(':', '-').replace('/', '-')   # qwen3.5:9b -> qwen3.5-9b
    name = f'{started or format(datetime.now(), "%Y-%m-%d_%H%M")}_{model}'
    return f'{name}_{batch}' if batch else name


def milliseconds_since(started):
    return round((time.time() - started) * 1000, 1)


# =============================================================================
# 5. The graph
#
#    START -> detector -> agent
#    agent          --(LLM asked for a tool)--> tools
#                   --(no tool requested)-----> finalize -> validate -> report -> END
#    validate       --after_validate--> finalize      (failed, rewrites left: rewrite with the reasons)
#                                   --> report        (valid, or no rewrites left)
#    tools          --budget_check--> agent            (budget left)
#                                 --> budget_warning   (1-2 turns left) -> agent
#                                 --> finalize         (budget used up)
# =============================================================================

class State(TypedDict):
    """The data passed from node to node."""
    messages: Annotated[list, add_messages]     # the conversation; LangGraph appends new messages
    flow: Flow                                  # the flow under investigation; never sent to the LLM
    assessment: dict | None                     # filled in by the finalize node
    validation: dict | None                     # filled in by the validate node


class InvestigationAgent:
    """The four graph nodes and the one routing decision, for one investigation."""

    def __init__(self, investigation, llm):
        self.investigation = investigation
        self.config = investigation.config
        self.system_prompt = load_system_prompt(self.config)
        # Added by Claude (2026-12-20), prompt v5: the decision rules are sent only with the finalize
        # instruction, not in the system prompt, so the agent turns do not start deciding early.
        # Optional: a config without finalize_rules (prompts v1-v4, compact) works as before.
        rules_file = self.config.get('finalize_rules')
        self.finalize_rules = Path(rules_file).read_text().strip() if rules_file else ''

        tools = [StructuredTool.from_function(AVAILABLE_TOOLS[name], args_schema=LLM_ARGS[name])
                 for name in self.config['tools']]
        self.llm = llm
        self.provider = self.config['llm']['provider']   # finalize_node picks the output method from it
        self.llm_with_tools = llm.bind_tools(tools)
        self.tool_definitions = [convert_to_openai_tool(t) for t in tools]   # as the API receives them

    # ---- nodes --------------------------------------------------------------------

    def detector(self, state):
        """Show the flow's main fields and run the detector before the LLM starts.
        The harness does both, not the LLM.

        The flow summary (Flow.summary) is stored as evidence so the LLM can cite it, and so it
        does not have to guess values like packet counts that inspect_traffic may not show.
        The detector goes through call_tool like any LLM tool call, so it gets an evidence ID, a
        trace line, the retry and the cache. Both are sent as one HumanMessage: a ToolMessage is
        only allowed as the answer to a tool call the LLM made itself.
        """
        inv = self.investigation
        summary = state['flow'].summary()
        summary_id = inv._store_evidence('flow_summary', {}, 'harness', summary)
        inv.log(event='flow_summary', evidence_ids=[summary_id], result=summary)
        flow_content = {'evidence_id': summary_id, 'result': summary}

        detector_content = inv.call_tool('run_detector', {}, state['flow'])
        message = HumanMessage('Flow under investigation (recorded by the system):\n' + json.dumps(flow_content)
                               + '\n\nDetector result (run by the system):\n' + json.dumps(detector_content))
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
        if self.finalize_rules:
            instruction.content += '\n\n' + self.finalize_rules
        if inv.budget_exhausted:                        # stopped by the budget, not by the LLM
            exhausted_by = ', '.join(inv.budget_exhausted_by)
            instruction.content = BUDGET_EXHAUSTED_NOTE.format(exhausted_by=exhausted_by) + instruction.content
        # Added by Claude (2026-12-18): constrained JSON output for Ollama.
        # Ollama: method='json_schema' sends the Assessment schema as Ollama's `format`. Ollama turns
        #   it into a grammar, so the model can only generate tokens that keep the JSON valid for the
        #   schema (no `true` where a Literal is required, no invented keys like `reasoning`). Without
        #   this, qwen3.5:9b crashed 12/12 runs on knowledge_check. The schema only constrains decoding,
        #   the model does not otherwise see it, so it is also put in the prompt (Ollama's advice).
        #   The reply is then plain JSON in `content`, not a tool call.
        # DeepSeek: keeps the tool call ('function_calling'); it ignores json_schema and may wrap the
        #   JSON in ``` fences, which crashes the parser.
        if self.provider == 'ollama':
            method = 'json_schema'
            instruction.content += ('\nReply with one JSON object that follows this JSON schema:\n'
                                    + json.dumps(Assessment.model_json_schema()))
        else:
            method = 'function_calling'
        prompt = [SystemMessage(self.system_prompt)] + state['messages'] + [instruction]

        # Added by Claude (2026-12-19): back here from validate because the assessment failed
        # validation (after_validate). Tell the LLM why, and show it what it wrote.
        validation = state.get('validation')
        if validation and not validation['valid']:
            inv.rewrites += 1
            inv.log(event='rewrite_requested', rewrite=inv.rewrites, issues=validation['issues'])
            previous = {k: v for k, v in state['assessment'].items() if k in Assessment.model_fields}
            prompt.append(HumanMessage(REWRITE_INSTRUCTION.format(
                issues='\n'.join(f'- {issue}' for issue in validation['issues']),
                previous=json.dumps(previous, indent=2))))

        structured_llm = self.llm.with_structured_output(Assessment, method=method, include_raw=True)
        output = structured_llm.invoke(prompt)
        inv.log_llm_call('finalize', prompt, output['raw'], output_schema=Assessment.model_json_schema())
        # The finalize prompt holds the whole conversation; add the reply and save it once, in order.
        inv.save_json('conversation.json', [message_to_dict(m) for m in prompt + [output['raw']]])
        if output['parsed'] is None:
            raise RuntimeError(f'LLM returned no valid assessment: {output.get("parsing_error")}')

        # The harness, not the LLM, decides whether the investigation is complete.
        # (a local list, so a rewrite does not add the same reason twice)
        missing = inv.missing_required_tools()
        incomplete_reasons = inv.incomplete_reasons + ([f'required tools never succeeded: {missing}']
                                                       if missing else [])
        assessment = output['parsed'].model_dump()
        assessment['incomplete'] = bool(incomplete_reasons)
        assessment['incomplete_reasons'] = incomplete_reasons
        # Owner's decision (2026-12-19): reaching the budget is a flag, not a reason for incomplete.
        # finalize still runs and writes a full assessment from the evidence collected so far.
        # (docs/CLAUDE.md §7 says to mark it incomplete: overruled here.)
        assessment['budget_exhausted'] = inv.budget_exhausted          # set by the harness, not the LLM
        assessment['budget_exhausted_by'] = inv.budget_exhausted_by
        return {'assessment': assessment}

    def validate_node(self, state):
        """Check the assessment and save the output files."""
        inv = self.investigation
        validation = validate_assessment(state['assessment'], inv)
        inv.save_json('assessment.json', state['assessment'])
        inv.save_json('validation.json', validation)
        inv.log(event='validation', **validation)
        return {'validation': validation}

    def report_node(self, state):
        """Write report.md next to the other output files. Built by code from the LLM's
        assessment and the validator's result: no LLM call, nothing is added or reworded."""
        inv = self.investigation
        report = render_report(state['assessment'], state['validation'], inv)
        (inv.folder / 'report.md').write_text(report)
        inv.log(event='report', file='report.md')
        return {}

    def budget_warning(self, state):
        """Tell the LLM its budget is running out, then the graph goes on to 'agent'.
        budget_check only routes here when 1 or 2 turns are left."""
        inv = self.investigation
        turns_left = inv.turns_left()                    # the same value budget_check just saw
        inv.log(event='budget_warning', turns_left=turns_left, tool_calls=inv.tool_call_count,
                tokens=inv.tokens_in + inv.tokens_out, elapsed_s=round(inv.seconds_elapsed(), 2))
        return {'messages': [HumanMessage(BUDGET_WARNING[turns_left])]}

    # ---- routing decisions ------------------------------------------------------------

    def after_agent(self, state):
        """Did the LLM ask for a tool? Then run it. Otherwise write the final answer."""
        last_message = state['messages'][-1]
        return 'tools' if getattr(last_message, 'tool_calls', None) else 'finalize'

    def after_validate(self, state):
        """Added by Claude (2026-12-19): did the assessment fail validation? Then send it back to
        finalize with the reasons, up to validation.max_rewrites times (config; default 1, 0 = off).
        Issues a rewrite cannot fix (missing required tools) go straight to the report."""
        validation = state['validation']
        max_rewrites = (self.config.get('validation') or {}).get('max_rewrites', 1)
        fixable = [issue for issue in validation['issues'] if not issue.startswith(UNFIXABLE_ISSUE_PREFIXES)]
        if fixable and self.investigation.rewrites < max_rewrites:
            return 'finalize'
        return 'report'

    def budget_check(self, state):
        """Before every agent call: is there budget for another LLM turn?
        Used on the edge after 'tools'."""
        turns_left = self.investigation.turns_left()     # None = no budget configured
        if turns_left is None or turns_left > 2:
            return 'agent'
        if turns_left > 0:                               # 2 = about to end, 1 = last turn
            return 'budget_warning'
        inv = self.investigation
        inv.budget_exhausted = True                      # finalize_node tells the LLM why it stops
        inv.budget_exhausted_by = [limit for limit, left in inv.turns_left_per_limit().items() if left <= 0]
        inv.log(event='budget_exhausted', exhausted_by=inv.budget_exhausted_by, tool_calls=inv.tool_call_count,
                tokens=inv.tokens_in + inv.tokens_out, elapsed_s=round(inv.seconds_elapsed(), 2))
        return 'finalize'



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
    graph.add_node('report', agent.report_node)
    graph.add_node('budget_warning', agent.budget_warning)

    # Every node has exactly one way out. budget_check runs after every tool round; not after the
    # detector, because the budget cannot be nearly used up before the first agent call.
    budget_routes = ['agent', 'budget_warning', 'finalize']
    graph.add_edge(START, 'detector')
    graph.add_edge('detector', 'agent')
    graph.add_conditional_edges('agent', agent.after_agent, ['tools', 'finalize'])   # tool requested or not
    graph.add_conditional_edges('tools', agent.budget_check, budget_routes)   # after every tool round, check the budget
    graph.add_edge('budget_warning', 'agent')            # the warning is always followed by an agent call
    graph.add_edge('finalize', 'validate')
    graph.add_conditional_edges('validate', agent.after_validate, ['finalize', 'report'])   # failed: rewrite
    graph.add_edge('report', END)
    # LangGraph stops a run after 25 steps by default (GraphRecursionError). One agent turn takes up
    # to 3 steps (budget_warning, agent, tools), so 10 tool calls can go past 25. The budget is the
    # real limit; this is only a safety net, e.g. for configs without a budget.
    return graph.compile().with_config(recursion_limit=100)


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
        'rewrites': inv.rewrites,          # finalize repeated after a failed validation
        'tokens_in': inv.tokens_in,
        'tokens_out': inv.tokens_out,
        'elapsed_s': round(inv.seconds_elapsed(), 2),
        'budget_exhausted': inv.budget_exhausted,
        'budget_exhausted_by': inv.budget_exhausted_by,
        # Added by Claude (2026-12-18): which model and prompt produced this run, so prompt
        # versions can be compared and re-run. prompt_sha256 identifies the exact prompt file.
        'model': inv.config['llm']['model'],
        'prompt_file': inv.config['prompt'],
        'prompt_version': inv.config.get('prompt_version'),
        'prompt_sha256': hashlib.sha256(Path(inv.config['prompt']).read_bytes()).hexdigest()[:12],
        'finalize_rules_file': inv.config.get('finalize_rules'),
        'finalize_rules_sha256': (hashlib.sha256(Path(inv.config['finalize_rules']).read_bytes()).hexdigest()[:12]
                                  if inv.config.get('finalize_rules') else None),
        'note': 'validator: numbers inside claims are not yet checked against the evidence',
    }


def check_decision_policy(assessment, investigation):
    """Check the decision against the policy mode in the config (policy.mode).

    detector_gate (default; prompts v1, v2): 'attack' or 'benign' only when the detector is
        confident about that answer, and the class must be the detector's.
    analyst (prompt v3): the agent decides. It may choose another class than the detector, but
        then a key finding must cite inspect_traffic or explain_prediction evidence.
    analyst_low_confidence (prompt v4): as analyst, and an answer that differs from the detector
        must also have confidence "low".
    """
    policy = investigation.config['policy']
    if policy.get('mode', 'detector_gate') == 'analyst':
        return check_analyst_policy(assessment, investigation)
    if policy['mode'] == 'analyst_low_confidence':
        return check_analyst_policy(assessment, investigation, low_confidence_override=True)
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
    elif assessment['suspected_class'] != 'none':
        issues.append(f'suspected_class {assessment["suspected_class"]} given for a {decision} decision')
    if decision == 'benign' and (not confident or predicted != 'benign'):
        issues.append('policy: "benign" while the detector is not confident about benign')
    return issues


# Added by Claude (2026-12-18): policy for prompt v3, where the agent is the decision-maker and
# the detector is one piece of evidence. No score thresholds; disagreeing with the detector is
# allowed, but only with cited evidence that does not come from the detector.
OVERRIDE_EVIDENCE_TOOLS = ('inspect_traffic', 'explain_prediction')


def check_analyst_policy(assessment, investigation, low_confidence_override=False):
    """low_confidence_override (prompt v4, added by Claude 2026-12-19): the agent still decides, but an
    answer that differs from the detector must have confidence "low". On the 100-case set (qwen3.5:27b,
    prompt v3) the agent overrode the detector 8 times and was right once."""
    decision, suspected = assessment['decision'], assessment['suspected_class']
    issues = []
    if decision == 'attack' and suspected == 'none':
        issues.append('policy: "attack" without an attack class')
    if decision != 'attack' and suspected != 'none':
        issues.append(f'suspected_class {suspected} given for a {decision} decision')
    if decision == 'insufficient_evidence':
        return issues

    detector_results = [e['result'] for e in investigation.evidence.values() if e['tool'] == 'run_detector']
    if not detector_results:
        return issues
    predicted = detector_results[-1]['predicted_class']
    answer = suspected if decision == 'attack' else 'benign'
    if answer != predicted:
        cited_tools = {investigation.evidence[eid]['tool']
                       for finding in assessment['key_findings'] for eid in finding['evidence_ids']
                       if eid in investigation.evidence}
        if not cited_tools & set(OVERRIDE_EVIDENCE_TOOLS):
            issues.append(f'policy: answer {answer} differs from detector {predicted} without citing '
                          f'inspect_traffic or explain_prediction evidence')
        if low_confidence_override and assessment['confidence'] != 'low':
            issues.append(f'policy: answer {answer} differs from detector {predicted}: confidence must be '
                          f'"low", not {assessment["confidence"]!r}')
    return issues


# =============================================================================
# 7. Report: report.md, filled in from the assessment (no LLM call)
# =============================================================================

def render_report(assessment, validation, investigation):
    """The final assessment as Markdown. Every sentence comes from the LLM's assessment or the
    harness's records; this function only lays it out."""
    inv = investigation
    a, v = assessment, validation

    def cite(evidence_id):
        """`EV-...` plus the tool that produced it, or a warning if the ID does not exist."""
        record = inv.evidence.get(evidence_id)
        return f'`{evidence_id}` ({record["tool"]})' if record else f'`{evidence_id}` (**unknown ID**)'

    def bullets(items, indent=''):
        return '\n'.join(f'{indent}- {item}' for item in items) if items else f'{indent}- (none)'

    lines = [
        f'# Investigation report: {a["case_id"]}',
        '',
        f'- Investigation ID: `{inv.id}`',
        f'- Generated: {now()}',
        f'- Model: {v["model"]} · prompt: {v["prompt_file"]} '
        f'(version {v["prompt_version"]}, sha256 {v["prompt_sha256"]})',
        '',
        '## Verdict',
        '',
        '| Field | Value |',
        '|---|---|',
        f'| Decision | **{a["decision"]}** |',
        f'| Suspected class | {a["suspected_class"]} |',
        f'| Severity | {a["severity"]} |',
        f'| Confidence | {a["confidence"]} |',
        f'| Incomplete | {"yes" if a["incomplete"] else "no"} |',
        f'| Validation | {"passed" if v["valid"] else "**failed**"} |',
        '',
        '## Key findings',
        '',
    ]
    for number, finding in enumerate(a['key_findings'], 1):
        sources = ', '.join(cite(eid) for eid in finding['evidence_ids']) or '**no evidence cited**'
        lines += [f'{number}. {finding["claim"]}', f'   - Evidence: {sources}']
    if not a['key_findings']:
        lines.append('(none)')

    check = a['knowledge_check']
    lines += [
        '',
        '## Knowledge check',
        '',
        f'- Matches detector: {check["matches_detector"]}',
        f'- Passages: {", ".join(f"`{p}`" for p in check["passage_ids"]) or "(none)"}',
        f'- Reason: {check["reason"]}',
        '',
        '## Alternative explanations',
        '',
        bullets(a['alternatives']),
        '',
        '## Limitations',
        '',
        bullets(a['limitations'] + [f'Incomplete: {r}' for r in a['incomplete_reasons']]),
        '',
        '## Recommended response',
        '',
        a['recommended_response'],
        '',
        '## Validation',
        '',
        f'- Result: {"passed" if v["valid"] else "failed"}',
        f'- Required tools OK: {"yes" if v["required_tools_ok"] else "no"}',
        f'- Citations resolved: {v["resolved_ids"]}/{v["cited_ids"]}',
        '- Issues:',
        bullets(v['issues'], indent='  '),
        f'- Note: {v["note"]}',
        '',
        '## Run statistics',
        '',
        f'- Tool calls: {v["tool_calls"]} · LLM calls: {v["llm_calls"]}',
        f'- Tokens: {v["tokens_in"]} in / {v["tokens_out"]} out',
        f'- Elapsed: {v["elapsed_s"]} s',
        '',
        '## Evidence collected',
        '',
        '| Evidence ID | Tool | Arguments |',
        '|---|---|---|',
    ]
    for evidence_id, record in inv.evidence.items():
        lines.append(f'| `{evidence_id}` | {record["tool"]} | `{json.dumps(record["args"])}` |')
    if inv.failures:
        lines += ['', '## Failed tool calls', '',
                  bullets([f'{f["call_id"]} {f["tool"]}: {f["error"]}' for f in inv.failures])]
    lines += ['', 'Other files in this folder: trace.jsonl, llm_calls.jsonl, conversation.json, '
                  'assessment.json, validation.json', '']
    return '\n'.join(lines)


# =============================================================================
# 8. Command line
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
    parser.add_argument('--batch', help='short name for this batch of runs, added to the batch folder name, '
                                        'e.g. --batch rerun -> runs/main_agent/2026-12-18_0917_deepseek-chat_rerun/')
    parser.add_argument('--batch-started', metavar='YYYY-MM-DD_HHMM',
                        help='start time of the batch (set by src/agent/run_batch.py so all cases share one folder)')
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
    investigation = Investigation(args.case, config, batch=args.batch, batch_started=args.batch_started)
    investigation.log(event='start', case_id=args.case, flow=flow.model_dump(mode='json'),
                      config=args.config, llm=config['llm']['model'])

    graph = build_graph(investigation, make_llm(config))
    first_message = HumanMessage(FIRST_MESSAGE.format(case_id=args.case))
    final_state = graph.invoke({'messages': [first_message], 'flow': flow, 'assessment': None,
                                 'validation': None})
    
    if args.show_llm:
        show_llm_calls(investigation.folder / 'llm_calls.jsonl')
        print('\n' + '=' * 70)
    print(json.dumps(final_state['assessment'], indent=2))
    print('\nvalidation:', (investigation.folder / 'validation.json').read_text())
    print(f'report: {investigation.folder / "report.md"}')
    print(f'outputs in {investigation.folder}/')


if __name__ == '__main__':
    main()
