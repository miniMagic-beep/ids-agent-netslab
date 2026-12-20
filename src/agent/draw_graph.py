"""Draw the agent's LangGraph as a PNG, from the compiled graph itself (no LLM or API call).

Usage: python -m src.agent.draw_graph [--config configs/final_9b.yaml] [--out docs/agent_graph.png]
"""
import argparse
import tempfile

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import yaml
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from src.agent.main_agent import Investigation, build_graph

POS = {'__start__': (0, 6.3), 'detector': (0, 5.3), 'budget_warning': (2.6, 4.4), 'agent': (0, 3),
       'tools': (2.6, 3), 'finalize': (0, 1.4), 'validate': (0, 0.4), 'report': (0, -0.6),
       '__end__': (0, -1.5)}
NOTE = {
    'detector': 'flow summary + run_detector\n(our code, no LLM)',
    'budget_warning': 'adds "about to end" /\n"last turn" message',
    'agent': 'LLM call\n(tools attached)',
    'tools': 'run tools · evidence IDs\nretry · cache',
    'finalize': 'LLM → structured\nAssessment',
    'validate': 'checks → validation.json',
    'report': 'code → report.md\n(no LLM)',
}
EDGE_LABEL = {
    ('budget_warning', 'agent'): 'warning added',
    ('agent', 'tools'): 'LLM asked for a tool',
    ('tools', 'agent'): 'budget left',
    ('tools', 'budget_warning'): '1–2 turns\nleft',
    ('tools', 'finalize'): 'budget used up',
    ('agent', 'finalize'): 'no tool requested',
    ('validate', 'finalize'): 'failed:\nrewrite with\nthe reasons',
    ('validate', 'report'): 'valid / no\nrewrites left',
}
# edges drawn between box edges instead of centres: (start, end, label position[, curve])
ROUTE = {
    ('budget_warning', 'agent'): ((1.85, 4.25), (0.5, 3.31), (0.85, 3.95)),
    ('agent', 'tools'): ((0.75, 3.15), (1.85, 3.15), (1.3, 3.32)),
    ('tools', 'agent'): ((1.85, 2.85), (0.75, 2.85), (1.3, 2.68)),
    ('tools', 'budget_warning'): ((2.6, 3.31), (2.6, 4.09), (3.2, 3.7)),
    ('tools', 'finalize'): ((2.6, 2.69), (0.75, 1.5), (2.2, 1.95)),
    ('agent', 'finalize'): ((0, 2.69), (0, 1.71), (-0.6, 2.2)),
    ('validate', 'finalize'): ((-0.75, 0.4), (-0.75, 1.4), (-1.35, 0.9), -0.6),
    ('validate', 'report'): ((0, 0.09), (0, -0.29), (0.55, -0.1)),
}


class _NoLLM:
    def bind_tools(self, tools):
        return self


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default='configs/final_9b.yaml')
    ap.add_argument('--out', default='docs/agent_graph.png')
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config))
    cfg['runs_dir'] = tempfile.mkdtemp()            # don't create a run folder in runs/
    g = build_graph(Investigation('GRAPH', cfg), _NoLLM()).get_graph()

    fig, ax = plt.subplots(figsize=(8.5, 10.7))
    ax.set_xlim(-1.6, 3.9); ax.set_ylim(-1.9, 6.7); ax.axis('off')
    for node in g.nodes:
        x, y = POS[node]
        terminal = node.startswith('__')
        w, h = (0.9, 0.36) if terminal else (1.5, 0.62)
        ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                                    boxstyle='round,pad=0.02,rounding_size=0.15',
                                    fc='#ffffff' if terminal else '#eef0ff',
                                    ec='#888' if terminal else '#4a4ad0', lw=1.5))
        label = node.strip('_').upper() if terminal else node
        ax.text(x, y + (0.1 if node in NOTE else 0), label, ha='center', va='center',
                fontsize=11, weight='bold', color='#555' if terminal else '#1d1d6b')
        if node in NOTE:
            ax.text(x, y - 0.15, NOTE[node], ha='center', va='center', fontsize=7.5, color='#444')

    for e in g.edges:
        key = (e.source, e.target)
        if key in ROUTE:
            start, end, (lx, ly), *curve = ROUTE[key]
            shrink = 0
        else:                                       # fixed vertical edges: centre to centre
            start, end, shrink = POS[e.source], POS[e.target], 24
            curve = []
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle='-|>', mutation_scale=14,
                                     ls='--' if e.conditional else '-', lw=1.4,
                                     color='#d0663a' if e.conditional else '#333',
                                     shrinkA=shrink, shrinkB=shrink,
                                     connectionstyle=f'arc3,rad={curve[0] if curve else 0}'))
        if key in EDGE_LABEL:
            ax.text(lx, ly, EDGE_LABEL[key], ha='center', va='center',
                    fontsize=8, color='#d0663a', style='italic')

    budget = ', '.join(f'{k}={v}' for k, v in (cfg.get('budget') or {}).items()) or 'none'
    ax.set_title(f'Investigation agent (LangGraph)  ·  tools: {", ".join(cfg["tools"])}\n'
                 f'budget: {budget}\nsolid = fixed edge, dashed = conditional edge', fontsize=10)
    fig.savefig(a.out, dpi=150, bbox_inches='tight')
    print('nodes:', list(g.nodes))
    print('edges:', [(e.source, e.target, 'conditional' if e.conditional else 'fixed') for e in g.edges])
    print('saved', a.out)


if __name__ == '__main__':
    main()
