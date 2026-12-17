"""Run the trained IDS model on network flows.

Run as a script:
    python infer.py                     # demo: one example flow + 10 random flows from the dataset
    python infer.py my_flows.csv        # classify every flow in a CSV, save infer_predictions.csv

Or import it:
    from infer import load_model, classify
    model = load_model()
    print(classify(model, my_dataframe))
"""
import sys
import pandas as pd
import ids_pipeline as P

MODEL_PATH = 'ids_lgbm_bundle.joblib'
ATTACK_THRESHOLD = 0.5   # flag a flow as an attack when P(attack) = 1 - P(benign) >= this; raise it to cut false alarms

REQUIRED_COLUMNS = ['proto', 'service', 'conn_state', 'history', 'dst_port', 'duration',
                    'src_bytes', 'dst_bytes', 'missed_bytes', 'src_pkts', 'src_ip_bytes',
                    'dst_pkts', 'dst_ip_bytes', 'ip_proto', 'http_trans_depth',
                    'files_total_bytes', 'is_GET_mthd', 'http_status_error', 'is_file_transfered']


def load_model(path=MODEL_PATH):
    """Load the fitted preprocessor + LightGBM model + class names (load once, reuse)."""
    return P.load_bundle(path)


def classify(model, flows, threshold=ATTACK_THRESHOLD):
    """Classify flows.

    flows: a pandas DataFrame, a list of dicts, or a single dict with REQUIRED_COLUMNS.
    Returns a DataFrame with the predicted class, P(attack), an is_attack flag and per-class probabilities.
    """
    if isinstance(flows, dict):
        flows = [flows]
    flows = pd.DataFrame(flows).reset_index(drop=True)
    missing = [c for c in REQUIRED_COLUMNS if c not in flows.columns]
    if missing:
        raise ValueError(f'missing columns: {missing}')

    out = P.predict(model, flows)                         # preprocessing + model, as in training
    out.insert(1, 'p_attack', 1 - out['p_benign'])
    out.insert(2, 'is_attack', out['p_attack'] >= threshold)
    # if it's not flagged as an attack, call it benign (matters only when threshold > 0.5)
    out.loc[~out['is_attack'], 'predicted'] = 'benign'
    return out


def demo(model):
    # 1) one hand-written flow: a single rejected TCP packet to port 80
    flow = {'proto': 'tcp', 'service': '-', 'conn_state': 'REJ', 'history': 'Sr', 'dst_port': 80,
            'duration': 7e-05, 'src_bytes': 0, 'dst_bytes': 0, 'missed_bytes': 0,
            'src_pkts': 1, 'src_ip_bytes': 40, 'dst_pkts': 1, 'dst_ip_bytes': 40, 'ip_proto': 6,
            'http_trans_depth': 0, 'files_total_bytes': 0, 'is_GET_mthd': 0,
            'http_status_error': 0, 'is_file_transfered': 0}
    print('Single flow:')
    print(classify(model, flow).round(3).to_string(), '\n')

    # 2) two random flows of each class from the dataset, next to their true labels
    #    (these may include training flows, so this is a demo, not an evaluation)
    data = pd.read_csv('ids/Network_Dataset.csv', low_memory=False)
    flows = data.groupby('attack_category').sample(2, random_state=0)
    res = classify(model, flows)
    res.insert(0, 'true_label', flows['attack_category'].values)
    print('Two random flows per class from the dataset:')
    print(res[['true_label', 'predicted', 'p_attack', 'is_attack']].round(3).to_string())


if __name__ == '__main__':
    model = load_model()
    if len(sys.argv) < 2:
        demo(model)
    else:
        flows = pd.read_csv(sys.argv[1], low_memory=False)
        res = classify(model, flows)
        res.to_csv('infer_predictions.csv', index=False)
        print(res['predicted'].value_counts().to_string())
        print(f"{res['is_attack'].sum():,} of {len(res):,} flows flagged as attacks -> infer_predictions.csv")
