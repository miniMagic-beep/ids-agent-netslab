"""Tool: compare a flow's raw fields with train-split traffic of benign and attack classes.

Statistics come from artifacts/statistics/ (python -m src.prep.benign_reference / class_likelihood)."""
import json
from functools import lru_cache

import numpy as np

from src.tools.common import ART, ToolError, r3
from src.tools.flow import Flow

REFERENCE_FILE = ART / 'statistics' / 'benign_reference.json'   # python -m src.prep.benign_reference


@lru_cache
def benign_reference():
    return json.loads(REFERENCE_FILE.read_text())


def percentile_band(value, ref):
    """Where a value sits among benign flows, as a band of stored percentiles, e.g. '95-99'.

    The file stores min (p0), p1, p5, p25, p50, p75, p95, p99 and max (p100).
    lower = highest stored percentile whose value is below ours,
    upper = lowest stored percentile whose value is above ours.
    Many benign values are tied (e.g. half the flows have 0 bytes), so a band can be wide: '0-75'.
    """
    points = [(0, ref['min'])] + [(p, ref[f'p{p}']) for p in (1, 5, 25, 50, 75, 95, 99)] + [(100, ref['max'])]
    if value < ref['min']:
        return 'below benign min'
    if value > ref['max']:
        return 'above benign max'
    lower = max(p for p, v in points if v < value) if value > ref['min'] else 0
    upper = min(p for p, v in points if v > value) if value < ref['max'] else 100
    return f'{lower}-{upper}'


LIKELIHOOD_FILE = ART / 'statistics' / 'class_likelihood.json'      # python -m src.prep.class_likelihood


@lru_cache
def class_stats():
    return json.loads(LIKELIHOOD_FILE.read_text())


def classes_for(type):
    """None -> benign only; 'web' -> benign + web; 'all' -> benign + every attack class."""
    attack_classes = [c for c in class_stats()['n_flows'] if c != 'benign']
    if type is None:
        return ['benign']
    if type == 'all':
        return ['benign'] + attack_classes
    if type not in attack_classes:
        raise ToolError(f'unknown type {type!r}; use one of {attack_classes}, "all" or nothing')
    return ['benign', type]


def value_likelihood(value, stats, classes):
    """Share of each class's train flows that have this value (numeric: the same value range)."""
    if stats['type'] == 'categorical':
        return {c: stats['shares'][c].get(str(value), 0.0) for c in classes}, str(value)
    edges = stats['edges']
    i = int(np.searchsorted(edges, value, side='left'))      # bin i = (edges[i-1], edges[i]]
    low = f'> {edges[i - 1]:g}' if i > 0 else None
    high = f'<= {edges[i]:g}' if i < len(edges) else None
    value_range = ' and '.join(x for x in (low, high) if x)
    return {c: stats['shares'][c][i] for c in classes}, value_range


def likelihoods(flow: Flow, type: str | None = None) -> dict:
    """For every field of the flow: how common its value is in benign traffic, and in the
    attack class(es) asked for. A share of 0.3 means 30 % of that class's train flows look like this."""
    classes = classes_for(type)
    out = {}
    for field, value in flow.features().items():
        shares, value_range = value_likelihood(value, class_stats()['fields'][field], classes)
        out[field] = {'value': value, 'range': value_range, 'share_of_flows': shares}
    return out


def benign_percentiles(flow: Flow) -> dict:
    """For every field of the flow, where its value sits among benign train flows."""
    ref = benign_reference()
    out = {}
    for field, value in flow.features().items():
        if field in ref['numeric']:
            r = ref['numeric'][field]
            out[field] = {'value': value, 'benign_percentile': percentile_band(value, r),
                          'benign_median': r['p50'], 'benign_p5': r['p5'], 'benign_p95': r['p95']}
        else:
            share = ref['categorical'][field]['shares'].get(str(value), 0.0)
            out[field] = {'value': value, 'benign_share': share}
    return out


def field_score(shares):
    """How much a field says. Benign only: how rare the value is for benign (1 - share).
    With attack classes: how far the most common class stands out from the next one."""
    if len(shares) == 1:
        return 1 - shares['benign']
    top, second = sorted(shares.values(), reverse=True)[:2]
    return top - second


def inspect_traffic(flow: Flow, type: str | None = None, fields: list[str] | None = None,
                    top_k: int = 6) -> dict:
    """Compare the flow's raw fields with train-split traffic, and report for each field how
    likely its value is in benign traffic and in attack traffic.

    type: which likelihoods to report.
        None                -> benign likelihood only
        an attack class     -> benign and that attack: 'bruteforce', 'ddos', 'dos', 'probe' or 'web'
        'all'               -> benign and every attack class
    fields: which fields to report, e.g. ['src_pkts', 'conn_state'];
        by default the top_k fields that say the most.
    top_k: how many fields to report when fields is not given.

    Likelihood = share_of_flows: the fraction of that class's train flows whose value falls in
    the same value_range (0.3 = 30 %). It describes one field; it is not the probability that
    the flow belongs to the class.
    """
    classes = classes_for(type)
    stats = likelihoods(flow, type)
    percentiles = benign_percentiles(flow)
    if fields:
        bad = [f for f in fields if f not in stats]
        if bad:
            raise ToolError(f'unknown fields {bad}; available: {", ".join(stats)}')
        chosen = fields
    else:
        chosen = sorted(stats, key=lambda f: -field_score(stats[f]['share_of_flows']))[:top_k]

    rows = []
    for f in chosen:
        row = {'field': f, 'value': stats[f]['value'], 'value_range': stats[f]['range'],
               'share_of_flows': {c: r3(x) for c, x in stats[f]['share_of_flows'].items()}}
        if 'benign_percentile' in percentiles[f]:
            row['benign_percentile'] = percentiles[f]['benign_percentile']
        rows.append(row)
    return {
        'record_id': flow.uid,            # Zeek uid of the flow, when the source provides it
        'classes': classes,
        'reference': 'train-split flows of each class (benign without bulk sessions)',
        'how_to_read': 'share_of_flows = fraction of that class\'s train flows with a value in '
                       'value_range; benign_percentile = where the value sits among benign flows',
        'fields': rows,
    }
