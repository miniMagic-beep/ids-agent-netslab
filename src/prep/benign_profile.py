"""Statistical profile of BENIGN network traffic (train split only).

Uses the same de-duplicated, uid-hashed split as the detector and make_cases.py, so the
numbers describe exactly the benign reference the inspect_traffic tool compares against.
The test split is read only for a train-vs-test stability check (never fed to the agent).

Writes:
  artifacts/benign_profile.json        full statistics (machine-readable)
  reports/BENIGN_PROFILE.md            human-readable report
  reports/figures/benign_*.png         figures used by the report

Usage: python -m src.prep.benign_profile
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np
import pandas as pd

import ids_pipeline as P
from src.prep.make_cases import TARGET, load_split

ART, REP = Path('artifacts'), Path('reports')
FIG = REP / 'figures'
BULK_MIN = 1000   # a uid with this many benign flows is a 'bulk' session (see report §1)
QS = [.01, .05, .25, .5, .75, .95, .99]
BENIGN_C, ATTACK_C, INK, INK2 = '#257de0', '#f47230', '#191919', '#666666'

# derived per-flow measures (report only; the inspect tool uses raw dataset fields)
DERIVED = {
    'total_pkts': 'src_pkts + dst_pkts',
    'total_ip_bytes': 'src_ip_bytes + dst_ip_bytes',
    'src_bytes_per_pkt': 'src_ip_bytes / src_pkts (src_pkts > 0)',
    'dst_bytes_per_pkt': 'dst_ip_bytes / dst_pkts (dst_pkts > 0)',
    'pkts_per_sec': 'total_pkts / duration (duration > 0)',
    'hist_len': 'length of the Zeek history string',
}
KEY = ['duration', 'src_pkts', 'dst_pkts', 'total_pkts', 'src_bytes', 'dst_bytes',
       'total_ip_bytes', 'src_bytes_per_pkt', 'dst_bytes_per_pkt', 'pkts_per_sec']


def numeric_frame(df):
    X = pd.DataFrame({c: pd.to_numeric(df[c], errors='coerce') for c in P.RAW_NUM_COLS},
                     index=df.index)
    X['total_pkts'] = X.src_pkts + X.dst_pkts
    X['total_ip_bytes'] = X.src_ip_bytes + X.dst_ip_bytes
    X['src_bytes_per_pkt'] = X.src_ip_bytes / X.src_pkts.where(X.src_pkts > 0)
    X['dst_bytes_per_pkt'] = X.dst_ip_bytes / X.dst_pkts.where(X.dst_pkts > 0)
    X['pkts_per_sec'] = X.total_pkts / X.duration.where(X.duration > 0)
    X['hist_len'] = df['history'].astype(str).replace('-', '').str.len()
    return X


def describe(x):
    x = x.dropna()
    if x.empty:
        return {'n': 0}
    q = x.quantile(QS)
    med = float(q[.5])
    return {'n': int(len(x)), 'mean': float(x.mean()), 'std': float(x.std()),
            'min': float(x.min()), **{f'p{int(k * 100)}': float(v) for k, v in q.items()},
            'max': float(x.max()), 'iqr': float(q[.75] - q[.25]),
            'mad': float((x - med).abs().median()), 'zero_share': float((x == 0).mean())}


def cat_dist(s, top=10):
    s = s.astype(str)
    f = s.value_counts(normalize=True)
    return {'n_unique': int(s.nunique()), 'top': f.head(top).round(4).to_dict()}


def group_table(b, X, col, min_share=0.001):
    g = pd.concat([b[col].astype(str).rename(col), X], axis=1).groupby(col)
    t = pd.DataFrame({'flows': g.size(), 'share': g.size() / len(b)})
    for c in ['duration', 'total_pkts', 'src_pkts', 'dst_pkts', 'total_ip_bytes', 'dst_bytes_per_pkt']:
        t[f'median_{c}'] = g[c].median()
    return t[t.share >= min_share].sort_values('flows', ascending=False)


# ---------------------------------------------------------------- figures
def _style(ax):
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    ax.spines['left'].set_color('#bbbbbb'); ax.spines['bottom'].set_color('#bbbbbb')
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(axis='y', color='#eeeeee', lw=.8); ax.set_axisbelow(True)


def fig_distributions(Xb, Xa, path):
    cols = [('total_pkts', 'Packets per flow (src+dst)'), ('duration', 'Duration (s)'),
            ('total_ip_bytes', 'IP bytes per flow (src+dst)'), ('src_bytes_per_pkt', 'Bytes per packet (src side)')]
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.4))
    for ax, (c, title) in zip(axes.flat, cols):
        a, b = Xa[c].dropna(), Xb[c].dropna()
        lo = max(min(a[a > 0].min(), b[b > 0].min()), 1e-6)
        hi = max(a.max(), b.max())
        bins = np.logspace(np.log10(lo), np.log10(hi), 60)
        for x, col, lab in ((b, BENIGN_C, 'Benign (excl. bulk)'), (a, ATTACK_C, 'All attacks')):
            w = np.full(len(x), 100 / len(x))
            ax.hist(x.clip(lower=lo), bins=bins, weights=w, histtype='step', lw=2, color=col, label=lab)
        ax.axvline(b.median(), color=BENIGN_C, lw=1, ls='--')
        ax.text(b.median(), ax.get_ylim()[1] * .95, f' benign median\n {b.median():,.4g}',
                color=INK, fontsize=8, va='top')
        ax.set_xscale('log'); ax.set_title(title, fontsize=10, color=INK, loc='left')
        ax.set_ylabel('% of flows', fontsize=8, color=INK2); _style(ax)
    axes.flat[0].legend(frameon=False, fontsize=8, labelcolor=INK)
    fig.suptitle('Benign (excl. bulk sessions) vs attack flows (train split, log scale; zeros drawn at the left edge)',
                 fontsize=11, color=INK, x=.01, ha='left')
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


def fig_by_service(t, path):
    t = t.head(8).iloc[::-1]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    for ax, (c, title) in zip(axes, [('share', 'Share of benign flows (%)'),
                                      ('median_total_pkts', 'Median packets per flow')]):
        v = t[c] * (100 if c == 'share' else 1)
        ax.barh(t.index, v, color=BENIGN_C, height=.6)
        if c != 'share':
            ax.set_xscale('log'); ax.set_title(title + ' (log scale)', fontsize=10, color=INK, loc='left')
        for y, x in enumerate(v):
            ax.text(x, y, f' {x:,.1f}' if c == 'share' else f' {x:,.0f}', va='center', fontsize=8, color=INK)
        if c == 'share':
            ax.set_title(title, fontsize=10, color=INK, loc='left')
        _style(ax); ax.grid(False)
        ax.set_xticks([]); ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.spines['bottom'].set_visible(False)
    fig.suptitle('Benign traffic by detected service (train split, excl. bulk sessions)', fontsize=11, color=INK, x=.01, ha='left')
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


def fig_class_medians(cmp, path):
    cols = [('total_pkts', 'Median packets per flow'), ('duration', 'Median duration (s)')]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4))
    for ax, (c, title) in zip(axes, cols):
        v = cmp[c].sort_values()
        colors = [BENIGN_C if k.startswith('benign') else ATTACK_C for k in v.index]
        floor = 1e-4 if c == 'duration' else .5
        ax.barh(v.index, v.clip(lower=floor), color=colors, height=.6)
        for y, x in enumerate(v):
            ax.text(max(x, floor), y, f' {x:,.4g}', va='center', fontsize=8, color=INK)
        ax.set_xscale('log'); ax.set_title(title, fontsize=10, color=INK, loc='left')
        ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        _style(ax); ax.grid(False)
    fig.suptitle('Benign (blue) vs each attack class (train split, log scale)', fontsize=11,
                 color=INK, x=.01, ha='left')
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


# ---------------------------------------------------------------- report
def fmt(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return '–'
    x = float(x)
    if x == 0:
        return '0'
    if abs(x) >= 1000:
        return f'{x:,.0f}'
    if abs(x) >= 1:
        return f'{x:,.2f}'.rstrip('0').rstrip('.')
    return f'{x:.4g}'


def md_table(rows, header):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '---|' * len(header)]
    out += ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows]
    return '\n'.join(out)


def write_report(p, path):
    n, org = p['n_benign_train_flows'], p['organic']
    num, onum = p['numeric'], org['numeric']
    bulk, nz = p['bulk_sessions'], p['nonzero_share_by_class']
    s = lambda f, k: fmt(num[f][k])
    o = lambda f, k: fmt(onum[f][k])

    stat_fields = KEY + ['dst_port', 'http_trans_depth', 'files_total_bytes', 'missed_bytes']
    stat_rows = [[f'`{f}`', s(f, 'p5'), s(f, 'p25'), f'**{s(f, "p50")}**', s(f, 'p75'), s(f, 'p95'),
                  s(f, 'p99'), s(f, 'mean'), f'{num[f]["zero_share"] * 100:.1f} %', f'**{o(f, "p50")}**',
                  f'{o(f, "p25")} – {o(f, "p75")}'] for f in stat_fields]
    hdr = ['Field', 'p5', 'p25', 'Median', 'p75', 'p95', 'p99', 'Mean', '= 0',
           'Median excl. bulk', 'IQR range excl. bulk']

    def svc_rows(t):
        return [[f'`{k}`', f'{v["flows"]:,}', f'{v["share"] * 100:.1f} %', fmt(v['median_total_pkts']),
                 fmt(v['median_src_pkts']), fmt(v['median_dst_pkts']), fmt(v['median_duration']),
                 fmt(v['median_total_ip_bytes'])] for k, v in t.items()]
    svc_hdr = ['Service', 'Flows', 'Share', 'Median pkts', 'Median src pkts', 'Median dst pkts',
               'Median duration (s)', 'Median IP bytes']
    prt_rows = [[f'`{k}`', f'{v["flows"]:,}', f'{v["share"] * 100:.1f} %', fmt(v['median_total_pkts']),
                 fmt(v['median_duration']), fmt(v['median_total_ip_bytes'])]
                for k, v in org['by_proto'].items()]

    cats, ocats = p['categorical'], org['categorical']
    cat_lines = []
    for c in ['proto', 'service', 'conn_state', 'history']:
        top = ', '.join(f'`{k}` {v * 100:.1f} %' for k, v in list(ocats[c]['top'].items())[:6])
        cat_lines.append(f'| `{c}` | {cats[c]["n_unique"]} | {top} |')
    ports = ', '.join(f'{k} ({v * 100:.1f} %)' for k, v in list(org['top_dst_ports'].items())[:10])

    cmp = p['class_medians']
    classes = ['benign'] + [c for c in cmp if c != 'benign']
    cmp_rows = [[f'`{f}`', f'**{fmt(cmp["benign"][f])}**', f'**{fmt(onum[f]["p50"])}**']
                + [fmt(cmp[c][f]) for c in classes[1:]] for f in KEY]
    att = [c for c in classes if c != 'benign']
    zero_payload = [c for c in att if cmp[c]['src_bytes'] == 0 and cmp[c]['dst_bytes'] == 0]
    fastest = max(att, key=lambda c: cmp[c]['pkts_per_sec'])

    st = p['stability_train_vs_test']
    st_rows = [[f'`{f}`', fmt(v['train_median']), fmt(v['test_median']),
                fmt(v['train_median_excl_bulk']), fmt(v['test_median_excl_bulk'])] for f, v in st.items()]

    sess = p['sessions']
    tp, otp, odu = num['total_pkts'], onum['total_pkts'], onum['duration']
    osvc = org['by_service']
    dns, http = osvc.get('dns', {}), osvc.get('http', {})
    ratio = onum['dst_bytes']['p50'] / max(onum['src_bytes']['p50'], 1)

    text = f"""# Benign Traffic Profile: NetsLab 5G O-RAN IDD

