"""Tool: BM25 search over the cited knowledge library (knowledge/passages.jsonl).

Each passage is an exact quote from a public security reference (MITRE ATT&CK, NIST, OWASP,
IETF, Nmap), labelled with a class (benign, dos, ddos, probe, bruteforce, web, suspicious) and a
kind (how_it_works or response). Sources and licences: knowledge/sources.csv.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from rank_bm25 import BM25Okapi

from src.tools.common import ToolError, r3

KNOWLEDGE_FILE = Path('knowledge') / 'passages.jsonl'
REQUIRED_FIELDS = ('passage_id', 'class', 'kind', 'source', 'title', 'section', 'url', 'text')
RETURNED_FIELDS = ('passage_id', 'class', 'kind', 'source', 'title', 'section', 'url')   # + score, text

# Class names the query must not contain (whole words or phrases, any case).
FORBIDDEN_IN_QUERY = ('benign', 'dos', 'ddos', 'probe', 'bruteforce', 'brute force', 'web attack')
MAX_K = 10


def tokenize(text):
    """Lowercase, split on anything that is not a letter or digit: 'S0/REJ' -> ['s0', 'rej']."""
    return re.findall(r'[a-z0-9]+', text.lower())


def forbidden_terms(query):
    """The class names (from FORBIDDEN_IN_QUERY) that appear in the query as whole words/phrases."""
    padded = ' ' + ' '.join(tokenize(query)) + ' '       # token boundaries, so 'dos' never matches 'ddos'
    return [term for term in FORBIDDEN_IN_QUERY if f' {term} ' in padded]


@lru_cache
def load_index(path=KNOWLEDGE_FILE):
    """Read the passages once and build the BM25 index over title + text. Cached per path."""
    path = Path(path)
    if not path.is_file():
        raise ToolError(f'knowledge library not found: {path}')
    passages = []
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            passage = json.loads(line)
        except json.JSONDecodeError as error:
            raise ToolError(f'{path} line {line_no} is not valid JSON: {error}') from None
        missing = [f for f in REQUIRED_FIELDS if f not in passage]
        if missing:
            raise ToolError(f'{path} line {line_no} is missing fields {missing}')
        passages.append(passage)
    if not passages:
        raise ToolError(f'knowledge library {path} is empty')
    index = BM25Okapi([tokenize(p['title'] + ' ' + p['text']) for p in passages])
    return passages, index


def retrieve_knowledge(query: str, k: int = 3, max_chars: int | None = None,
                       path: str | Path = KNOWLEDGE_FILE) -> dict:
    """Search cited security references (MITRE ATT&CK, NIST, OWASP, IETF, Nmap) for passages
    that describe how an attack works or how to respond to it.

    query: a plain description of the observed traffic, e.g.
        'many short connections with no reply from the server'. Never include a class name
        (benign, dos, ddos, probe, bruteforce, brute force, web attack): such queries are rejected.
    k: how many passages to return (1-10), best match first.

    Each passage is an exact quote with its source, a class label and a kind
    (how_it_works or response). Passages are background context and recommended responses,
    not proof that this flow is an attack.
    """
    if not isinstance(query, str) or not query.strip():
        raise ToolError('query is empty; describe the observed traffic')
    if not isinstance(k, int) or not 1 <= k <= MAX_K:
        raise ToolError(f'k must be an integer from 1 to {MAX_K}, got {k!r}')
    if forbidden_terms(query):
        raise ToolError('Describe the observed traffic, not the class name')

    passages, index = load_index(path)
    scores = index.get_scores(tokenize(query))
    ranked = sorted((-score, p['passage_id'], i) for i, (p, score) in enumerate(zip(passages, scores))
                    if score > 0)
    results = []
    for neg_score, _, i in ranked[:k]:
        p = passages[i]
        text = p['text']
        if max_chars is not None and len(text) > max_chars:
            text = text[:max_chars] + '…'
        results.append({**{f: p[f] for f in RETURNED_FIELDS}, 'score': r3(-neg_score), 'text': text})
    return {'status': 'ok', 'query': query, 'passages': results}
