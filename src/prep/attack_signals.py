"""Which flow parameters separate each attack class from benign traffic? (train split only)

For every parameter x attack class:
  separation = 2 * AUC - 1, where AUC = P(random attack flow > random benign flow)
               +1: attack always higher, -1: attack always lower, 0: no difference.
               Same as Cliff's delta; scale-free, so it works on skewed fields.
  above_benign_p99 / below_benign_p1 = share of attack flows outside the normal benign range.
  flag = 'strong'   if |separation| >= 0.6
         'moderate' if |separation| >= 0.3
Benign reference = benign train flows EXCLUDING the bulk sessions (see reports/BENIGN_PROFILE.md);
the all-flows benign numbers are included too for comparison.

Writes artifacts/attack_signals.json, reports/figures/attack_signals_heatmap.png and the
dashboard's data files artifacts/dashboard/{signals,ranges,categories}.json.
Usage: python -m src.prep.attack_signals
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from src.prep.benign_profile import BULK_MIN, numeric_frame
from src.prep.make_cases import TARGET, load_split

ART, FIG = Path('artifacts'), Path('reports/figures')
SAMPLE, SEED = 40_000, 0
STRONG, MODERATE = 0.6, 0.3
QS = {'p1': .01, 'p5': .05, 'p25': .25, 'p50': .5, 'p75': .75, 'p95': .95, 'p99': .99}

# (field, label, unit, group)
PARAMS = [
    ('bytes_per_sec', 'Data rate', 'bytes/s', 'Rate'),
    ('pkts_per_sec', 'Packet rate', 'pkts/s', 'Rate'),
    ('duration', 'Duration', 's', 'Timing'),
    ('total_pkts', 'Packets (both directions)', 'pkts', 'Volume'),
    ('src_pkts', 'Packets sent', 'pkts', 'Volume'),
    ('dst_pkts', 'Packets received', 'pkts', 'Volume'),
    ('src_bytes', 'Payload sent', 'bytes', 'Volume'),
    ('dst_bytes', 'Payload received', 'bytes', 'Volume'),
    ('total_ip_bytes', 'IP bytes (both directions)', 'bytes', 'Volume'),
    ('src_bytes_per_pkt', 'Bytes per packet sent', 'bytes', 'Packet size'),
    ('dst_bytes_per_pkt', 'Bytes per packet received', 'bytes', 'Packet size'),
    ('pkts_ratio', 'Sent / received packets', 'ratio', 'Symmetry'),
    ('reply_share', 'Share of packets that are replies', 'fraction', 'Symmetry'),
    ('hist_len', 'TCP/flag history length', 'events', 'Connection'),
    ('http_trans_depth', 'HTTP requests in flow', 'count', 'HTTP'),
    ('http_status_error', 'HTTP error status', '0/1', 'HTTP'),
    ('is_GET_mthd', 'HTTP GET', '0/1', 'HTTP'),
    ('files_total_bytes', 'File bytes transferred', 'bytes', 'HTTP'),
]
CATS = ['conn_state', 'service', 'proto']
CONN_STATE_MEANING = {
    'SF': 'normal open and close', 'S0': 'SYN sent, no reply', 'REJ': 'connection rejected',
    'S1': 'established, not closed', 'RSTO': 'originator aborted', 'RSTR': 'responder aborted',
    'OTH': 'no SYN seen (mid-stream)', 'SH': 'SYN+FIN, no SYN-ACK', 'SHR': 'responder SYN-ACK+FIN only',
    'RSTOS0': 'SYN then RST, no SYN-ACK', 'RSTRH': 'responder SYN-ACK then RST', 'S2': 'originator closed only',
    'S3': 'responder closed only',
}


def features(df):
    X = numeric_frame(df)
    X['bytes_per_sec'] = X.total_ip_bytes / X.duration.where(X.duration > 0)
    X['pkts_ratio'] = X.src_pkts / (X.dst_pkts + 1)
    X['reply_share'] = X.dst_pkts / X.total_pkts.where(X.total_pkts > 0)
    return X


def quant(x):
    x = x.dropna()
    q = x.quantile(list(QS.values())).values
    return {k: float(v) for k, v in zip(QS, q)} | {'n': int(len(x)), 'mean': float(x.mean())}


def separation(a, b, rng):
    a, b = a.dropna(), b.dropna()
    if len(a) == 0 or len(b) == 0:
        return None
    a = a.sample(min(len(a), SAMPLE), random_state=rng)
    b = b.sample(min(len(b), SAMPLE), random_state=rng)
    y = np.r_[np.ones(len(a)), np.zeros(len(b))]
    return float(2 * roc_auc_score(y, np.r_[a.values, b.values]) - 1)


def flag(s):
    return 'strong' if s is not None and abs(s) >= STRONG else 'moderate' if s is not None and abs(s) >= MODERATE else 'none'


def main():
    train, _ = load_split()
    X = features(train)
    y = train[TARGET].astype(str)
    uidn = train['uid'].map(train.loc[y == 'benign', 'uid'].value_counts())
    bulk = (y == 'benign') & (uidn >= BULK_MIN)
    groups = {'benign': (y == 'benign') & ~bulk, 'benign_all': y == 'benign'}
    attacks = sorted(c for c in y.unique() if c != 'benign')
    groups |= {c: y == c for c in attacks}

    ben = X[groups['benign']]
    params = []
    for f, label, unit, grp in PARAMS:
        p1, p99 = ben[f].quantile(.01), ben[f].quantile(.99)
        entry = {'field': f, 'label': label, 'unit': unit, 'group': grp,
                 'benign_range': [float(p1), float(p99)],
                 'stats': {g: quant(X.loc[m, f]) for g, m in groups.items()}, 'vs_benign': {}}
        for c in attacks:
            a = X.loc[groups[c], f].dropna()
            s = separation(a, ben[f], SEED)
            entry['vs_benign'][c] = {
                'separation': s, 'flag': flag(s),
                'direction': None if s is None else ('higher' if s > 0 else 'lower'),
                'above_benign_p99': float((a > p99).mean()) if len(a) else None,
                'below_benign_p1': float((a < p1).mean()) if len(a) else None}
        entry['max_abs_separation'] = max(abs(v['separation'] or 0) for v in entry['vs_benign'].values())
        params.append(entry)
    params.sort(key=lambda e: -e['max_abs_separation'])

    cats = {}
    for c in CATS:
        vals = train.loc[groups['benign'] | (y != 'benign'), c].astype(str).value_counts().index[:10].tolist()
        cats[c] = {'values': vals, 'meaning': CONN_STATE_MEANING if c == 'conn_state' else {},
                   'share': {g: train.loc[m, c].astype(str).value_counts(normalize=True)
                             .reindex(vals, fill_value=0).round(4).to_dict() for g, m in groups.items()}}

    out = {'description': __doc__.split('\n\n')[0], 'method': {
               'separation': '2*AUC-1 (Cliff\'s delta) of attack vs benign values; +1 attack always higher, -1 always lower',
               'strong': STRONG, 'moderate': MODERATE, 'benign_reference': 'benign train flows excluding bulk sessions',
               'benign_range': 'benign p1-p99', 'sample_per_group': SAMPLE, 'seed': SEED},
           'classes': attacks, 'n': {g: int(m.sum()) for g, m in groups.items()},
           'params': params, 'categorical': cats}
    ART.mkdir(exist_ok=True)
    (ART / 'attack_signals.json').write_text(json.dumps(out, indent=1))
    heatmap(params, attacks, FIG / 'attack_signals_heatmap.png')
    export_dashboard(out)

    print(f'{"parameter":28s}' + ''.join(f'{c:>12s}' for c in attacks))
    for e in params:
        print(f'{e["label"][:28]:28s}' + ''.join(
            f'{e["vs_benign"][c]["separation"]:+8.2f}{"**" if e["vs_benign"][c]["flag"] == "strong" else " *" if e["vs_benign"][c]["flag"] == "moderate" else "  "}  '
            for c in attacks))
    print('** strong (|sep| >= 0.6), * moderate (>= 0.3); + attack higher than benign, - lower')


def _sig(x, n=4):
    return None if x is None or not np.isfinite(x) else float(f'{x:.{n}g}')


def export_dashboard(out, folder=ART / 'dashboard'):
    """Flat row tables for the interactive dashboard: {rows, meta} JSON, meta carries this script."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = [{'label': 'attack_signals.py', 'value': Path(__file__).read_text(), 'type': 'code', 'lang': 'python'},
            {'label': 'Input', 'value': 'ids/Network_Dataset.csv (NetsLab 5G O-RAN IDD), train split, de-duplicated'},
            {'label': 'Command', 'value': 'python -m src.prep.attack_signals'}]
    signals, ranges, cats = [], [], []
    for rank, e in enumerate(out['params']):
        lo, hi = e['benign_range']
        for c, v in e['vs_benign'].items():
            signals.append({'param': e['field'], 'label': e['label'], 'unit': e['unit'], 'group': e['group'],
                            'rank': rank, 'cls': c, 'separation': None if v['separation'] is None else round(v['separation'], 2) + 0.0, 'flag': v['flag'], 'direction': v['direction'],
                            'pct_above_benign_p99': round(100 * v['above_benign_p99'], 1),
                            'pct_below_benign_p1': round(100 * v['below_benign_p1'], 1),
                            'attack_median': _sig(e['stats'][c]['p50']),
                            'benign_median': _sig(e['stats']['benign']['p50'])})
        for g, st in e['stats'].items():
            ranges.append({'param': e['field'], 'label': e['label'], 'unit': e['unit'], 'grp': g,
                           **{k: _sig(st[k]) for k in ['p5', 'p25', 'p50', 'p75', 'p95']},
                           'n': st['n'], 'benign_p1': _sig(lo), 'benign_p99': _sig(hi)})
    for f, v in out['categorical'].items():
        for g, sh in v['share'].items():
            for val in v['values']:
                cats.append({'field': f, 'value': val, 'meaning': v['meaning'].get(val, ''), 'grp': g,
                             'share_pct': round(100 * sh[val], 1)})
    for name, rows in [('signals', signals), ('ranges', ranges), ('categories', cats)]:
        (folder / f'{name}.json').write_text(json.dumps({'rows': rows, 'meta': meta}))