*Generated by `python -m src.prep.benign_profile`. All statistics are from benign flows in the
**training split** (n = {n:,}), the same reference that `inspect_traffic` compares cases
against. The test split appears only in the stability check (§6). Full numbers are in
`artifacts/benign_profile.json`.*

## Summary

1. **The median benign flow has {fmt(tp['p50'])} packets, but that figure is misleading.**
   {bulk['n_sessions']} benign HTTP sessions (Zeek `uid`s) contain {bulk['flows_per_session']} flows
   each. Within a session the flows are near-identical: {fmt(bulk['median_duration'])} s,
   {fmt(bulk['median_total_pkts'])} packets (train median), a {fmt(bulk['median_src_bytes'])}-byte upload.
   Together these "bulk" sessions are **{bulk['share_train'] * 100:.0f} % of benign train flows**
   (and {bulk['share_test'] * 100:.0f} % of benign test flows). They pull the median, the p75 and
   the p95 toward their own values.
2. **Without the bulk sessions, the median benign flow has {fmt(otp['p50'])} packets**
   ({o('src_pkts', 'p50')} sent, {o('dst_pkts', 'p50')} received). It lasts {fmt(odu['p50'])} s
   and moves {o('total_ip_bytes', 'p50')} IP bytes. This median is close in the train and test
   splits ({fmt(p['stability_train_vs_test']['total_pkts']['train_median_excl_bulk'])} vs
   {fmt(p['stability_train_vs_test']['total_pkts']['test_median_excl_bulk'])}). The all-flows median
   is not: {fmt(p['stability_train_vs_test']['total_pkts']['train_median'])} vs
   {fmt(p['stability_train_vs_test']['total_pkts']['test_median'])} (§6).
