"""Tests for src/tools/retrieve_knowledge.py (BM25 knowledge retrieval).

Run:  python -m pytest tests/test_tools.py -v
Most tests use a small temporary passages file, not the real library.
"""
import json

import pytest

from src.tools.common import ToolError
from src.tools.retrieve_knowledge import KNOWLEDGE_FILE, retrieve_knowledge

PASSAGES = [
    {'passage_id': 'T-DOS-01', 'class': 'dos', 'kind': 'how_it_works', 'source': 'Test',
     'title': 'SYN flooding', 'section': 'Intro', 'url': 'https://example.org/a', 'accessed': '2026-12-18',
     'text': 'The attacker sends many SYN segments and never completes the handshake, so half-open '
             'connections exhaust the server backlog.'},
    {'passage_id': 'T-PROBE-01', 'class': 'probe', 'kind': 'how_it_works', 'source': 'Test',
     'title': 'Port scanning', 'section': 'Scan', 'url': 'https://example.org/b', 'accessed': '2026-12-18',
     'text': 'A scanner sends one packet to each of many ports and records which ports answer.'},
    {'passage_id': 'T-BF-01', 'class': 'bruteforce', 'kind': 'response', 'source': 'Test',
     'title': 'Account lockout', 'section': 'Lockout', 'url': 'https://example.org/c', 'accessed': '2026-12-18',
     'text': 'Lock the account after a number of failed login attempts.'},
    {'passage_id': 'T-BEN-01', 'class': 'benign', 'kind': 'how_it_works', 'source': 'Test',
     'title': 'False positives', 'section': 'Accuracy', 'url': 'https://example.org/d', 'accessed': '2026-12-18',
     'text': 'Benign changes such as a new service can look anomalous to a sensor.'},
]


@pytest.fixture
def library(tmp_path):
    path = tmp_path / 'passages.jsonl'
    path.write_text(''.join(json.dumps(p) + '\n' for p in PASSAGES))
    return path


def test_matching_query_returns_sorted_passages(library):
    out = retrieve_knowledge('many SYN segments half-open connections', k=4, path=library)
    assert out['status'] == 'ok'
    assert out['passages'], 'expected at least one match'
    assert out['passages'][0]['passage_id'] == 'T-DOS-01'
    for p in out['passages']:
        assert p['passage_id'] and p['class']
        assert set(p) == {'passage_id', 'class', 'kind', 'source', 'title', 'section', 'url', 'score', 'text'}
    scores = [p['score'] for p in out['passages']]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.parametrize('query', ['ddos flood', 'DoS traffic', 'brute-force logins', 'Brute Force',
                                   'looks benign', 'a probe of ports', 'possible web attack', 'bruteforce'])
def test_query_naming_a_class_is_rejected(library, query):
    with pytest.raises(ToolError, match='Describe the observed traffic, not the class name'):
        retrieve_knowledge(query, path=library)


def test_class_words_inside_other_words_are_allowed(library):
    """Whole words only: 'probes', 'web server' and 'windows' are not class names."""
    for query in ('scanner probes many ports', 'web server traffic', 'windows host'):
        assert retrieve_knowledge(query, path=library)['status'] == 'ok'


def test_nonsense_query_returns_empty_list(library):
    assert retrieve_knowledge('zzqx flurb wobble', path=library) == {
        'status': 'ok', 'query': 'zzqx flurb wobble', 'passages': []}


@pytest.mark.parametrize('query', ['', '   '])
def test_empty_query_is_rejected(library, query):
    with pytest.raises(ToolError):
        retrieve_knowledge(query, path=library)


@pytest.mark.parametrize('k', [0, 11, -1])
def test_k_out_of_range_is_rejected(library, k):
    with pytest.raises(ToolError):
        retrieve_knowledge('many ports', k=k, path=library)


def test_missing_file_raises(tmp_path):
    with pytest.raises(ToolError, match='not found'):
        retrieve_knowledge('many ports', path=tmp_path / 'nope.jsonl')


def test_invalid_file_raises(tmp_path):
    bad = tmp_path / 'bad.jsonl'
    bad.write_text('{not json\n')
    with pytest.raises(ToolError, match='not valid JSON'):
        retrieve_knowledge('many ports', path=bad)
    partial = tmp_path / 'partial.jsonl'
    partial.write_text(json.dumps({'passage_id': 'X', 'text': 'many ports'}) + '\n')
    with pytest.raises(ToolError, match='missing fields'):
        retrieve_knowledge('many ports', path=partial)


def test_k_limits_the_count(library):
    query = 'many connections ports packets service failed login'
    assert len(retrieve_knowledge(query, k=4, path=library)['passages']) > 1
    assert len(retrieve_knowledge(query, k=1, path=library)['passages']) == 1


def test_max_chars_truncates_text(library):
    full = retrieve_knowledge('SYN half-open connections', k=1, path=library)['passages'][0]['text']
    cut = retrieve_knowledge('SYN half-open connections', k=1, max_chars=20, path=library)['passages'][0]['text']
    assert cut == full[:20] + '…'
    short = retrieve_knowledge('lock the account', k=1, max_chars=1000, path=library)['passages'][0]
    assert not short['text'].endswith('…')          # shorter than max_chars: unchanged


def test_same_query_same_result(library):
    a = retrieve_knowledge('many ports answer', k=3, path=library)
    b = retrieve_knowledge('many ports answer', k=3, path=library)
    assert a == b


def test_result_is_json_serialisable(library):
    json.dumps(retrieve_knowledge('many ports', path=library))


@pytest.mark.skipif(not KNOWLEDGE_FILE.is_file(), reason='real library knowledge/passages.jsonl not present')
def test_real_library_smoke():
    out = retrieve_knowledge('repeated failed login attempts to one service')
    assert out['status'] == 'ok' and out['passages']
    assert out['passages'][0]['class'] == 'bruteforce'
    classes = {'benign', 'dos', 'ddos', 'probe', 'bruteforce', 'web', 'suspicious'}
    assert all(p['class'] in classes and 'accessed' not in p for p in out['passages'])
