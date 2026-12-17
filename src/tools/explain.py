"""Tool: local explanation of the detector's output for one case.

Uses LightGBM's built-in TreeSHAP (`pred_contrib=True`). It is the same algorithm as
shap.TreeExplainer and handles our categorical features natively. Values are on the raw
margin (log-odds) scale of one class: base_value + sum(contributions) = that class's margin.
"""
import numpy as np

from src.tools.common import ToolError, bundle, get_case, r3


def explain_prediction(case_id: str, target_class: str | None = None, top_k: int = 6) -> dict:
    b = bundle()
    classes = b['classes']
    X = b['pre'].transform(get_case(case_id))
    if target_class is None:
        probs = b['model'].predict(X)[0]
        target_class = classes[int(np.argmax(probs))]
    if target_class not in classes:
        raise ToolError(f'unknown class {target_class!r}; classes: {classes}')

    nf = X.shape[1]
    contrib = b['model'].predict(X, pred_contrib=True)[0]       # (n_features + 1) per class
    block = contrib.reshape(len(classes), nf + 1)[classes.index(target_class)]
    phi, base = block[:nf], block[nf]
    order = np.argsort(-np.abs(phi))[:top_k]
    feats = [{'feature': X.columns[i],
              'value': X.iloc[0, i] if isinstance(X.iloc[0, i], str) else r3(X.iloc[0, i]),
              'shap': r3(phi[i]),
              'direction': f'supports {target_class}' if phi[i] > 0 else f'opposes {target_class}'}
             for i in order]
    return {
        'case_id': case_id,
        'explained_class': target_class,
        'scale': 'log-odds (raw margin) of the explained class',
        'base_value': r3(base),
        'margin': r3(base + phi.sum()),
        'top_features': feats,
    }
