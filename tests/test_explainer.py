"""Run the SHAP explainer on one test case, print it, and check the numbers add up.

Run:  python -m tests.test_explainer
"""
from src.agent.flow_source import flow_from_case
from src.tools.common import bundle
from src.tools.detect import run_detector
from src.tools.explain import explain_prediction

CASE_ID = 'C001'

flow = flow_from_case(CASE_ID)
detector = run_detector(flow)
explanation = explain_prediction(flow)          # default: explain the class the detector predicted

print('detector :', detector['predicted_class'], 'score', detector['score'])
print('explained:', explanation['explained_class'], '| base', explanation['base_value'],
      '-> margin', explanation['margin'], f'({explanation["scale"]})')
for f in explanation['top_features']:
    print(f'   {f["feature"]:<20} value {str(f["value"]):<10} shap {f["shap"]:+.3f}  {f["direction"]}')

# 1. By default it explains the detector's own prediction.
assert explanation['explained_class'] == detector['predicted_class']

# 2. SHAP adds up: base value + all contributions = the model's raw score for that class.
b = bundle()
raw_scores = b['model'].predict(b['pre'].transform(flow.to_frame()), raw_score=True)[0]
raw = raw_scores[b['classes'].index(explanation['explained_class'])]
assert abs(explanation['margin'] - raw) < 0.01, f'margin {explanation["margin"]} != raw score {raw:.3f}'
print('passed')