3. **Benign traffic is a mix of very different services.** Outside the bulk sessions, DNS
   ({dns.get('share', 0) * 100:.0f} % of flows) has a median of {fmt(dns.get('median_total_pkts'))}
   packets in {fmt(dns.get('median_duration'))} s. HTTP ({http.get('share', 0) * 100:.0f} %) has a
   median of {fmt(http.get('median_total_pkts'))} packets. A single benign median therefore says
   little: compare a case with benign flows **of the same service** (§4).
4. **The distributions are heavily right-skewed.** The mean packet count is {fmt(tp['mean'])}
   and the p99 is {fmt(tp['p99'])}. Use medians and percentiles, not means and standard deviations.
5. **Packet count alone does not separate attacks from benign.** Attack-class medians range from
   {fmt(min(cmp[c]['total_pkts'] for c in att))} to {fmt(max(cmp[c]['total_pkts'] for c in att))}
   packets, against {fmt(otp['p50'])} for benign flows outside the bulk sessions. Payload is the
   clearer signal for floods and scans. The median {', '.join(zero_payload)} flow carries
   **0 payload bytes**, while the median benign flow sends {o('src_bytes', 'p50')} B and receives
   {o('dst_bytes', 'p50')} B. The other attack classes ({', '.join(c for c in att if c not in zero_payload)})
   have medians close to organic benign traffic on every field here. Per-flow medians alone do not
   separate them (§5).