def heatmap(params, attacks, path):
    M = np.array([[e['vs_benign'][c]['separation'] or 0 for c in attacks] for e in params])
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list('div', ['#257de0', '#d9d9d9', '#ec4647'])
    fig, ax = plt.subplots(figsize=(7.5, 8))
    ax.imshow(M, cmap=cmap, vmin=-1, vmax=1, aspect='auto')
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            v = M[i, j]
            mark = ' ⚑' if abs(v) >= STRONG else ''
            ax.text(j, i, f'{v:+.2f}{mark}', ha='center', va='center', fontsize=8,
                    color='white' if abs(v) >= .55 else '#191919', fontweight='bold' if abs(v) >= STRONG else 'normal')
    ax.set_xticks(range(len(attacks)), attacks, fontsize=9)
    ax.set_yticks(range(len(params)), [e['label'] for e in params], fontsize=8.5)
    ax.xaxis.tick_top()
    ax.set_xticks(np.arange(-.5, len(attacks)), minor=True); ax.set_yticks(np.arange(-.5, len(params)), minor=True)
    ax.grid(which='minor', color='white', lw=2); ax.tick_params(which='both', length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title('How each attack class differs from benign (separation = 2·AUC − 1)\n'
                 'red = attack higher, blue = attack lower; ⚑ = strong (|sep| ≥ 0.6)',
                 fontsize=10, loc='left', pad=34)
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


if __name__ == '__main__':
    main()
