"""Preprocessing and model bundle for the NETSLAB 5G O-RAN IDS flow classifier.

Everything learned from data (imputation values, category levels, benign reference
statistics) is learned in FlowPreprocessor.fit(), which must only ever see training rows.
"""
import numpy as np
import pandas as pd
import joblib

ID_COLS = ['uid', 'src_ip', 'dst_ip', 'src_port']          # identifiers: never used as features
LABEL_COLS = ['attack_category', 'attack_type', 'traffic_type']
CAT_COLS = ['proto', 'service', 'conn_state', 'history']
RAW_NUM_COLS = ['dst_port', 'duration', 'src_bytes', 'dst_bytes', 'missed_bytes', 'src_pkts',
                'src_ip_bytes', 'dst_pkts', 'dst_ip_bytes', 'ip_proto', 'http_trans_depth',
                'files_total_bytes', 'is_GET_mthd', 'http_status_error', 'is_file_transfered']
HIST_FLAGS = 'ShADadFfRrTtWwCcGgIiQq^'
# features compared against the benign reference profile
REF_COLS = ['duration', 'src_bytes', 'dst_bytes', 'src_pkts', 'dst_pkts', 'src_ip_bytes',
            'dst_ip_bytes', 'src_bytes_per_pkt', 'dst_bytes_per_pkt', 'pkts_per_sec', 'hist_len']


def _engineer(df):
    """Stateless feature engineering (no statistics learned here)."""
    X = pd.DataFrame(index=df.index)
    for c in RAW_NUM_COLS:
        X[c] = pd.to_numeric(df[c], errors='coerce')
    for c in CAT_COLS:
        X[c] = df[c].astype('object')
    # '-' in Zeek logs means "not observed": no app protocol for service, no flags for history
    X['service'] = X['service'].replace('-', 'none')
    X['history'] = X['history'].replace('-', np.nan)

    h = X['history'].fillna('').astype(str)
    X['hist_len'] = h.str.len()
    for ch in HIST_FLAGS:
        X[f'hist_{ch}'] = h.str.count('\\' + ch if ch == '^' else ch)

    X['bytes_ratio'] = X['src_bytes'] / (X['dst_bytes'] + 1)
    X['pkts_ratio'] = X['src_pkts'] / (X['dst_pkts'] + 1)
    X['src_bytes_per_pkt'] = X['src_ip_bytes'] / X['src_pkts'].where(X['src_pkts'] > 0)
    X['dst_bytes_per_pkt'] = X['dst_ip_bytes'] / X['dst_pkts'].where(X['dst_pkts'] > 0)
    X['pkts_per_sec'] = (X['src_pkts'] + X['dst_pkts']) / (X['duration'] + 1e-6)
    X['dst_port_wellknown'] = (X['dst_port'] < 1024).astype(float)
    return X