## 1. Data used

| Item | Value |
|---|---|
| Source file | `ids/Network_Dataset.csv` (1,723,817 flows) |
| Cleaning | exact duplicates and label-ambiguous rows removed (same as the detector) |
| Split | `uid` hashed into 20 buckets: 14 train / 3 val / 3 test (same as the detector) |
| Benign flows profiled | **{n:,}** (train split) |
| Benign Zeek sessions (`uid`) | {sess['n_uids']:,} |
| Bulk sessions (≥ {BULK_MIN:,} flows each) | {bulk['n_sessions_train']} in train ({bulk['share_train'] * 100:.1f} % of flows), {bulk['n_sessions_test']} in test ({bulk['share_test'] * 100:.1f} %) |
| Benign flows outside bulk sessions | {org['n']:,} |

Each row is one Zeek connection record. "Packets" means `src_pkts` + `dst_pkts`. "IP bytes"
includes headers (`*_ip_bytes`). `src_bytes` and `dst_bytes` count payload only. "src" is the
side that opened the connection.

**Why two views.** The all-flows view is the reference the detector and `inspect_traffic` use
today (`artifacts/benign_stats.json`). The view without bulk sessions describes the varied,
organic benign traffic. Both views are reported throughout.

## 2. Central tendency and spread

"= 0" is the share of flows where the field is exactly zero (all-flows view).

