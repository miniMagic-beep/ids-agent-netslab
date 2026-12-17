"""Classify network flows with the trained IDS bundle.

Usage:
    python predict.py flows.csv [--out predictions.csv] [--model ids_lgbm_bundle.joblib]

flows.csv needs the same columns as ids/Network_Dataset.csv (label columns are optional).
"""
import argparse
import pandas as pd
import ids_pipeline as P

ap = argparse.ArgumentParser()
ap.add_argument('csv')
ap.add_argument('--model', default='ids_lgbm_bundle.joblib')
ap.add_argument('--out', default='predictions.csv')
args = ap.parse_args()

bundle = P.load_bundle(args.model)
flows = pd.read_csv(args.csv, low_memory=False)
pred = P.predict(bundle, flows)
pred['is_attack'] = pred['predicted'] != 'benign'
cols = [c for c in ['uid', 'src_ip', 'dst_ip', 'dst_port', 'proto', 'attack_category'] if c in flows]
result = pd.concat([flows[cols], pred], axis=1)
result.to_csv(args.out, index=False)

print(result['predicted'].value_counts().to_string())
if 'attack_category' in flows:
    print(f"accuracy vs labels in file: {(result['predicted'] == flows['attack_category']).mean():.4f}")
print(f'wrote {args.out}')