class FlowPreprocessor:
    def __init__(self, top_history=200, z_clip=50.0):
        self.top_history = top_history
        self.z_clip = z_clip

    def fit(self, df, is_benign):
        X = _engineer(df)
        is_benign = np.asarray(is_benign, dtype=bool)
        num = [c for c in X.columns if c not in CAT_COLS]
        self.num_cols_ = num
        # 1) imputation values (medians of training data)
        self.medians_ = X[num].median()
        Xn = X[num].fillna(self.medians_)
        # 2) category levels seen in training; rare history strings pooled into '__other__'
        self.categories_ = {}
        for c in CAT_COLS:
            vc = X[c].dropna().value_counts()
            keep = vc.index[:self.top_history] if c == 'history' else vc.index
            self.categories_[c] = sorted(map(str, keep)) + ['__other__', '__missing__']
        # 3) benign reference profile: robust centre/scale of log1p features on benign training rows
        B = np.log1p(Xn.loc[is_benign, REF_COLS].clip(lower=0))
        self.ref_median_ = B.median()
        q75, q25 = B.quantile(0.75), B.quantile(0.25)
        scale = (q75 - q25)
        scale = scale.where(scale > 1e-6, B.std())          # fall back to std when IQR is 0
        self.ref_scale_ = scale.where(scale > 1e-6, 1.0)
        self.n_benign_ref_ = int(is_benign.sum())
        self.feature_names_ = None
        self.feature_names_ = list(self.transform(df.iloc[:5]).columns)
        return self

    def transform(self, df):
        X = _engineer(df)
        X[self.num_cols_] = X[self.num_cols_].fillna(self.medians_)
        for c in CAT_COLS:
            levels = self.categories_[c]
            v = X[c].astype('object')
            v = v.where(v.notna(), '__missing__').astype(str)
            v = v.where(v.isin(levels), '__other__')
            X[c] = pd.Categorical(v, categories=levels)
        Z = (np.log1p(X[REF_COLS].clip(lower=0)) - self.ref_median_) / self.ref_scale_
        Z = Z.clip(-self.z_clip, self.z_clip)
        for c in REF_COLS:
            X[f'bz_{c}'] = Z[c]
        X['benign_dev_mean'] = Z.abs().mean(axis=1)       # how far the flow is from typical benign
        X['benign_dev_max'] = Z.abs().max(axis=1)
        return X if self.feature_names_ is None else X[self.feature_names_]


def save_bundle(path, preprocessor, model, classes, target):
    joblib.dump({'pre': preprocessor, 'model': model, 'classes': list(classes), 'target': target}, path)


def load_bundle(path):
    return joblib.load(path)


def predict(bundle, df):
    """Return predicted label and class probabilities for raw flows (CSV columns)."""
    X = bundle['pre'].transform(df)
    p = bundle['model'].predict(X)
    classes = bundle['classes']
    if p.ndim == 1:                                   # binary model
        p = np.column_stack([1 - p, p])
    out = pd.DataFrame(p, columns=[f'p_{c}' for c in classes], index=df.index)
    out.insert(0, 'predicted', np.array(classes)[p.argmax(1)])
    return out


def tree_digraph(bundle, cls, boosting_round=1, max_names=4, **kwargs):
    """Graphviz drawing of one tree, with categorical split codes replaced by their names.

    The model holds one tree per class per boosting round; `cls` picks the class and
    `boosting_round` (1-based) the round. Leaf values are log-odds added to that class's score.
    Needs the graphviz binary and Python package.
    """
    import html
    import re
    import lightgbm as lgb
    model, classes, cats = bundle['model'], bundle['classes'], bundle['pre'].categories_
    idx = (boosting_round - 1) * len(classes) + classes.index(cls)
    kwargs.setdefault('show_info', ['leaf_count'])
    kwargs.setdefault('precision', 3)
    g = lgb.create_tree_digraph(model, tree_index=idx, **kwargs)

    def names(feat, codes):
        return [cats[feat][int(c)] for c in codes.split('||')]

    def fix_label(m):
        feat = m.group(1)
        if feat not in cats:
            return m.group(0)
        full = re.search(r'tooltip="([^"]*)"', m.group(0))
        codes = full.group(1) if full else m.group(2)
        vals = names(feat, codes)
        shown = ', '.join(html.escape(v) for v in vals[:max_names])
        if len(vals) > max_names:
            shown += f', … (+{len(vals) - max_names})'
        line = re.sub(r'=<B>[^<]*</B>', f'∈ {{{shown}}}', m.group(0), count=1)
        tip = html.escape(', '.join(vals), quote=True)
        if full:
            return line.replace(full.group(0), f'tooltip="{tip}"')
        return line.replace('shape=rectangle', f'shape=rectangle tooltip="{tip}"')

    g.body = [re.sub(r'.*<B>(\w+)</B> =<B>([^<]*)</B>.*', fix_label, line) for line in g.body]
    g.attr(label=f'Boosting round {boosting_round}, tree for class "{cls}" '
                 f'(leaf value = log-odds added to the {cls} score; {model.num_trees()} trees in total)',
           labelloc='t', fontsize='18')
    return g
