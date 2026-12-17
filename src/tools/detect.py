"""Tool: run the trained LightGBM intrusion detector on a Flow."""
import ids_pipeline as P
from src.tools.common import bundle, model_id, r3
from src.tools.flow import Flow


def run_detector(flow: Flow) -> dict:
    """Run the trained LightGBM intrusion detector on the flow under investigation.

    Returns the model ID, predicted class, its probability (score), the gap between
    the top two class probabilities (margin_top1_top2), P(attack) and all class probabilities.
    """
    frame = flow.to_frame()                           # the 19 model features, identity dropped
    out = P.predict(bundle(), frame).iloc[0]
    probs = {c: r3(out[f'p_{c}']) for c in bundle()['classes']}
    top = sorted(probs.values(), reverse=True)
    return {
        'model_id': model_id(),
        'predicted_class': out['predicted'],
        'score': top[0],                              # probability of the predicted class
        'margin_top1_top2': r3(top[0] - top[1]),
        'p_attack': r3(1 - probs['benign']),
        'class_probabilities': probs,
    }