{md_table(stat_rows, hdr)}

Derived fields: {'; '.join(f'`{k}` = {v}' for k, v in DERIVED.items() if k in KEY)}.

**Observations**
- **Packets per flow:** median {fmt(tp['p50'])}, IQR {fmt(tp['iqr'])}. 90 % of flows have between
  {fmt(tp['p5'])} and {fmt(tp['p95'])} packets. Without the bulk sessions, the median is
  {fmt(otp['p50'])} and the IQR {fmt(otp['iqr'])}.
- **Repeated values:** in the all-flows view, duration has the same value at the median and the
  p75 ({s('duration', 'p50')} s), and so does `src_pkts` at the p75 and p95 ({s('src_pkts', 'p75')}).
  Both come from the bulk sessions, not from a natural cluster of benign traffic.
- **Direction:** outside the bulk sessions, benign flows receive more than they send. The median
  received payload ({o('dst_bytes', 'p50')} B) is {ratio:.1f}× the median sent payload
  ({o('src_bytes', 'p50')} B).
- **Packet size:** outside the bulk sessions, the median packet is {o('src_bytes_per_pkt', 'p50')} B
  sent and {o('dst_bytes_per_pkt', 'p50')} B received.
- **Almost-always-zero fields:** `http_status_error` is non-zero in only
  {nz['http_status_error']['benign'] * 100:.2f} % of benign flows. `missed_bytes` is non-zero in
  {nz['missed_bytes']['benign'] * 100:.2f} %.

![Benign vs attack distributions](figures/benign_distributions.png)

## 3. Categorical tendencies (excluding bulk sessions)

| Field | Distinct values (all flows) | Most common values (share of benign flows) |
|---|---|---|
{chr(10).join(cat_lines)}

Most common destination ports: {ports}.

All flows in the bulk sessions are `http`, port 80, `conn_state = SF`. Including them raises
`http` to {cats['service']['top'].get('http', 0) * 100:.1f} % and `SF` to
{cats['conn_state']['top'].get('SF', 0) * 100:.1f} %.

## 4. By service and protocol (excluding bulk sessions)

{md_table(svc_rows(osvc), svc_hdr)}

`-` means Zeek recognised no application protocol. Services under 0.1 % of flows are omitted.

{md_table(prt_rows, ['Protocol', 'Flows', 'Share', 'Median pkts', 'Median duration (s)', 'Median IP bytes'])}

![Benign traffic by service](figures/benign_by_service.png)

## 5. How benign differs from each attack class

Medians per class, train split. The attack classes are included unfiltered.

{md_table(cmp_rows, ['Field', '**benign (all)**', '**benign (excl. bulk)**'] + att)}

![Benign vs attack medians](figures/benign_vs_attacks.png)

- **Payload:** median benign flows carry payload in both directions. The median
  {', '.join(zero_payload)} flow carries none.
- **Packet size:** {', '.join(zero_payload)} received packets have a median of
  {fmt(min(cmp[c]['dst_bytes_per_pkt'] for c in zero_payload))}–{fmt(max(cmp[c]['dst_bytes_per_pkt'] for c in zero_payload))} B
  (headers only). Organic benign has {o('dst_bytes_per_pkt', 'p50')} B, and bruteforce and web sit
  on either side of it.
- **Rate:** `{fastest}` flows are short bursts. Their median is {fmt(cmp[fastest]['pkts_per_sec'])}
  packets/s, against {o('pkts_per_sec', 'p50')} for benign.
- **Packet count and duration overlap** organic benign traffic for most attack classes. On their
  own they are weak signals. Compared with the all-flows benign reference, every attack class looks
  "small". That contrast is mostly the bulk sessions, not a real property of benign traffic.

