"""Wiring tests for src/agent/main_agent.py with a scripted fake LLM: no API calls, runs in seconds.

Run:  python -m tests.test_main_agent        (or with pytest, once installed)
"""
import json
import tempfile

import yaml
from langchain_core.messages import AIMessage, HumanMessage

from src.agent.flow_source import flow_from_case
from src.agent.main_agent import Assessment, Investigation, build_graph


class FakeLLM:
    """Replays a fixed list of agent replies; `final` builds the final assessment."""

    def __init__(self, replies, final):
        self.replies = list(replies)
        self.final = final

    def bind_tools(self, tools):
        return self

    def invoke(self, prompt):
        return self.replies.pop(0)

    def with_structured_output(self, schema, include_raw=True):
        fake = self

        class Structured:
            def invoke(self, prompt):
                raw = AIMessage('', usage_metadata={'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2})
                return {'raw': raw, 'parsed': Assessment(**fake.final(prompt)), 'parsing_error': None}
        return Structured()


def ask_detector(n=1, args=None):
    """The fake LLM asks for run_detector, normally with no arguments: the harness passes the flow."""
    return AIMessage('', tool_calls=[{'name': 'run_detector', 'args': args or {}, 'id': f't{n}'}])


def first_evidence_id(prompt):
    """Find the first evidence ID the harness sent back in a tool message."""
    for message in prompt:
        if message.type == 'tool' and 'evidence_id' in message.content:
            return json.loads(message.content)['evidence_id']


def web_attack(prompt, extra_ids=(), suspected='web'):
    return {'case_id': 'C002', 'decision': 'attack', 'suspected_class': suspected, 'severity': 'medium',
            'key_findings': [{'claim': 'detector predicts web, score 1.0',
                              'evidence_ids': [first_evidence_id(prompt), *extra_ids]}],
            'alternatives': ['benign HTTP error'], 'limitations': ['detector only'],
            'recommended_response': 'review web server logs', 'confidence': 'medium'}


def run(replies, final, runs_dir):
    config = yaml.safe_load(open('configs/main_agent.yaml'))
    config['runs_dir'] = runs_dir
    investigation = Investigation('C002', config)
    state = build_graph(investigation, FakeLLM(replies, final)).invoke(
        {'messages': [HumanMessage('Investigate case C002.')], 'flow': flow_from_case('C002'), 'assessment': None})
    validation = json.loads((investigation.folder / 'validation.json').read_text())
    trace = [json.loads(line) for line in investigation.trace_path.read_text().splitlines()]
    return investigation, state, validation, trace


def test_normal_run_with_cache_and_invalid_input(tmp_path=None):
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    # 1: normal call, 2: the same call again (cached), 3: the LLM invents an argument (invalid input)
    replies = [ask_detector(1), ask_detector(2), ask_detector(3, {'case_id': 'C999'}), AIMessage('done')]
    inv, state, validation, trace = run(replies, web_attack, runs_dir)

    tool_events = [e for e in trace if e['event'] == 'tool_call']
    assert [e['status'] for e in tool_events] == ['ok', 'ok', 'invalid_input']
    assert tool_events[1]['cached'] is True
    assert tool_events[1]['cached_from'] == tool_events[0]['evidence_ids'][0]
    assert validation['valid'], validation['issues']
    assert state['assessment']['incomplete'] is False
    assert (inv.folder / 'llm_calls.jsonl').exists()


def test_validator_flags_fake_id_and_wrong_class(tmp_path=None):
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    final = lambda prompt: web_attack(prompt, extra_ids=['EV-fake-1'], suspected='dos')
    _, _, validation, _ = run([ask_detector(), AIMessage('done')], final, runs_dir)

    assert not validation['valid']
    assert any('EV-fake-1' in issue for issue in validation['issues'])
    assert any('suspected_class dos' in issue for issue in validation['issues'])



if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('passed:', name)
