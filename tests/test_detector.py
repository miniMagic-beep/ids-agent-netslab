"""Fetch one flow from the dataset, run the detector on it, and compare with the true label.

Run:  python -m tests.test_detector
"""
import sqlite3
from contextlib import closing

from src.agent.flow_source import DATASET_DB, flow_from_dataset
from src.tools.detect import run_detector

ROW_ID = 34671


def true_label(row_id):
    """The original label, read here in the test only: the agent's flow_source never reads labels."""
    with closing(sqlite3.connect(f'file:{DATASET_DB}?mode=ro', uri=True)) as con:
        return con.execute('SELECT attack_category FROM network_data WHERE rowid = ?', (row_id,)).fetchone()[0]


flow = flow_from_dataset(ROW_ID)
result = run_detector(flow)
label = true_label(ROW_ID)

print('flow    :', flow.identity())
print('detector:', result)
print('label   :', label)
assert result['predicted_class'] == label, f'predicted {result["predicted_class"]}, true label {label}'
print('passed')