## 6. Stability: train vs test benign flows

The test split is used here only to check whether the reference holds on held-out sessions.

{md_table(st_rows, ['Field', 'Train median (all)', 'Test median (all)', 'Train median (excl. bulk)', 'Test median (excl. bulk)'])}

With all flows, the packet and byte medians move by more than an order of magnitude between splits. The bulk sessions are
{bulk['share_train'] * 100:.0f} % of train and {bulk['share_test'] * 100:.0f} % of test, and the
one in test differs from the two in train. Without them, the medians stay within about 1.5× of each
other in both splits.

## 7. Consequences for the inspector and the detector

1. **`inspect_traffic` robust z-scores are skewed.** The reference in `benign_stats.json` includes
   the bulk sessions. For `duration`, it uses IQR = {fmt(num['duration']['iqr'])} s with the
   median and p75 both set by the bulk sessions. A case is therefore compared against a
   reference that is {bulk['share_train'] * 100:.0f} % made of two repetitive HTTP sessions.
   **Suggestion (not applied):** build the reference without the bulk sessions, or per service.
   This changes the tool's output, so I did not change it without asking.
2. **The detector's benign profile features (`bz_*`) were fitted on the same benign train rows,
   including the bulk sessions.** They are on a log scale, which softens the effect but does not
   remove it. Retraining is outside this task and needs your decision (CLAUDE.md §11).
3. **`http_status_error` > 0 is a strong, explainable signal.** It occurs in
   {nz['http_status_error']['benign'] * 100:.2f} % of benign flows but in
   {nz['http_status_error']['web'] * 100:.1f} % of web-attack flows. The other attack classes have
   low rates (ddos {nz['http_status_error']['ddos'] * 100:.1f} %). `missed_bytes` is useless: it is
   essentially 0 for every class (at most {max(nz['missed_bytes'].values()) * 100:.2f} %).

## 8. Caveats

