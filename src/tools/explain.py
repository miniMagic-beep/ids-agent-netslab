"""Tool: local SHAP explanation of the detector's output for the flow under investigation.

Uses LightGBM's built-in TreeSHAP (`pred_contrib=True`). It is the same algorithm as
shap.TreeExplainer and handles our categorical features natively. Values are on the raw
margin (log-odds) scale of one class: base_value + sum(contributions) = that class's margin.
"""
import numpy as np

from src.tools.common import ToolError, bundle, model_id, r3
from src.tools.flow import Flow


def explain_prediction(flow: Flow, target_class: str | None = None, top_k: int = 6) -> dict:
    """Explain which features pushed the detector towards (or away from) one class.

    target_class: the class to explain; by default the class the detector predicted.
        One of 'benign', 'bruteforce', 'ddos', 'dos', 'probe', 'web'.
    top_k: how many features to report, largest contributions first.

    Each feature gets a SHAP value on the log-odds scale of target_class: positive = pushes the
    detector towards that class, negative = pushes it away. base_value (the model's average)
    plus all SHAP values gives the class's margin.
    """
    b = bundle()
    classes = b['classes']
    X = b['pre'].transform(flow.to_frame())          # the detector's own input features
    if target_class is None:
        probs = b['model'].predict(X)[0]
        target_class = classes[int(np.argmax(probs))]
    if target_class not in classes:
        raise ToolError(f'unknown class {target_class!r}; classes: {classes}')

    n_features = X.shape[1]
    contrib = b['model'].predict(X, pred_contrib=True)[0]       # (n_features + 1) values per class
    block = contrib.reshape(len(classes), n_features + 1)[classes.index(target_class)]
    phi, base = block[:n_features], block[n_features]           # SHAP values, then the base value
    order = np.argsort(-np.abs(phi))[:top_k]
    features = [{'feature': X.columns[i],
                 'value': X.iloc[0, i] if isinstance(X.iloc[0, i], str) else r3(X.iloc[0, i]),
                 'shap': r3(phi[i]),
                 'direction': f'supports {target_class}' if phi[i] > 0 else f'opposes {target_class}'}
                for i in order]
    return {
        'model_id': model_id(),
        'explained_class': target_class,
        'scale': 'log-odds (raw margin) of the explained class',
        'base_value': r3(base),
        'margin': r3(base + phi.sum()),
        'top_features': features,
    }
