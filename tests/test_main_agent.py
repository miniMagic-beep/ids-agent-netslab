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

    def with_structured_output(self, schema, include_raw=True, **kwargs):   # e.g. method=, as main_agent passes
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
            'recommended_response': 'review web server logs', 'confidence': 'medium',
            'knowledge_check': {'matches_detector': 'not_checked', 'passage_ids': [],
                                'reason': 'retrieve_knowledge was not called'}}


def run(replies, final, runs_dir, policy_mode='detector_gate', required_tools=None, policy=None):
    config = yaml.safe_load(open('configs/main_agent.yaml'))
    config['runs_dir'] = runs_dir
    config['policy']['mode'] = policy_mode       # these tests were written for the detector-gate policy (prompts v1/v2)
    config['policy'].update(policy or {})        # e.g. thresholds, to make the detector count as unsure
    if required_tools is not None:               # the fake LLM only calls run_detector
        config['required_tools'] = required_tools
    investigation = Investigation('C002', config)
    state = build_graph(investigation, FakeLLM(replies, final)).invoke(
        {'messages': [HumanMessage('Investigate case C002.')], 'flow': flow_from_case('C002'), 'assessment': None})
    validation = json.loads((investigation.folder / 'validation.json').read_text())
    trace = [json.loads(line) for line in investigation.trace_path.read_text().splitlines()]
    return investigation, state, validation, trace


def test_normal_run_with_cache_and_invalid_input(tmp_path=None):
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    # 0: the detector node runs run_detector before the LLM starts (real call)
    # 1, 2: the LLM asks for the same call again (cached), 3: the LLM invents an argument (invalid input)
    replies = [ask_detector(1), ask_detector(2), ask_detector(3, {'case_id': 'C999'}), AIMessage('done')]
    inv, state, validation, trace = run(replies, web_attack, runs_dir, required_tools=['run_detector'])

    tool_events = [e for e in trace if e['event'] == 'tool_call']
    assert [e['status'] for e in tool_events] == ['ok', 'ok', 'ok', 'invalid_input']
    assert tool_events[0]['cached'] is False
    for repeat in tool_events[1:3]:
        assert repeat['cached'] is True
        assert repeat['cached_from'] == tool_events[0]['evidence_ids'][0]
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


def test_analyst_policy_needs_non_detector_evidence_to_override(tmp_path=None):
    # Added by Claude (2026-12-18): prompt v3 / policy mode "analyst". The agent may answer another
    # class than the detector (here dos instead of web), but only when it cites inspect/explain evidence.
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    final = lambda prompt: web_attack(prompt, suspected='dos')      # cites only the first evidence ID
    _, _, validation, _ = run([ask_detector(), AIMessage('done')], final, runs_dir, policy_mode='analyst')

    assert not validation['valid']
    assert any('differs from detector web' in issue for issue in validation['issues'])
    assert not any('suspected_class dos != detector' in issue for issue in validation['issues'])



def test_report_md_is_written_from_the_assessment(tmp_path=None):
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    inv, state, validation, trace = run([ask_detector(), AIMessage('done')], web_attack, runs_dir)

    report = (inv.folder / 'report.md').read_text()
    assessment = state['assessment']
    assert report.startswith('# Investigation report: C002')
    assert f'| Decision | **{assessment["decision"]}** |' in report
    assert assessment['key_findings'][0]['claim'] in report
    assert assessment['recommended_response'] in report
    assert f'`{assessment["key_findings"][0]["evidence_ids"][0]}` (run_detector)' in report
    assert ('| Validation | passed |' if validation['valid'] else '| Validation | **failed** |') in report
    assert all(issue in report for issue in validation['issues'])
    assert trace[-1]['event'] == 'report'



def test_failed_validation_goes_back_to_finalize_with_the_reasons(tmp_path=None):
    # Added by Claude (2026-12-19): validate -> finalize when the assessment fails validation.
    # First assessment cites a fake ID; the rewrite prompt must name it, the second one is valid.
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    prompts = []

    def final(prompt):
        prompts.append(prompt)
        return web_attack(prompt, extra_ids=['EV-fake-1'] if len(prompts) == 1 else ())
    inv, state, validation, trace = run([ask_detector(), AIMessage('done')], final, runs_dir,
                                        required_tools=['run_detector'])

    assert len(prompts) == 2
    assert 'failed validation' in prompts[1][-1].content and 'EV-fake-1' in prompts[1][-1].content
    assert validation['valid'], validation['issues']
    assert validation['rewrites'] == 1
    assert [e['event'] for e in trace].count('validation') == 2
    assert any(e['event'] == 'rewrite_requested' for e in trace)
    assert trace[-1]['event'] == 'report'


def test_rewrites_stop_at_max_rewrites(tmp_path=None):
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    final = lambda prompt: web_attack(prompt, extra_ids=['EV-fake-1'])    # never fixed
    inv, _, validation, _ = run([ask_detector(), AIMessage('done')], final, runs_dir)

    assert not validation['valid']
    assert validation['rewrites'] == inv.config['validation']['max_rewrites']



def test_v4_override_needs_low_confidence(tmp_path=None):
    # Added by Claude (2026-12-19): prompt v4 / policy mode "analyst_low_confidence". The agent decides:
    # the detector says web, the agent says dos citing SHAP evidence. "medium" fails validation and is
    # sent back for a rewrite; the rewrite keeps dos with confidence "low" and passes.
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    explain = AIMessage('', tool_calls=[{'name': 'explain_prediction', 'args': {}, 'id': 'e1'}])
    prompts = []

    def final(prompt):
        prompts.append(prompt)
        shap_id = next(json.loads(m.content)['evidence_id'] for m in prompt
                       if m.type == 'tool' and m.name == 'explain_prediction')
        return {**web_attack(prompt, extra_ids=[shap_id], suspected='dos'),
                'confidence': 'medium' if len(prompts) == 1 else 'low'}
    _, state, validation, _ = run([explain, AIMessage('done')], final, runs_dir,
                                  policy_mode='analyst_low_confidence', required_tools=['run_detector'])

    assert 'confidence must be "low"' in prompts[1][-1].content
    assert state['assessment']['suspected_class'] == 'dos' and state['assessment']['confidence'] == 'low'
    assert validation['valid'], validation['issues']
    assert validation['rewrites'] == 1


def test_decision_rules_only_in_the_finalize_message(tmp_path=None):
    # Added by Claude (2026-12-20): prompt v5. The decision rules (finalize_rules) are not in the
    # system prompt; they are added to the finalize instruction only. The agent ends with DONE.
    runs_dir = str(tmp_path or tempfile.mkdtemp())
    prompts = []

    def final(prompt):
        prompts.append(prompt)
        return web_attack(prompt)
    _, _, validation, _ = run([ask_detector(), AIMessage('DONE')], final, runs_dir,
                              required_tools=['run_detector'])

    rules = 'Rules for the final assessment:'
    system, finalize_message = prompts[0][0].content, prompts[0][-1].content
    assert rules not in system and 'reply only DONE' in system
    assert 'Write the final assessment now' in finalize_message and rules in finalize_message
    assert validation['finalize_rules_file'] == 'prompts/main_agent_finalize_rules.md'
    assert validation['finalize_rules_sha256']


if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('passed:', name)
