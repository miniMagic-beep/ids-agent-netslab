"""Run only the retrieve_knowledge tool: no detector, no LLM, no API key.

Run:
    python -m tests.run_retrieve_knowledge                          # the 5 sample queries
    python -m tests.run_retrieve_knowledge "many SYN packets, no reply" "failed logins to ssh"
    python -m tests.run_retrieve_knowledge "connections to many ports" --k 5 --full
    python -m tests.run_retrieve_knowledge "ddos flood"              # shows the class-name rejection
    python -m tests.run_retrieve_knowledge --runs runs/main_agent/C012-20261218-082824-9e24
    python -m tests.run_retrieve_knowledge --runs runs/main_agent/2026-12-18_deepseek-chat_flowsummary
    python -m tests.run_retrieve_knowledge --runs runs/main_agent    # every run that called the tool
Options:
    --k N            passages per query (1-10, default 3)
    --max-chars N    cut each passage text, as an efficient config would
    --path FILE      another passages file (default knowledge/passages.jsonl)
    --full           print the whole passage text instead of the first 100 characters
    --json           print the raw tool result, exactly what the LLM receives
    --runs DIR...    replay the queries the agent wrote in earlier runs (a run folder, a batch folder,
                     or runs/main_agent for everything). Uses the agent's own k, and checks the result is the same as the
                     one the agent got (it can differ if the library or the tool changed since).
"""
import argparse
import json

from pathlib import Path

from src.tools.common import ToolError
from src.tools.retrieve_knowledge import KNOWLEDGE_FILE, retrieve_knowledge

SAMPLE_QUERIES = [
    'many connections no reply very short duration',
    'repeated failed login attempts to one service',
    'connections to many different ports',
    'http requests with unusual parameters',
    'traffic within normal range',
]


def queries_from_runs(folders):
    """(label, query, k, result the agent got) for every retrieve_knowledge call in these runs."""
    run_dirs = []
    for folder in map(Path, folders):
        # a run folder, or any folder above runs (a batch folder, runs/main_agent): search it
        run_dirs += [folder] if (folder / 'trace.jsonl').exists() else sorted(t.parent for t in folder.rglob('trace.jsonl'))
    found = []
    for run in run_dirs:
        trace = run / 'trace.jsonl'
        if not trace.exists():
            continue
        for line in trace.read_text().splitlines():
            event = json.loads(line)
            if event.get('event') == 'tool_call' and event.get('tool') == 'retrieve_knowledge':
                found.append((f'{run.name} {event["call_id"]} ({event["status"]})', event['args'].get('query', ''),
                              event['args'].get('k', 3), event.get('result')))
    return found


def main():
    parser = argparse.ArgumentParser(description='Run the retrieve_knowledge tool on its own.')
    parser.add_argument('queries', nargs='*', help='plain descriptions of traffic (default: 5 samples)')
    parser.add_argument('--k', type=int, default=3)
    parser.add_argument('--max-chars', type=int, default=None)
    parser.add_argument('--path', default=str(KNOWLEDGE_FILE))
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--runs', nargs='+', metavar='DIR')
    args = parser.parse_args()

    if args.runs:
        jobs = queries_from_runs(args.runs)
        if not jobs:
            raise SystemExit(f'no retrieve_knowledge calls found in {args.runs}')
    else:
        jobs = [(None, q, args.k, None) for q in args.queries or SAMPLE_QUERIES]

    for label, query, k, agent_result in jobs:
        if label:
            print(f'\n=== {label}')
        print(f'\n### {query}')
        try:
            result = retrieve_knowledge(query, k=k, max_chars=args.max_chars, path=args.path)
        except ToolError as error:
            print(f'  REJECTED: {error}')
            continue
        if agent_result is not None and args.max_chars is None:
            same = agent_result == result
            print('  same result as the agent got' if same else '  DIFFERENT from the result the agent got')
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            continue
        if not result['passages']:
            print('  (no passage matched)')
        for rank, p in enumerate(result['passages'], 1):
            text = p['text'] if args.full else p['text'][:100] + ('…' if len(p['text']) > 100 else '')
            print(f'  {rank}. {p["score"]:6.3f}  {p["passage_id"]:<20} {p["class"]:<10} {p["kind"]:<12} {p["source"]}')
            print(f'     "{text}"')


if __name__ == '__main__':
    main()