1. **Per flow, not per session.** Weighted by session instead (the median over sessions of each
   session's median packet count), the median packet count is
   {fmt(sess['per_uid_median_total_pkts'])}.
2. **One lab testbed.** These numbers describe benign traffic from the NetsLab capture hosts. They
   will not transfer to another network without recalibration. The detector report (§8.3) shows
   false alarms rising on unseen hosts.
3. **Duplicates removed**, as in the detector, so repeated identical flows count once.
4. **The bulk threshold** (≥ {BULK_MIN:,} flows per `uid`) is a reporting choice. The gap is
   wide: the largest non-bulk benign session has {fmt(bulk['largest_non_bulk_session'])} flows.
5. **Derived fields** (`total_pkts`, bytes per packet, packets per second) are for interpretation.
   `inspect_traffic` compares raw dataset fields only.
"""
    path.write_text(text)

def main():
    train, test = load_split()
    b, bt = train[train[TARGET] == 'benign'], test[test[TARGET] == 'benign']
    Xb, Xbt, Xtr = numeric_frame(b), numeric_frame(bt), numeric_frame(train)

    # bulk sessions: a few uids with thousands of near-identical flows each
    uid_counts, uid_counts_t = b['uid'].value_counts(), bt['uid'].value_counts()
    is_bulk = b['uid'].map(uid_counts) >= BULK_MIN
    is_bulk_t = bt['uid'].map(uid_counts_t) >= BULK_MIN
    bo, Xo = b[~is_bulk], Xb[~is_bulk]
    Xbk = Xb[is_bulk]
    bulk = {'n_sessions': int((uid_counts >= BULK_MIN).sum() + (uid_counts_t >= BULK_MIN).sum()),
            'n_sessions_train': int((uid_counts >= BULK_MIN).sum()),
            'n_sessions_test': int((uid_counts_t >= BULK_MIN).sum()),
            'flows_per_session': ', '.join(f'{x:,}' for x in sorted(set(uid_counts[uid_counts >= BULK_MIN])
                                                                     | set(uid_counts_t[uid_counts_t >= BULK_MIN]))),
            'share_train': float(is_bulk.mean()), 'share_test': float(is_bulk_t.mean()),
            'median_duration': float(Xbk.duration.median()),
            'median_total_pkts': float(Xbk.total_pkts.median()),
            'median_src_bytes': float(Xbk.src_bytes.median()),
            'largest_non_bulk_session': int(uid_counts[uid_counts < BULK_MIN].iloc[0])}

    numeric = {c: describe(Xb[c]) for c in Xb.columns}
    organic = {
        'n': int(len(bo)),
        'numeric': {c: describe(Xo[c]) for c in Xo.columns},
        'categorical': {c: cat_dist(bo[c]) for c in P.CAT_COLS},
        'top_dst_ports': bo['dst_port'].astype(str).value_counts(normalize=True).head(15).round(4).to_dict(),
        'by_service': group_table(bo, Xo, 'service').round(4).to_dict(orient='index'),
        'by_proto': group_table(bo, Xo, 'proto').round(4).to_dict(orient='index'),
    }

    per_uid_med = Xb['total_pkts'].groupby(b['uid']).median()
    sessions = {'n_uids': int(len(uid_counts)), 'largest_uid_flows': int(uid_counts.iloc[0]),
                'top10_uid_share': float(uid_counts.head(10).sum() / len(b)),
                'per_uid_median_total_pkts': float(per_uid_med.median())}

    class_medians = Xtr[KEY].groupby(train[TARGET]).median()
    nonzero = {c: (Xtr[c] > 0).groupby(train[TARGET]).mean().to_dict()
               for c in ['http_status_error', 'missed_bytes']}
    stability = {c: {'train_median': float(Xb[c].median()), 'test_median': float(Xbt[c].median()),
                     'train_median_excl_bulk': float(Xo[c].median()),
                     'test_median_excl_bulk': float(Xbt[c][~is_bulk_t].median())}
                 for c in ['duration', 'total_pkts', 'src_pkts', 'dst_pkts', 'total_ip_bytes',
                           'src_bytes_per_pkt', 'dst_bytes_per_pkt']}

    profile = {
        'description': 'Benign traffic profile, train split, de-duplicated (see src/prep/benign_profile.py). '
                       "'numeric'/'categorical' = all benign flows; 'organic' = excluding bulk sessions.",
        'n_benign_train_flows': int(len(b)), 'n_benign_test_flows': int(len(bt)),
        'bulk_session_min_flows': BULK_MIN, 'bulk_sessions': bulk,
        'derived_fields': DERIVED,
        'numeric': numeric,
        'categorical': {c: cat_dist(b[c]) for c in P.CAT_COLS},
        'organic': organic,
        'sessions': sessions,
        'class_medians': class_medians.to_dict(orient='index'),
        'nonzero_share_by_class': nonzero,
        'stability_train_vs_test': stability,
    }
    ART.mkdir(exist_ok=True); FIG.mkdir(parents=True, exist_ok=True)
    (ART / 'benign_profile.json').write_text(json.dumps(profile, indent=1, default=float))

    cm = class_medians.rename(index={'benign': 'benign (all flows)'})
    cm.loc['benign (excl. bulk)'] = Xo[KEY].median()
    fig_distributions(Xo, Xtr[train[TARGET] != 'benign'], FIG / 'benign_distributions.png')
    fig_by_service(group_table(bo, Xo, 'service'), FIG / 'benign_by_service.png')
    fig_class_medians(cm, FIG / 'benign_vs_attacks.png')
    write_report(profile, REP / 'BENIGN_PROFILE.md')

    tp, otp = numeric['total_pkts'], organic['numeric']['total_pkts']
    print(f'benign train flows: {len(b):,} ({bulk["share_train"]:.1%} in {bulk["n_sessions_train"]} bulk sessions)')
    print(f'median packets/flow: {tp["p50"]:g} all flows | {otp["p50"]:g} excluding bulk sessions')
    print(f'wrote {ART}/benign_profile.json, {REP}/BENIGN_PROFILE.md, 3 figures in {FIG}/')


if __name__ == '__main__':
    main()
