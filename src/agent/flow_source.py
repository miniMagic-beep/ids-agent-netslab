"""Where the agent gets the flow it investigates (harness side: the tools never read data).

flow_from_case(case_id)    one held-out evaluation case (C001...) from cases.parquet
flow_from_dataset(row_id)  ONE row of the NetsLab dataset (SQLite copy)

Both return a validated Flow. Neither source hands over labels: cases.parquet has no label
column, and the SQL query selects only the Flow's own columns, so the label columns
(attack_category, attack_type, traffic_type) never leave the database.
"""
import sqlite3
from contextlib import closing

import pandas as pd

from src.tools.flow import FEATURE_FIELDS, IDENTITY_FIELDS, Flow

DATASET_DB = 'ids/Network_Dataset.db'      # table network_data, one row per Zeek flow
CASES_FILE = 'artifacts/cases.parquet'     # the held-out evaluation cases (no labels)


def flow_from_case(case_id: str, cases_path: str = CASES_FILE) -> Flow:
    """Load one evaluation case (e.g. "C002") from cases.parquet as a Flow."""
    cases = pd.read_parquet(cases_path).set_index('case_id')
    if case_id not in cases.index:
        raise ValueError(f'unknown case {case_id!r}; known: {", ".join(cases.index)}')
    return Flow(**cases.loc[case_id].to_dict())


def flow_from_dataset(row_id: int, db_path: str = DATASET_DB) -> Flow:
    """Load dataset row `row_id` (SQLite rowid, 1 = first data row of the CSV) as a Flow."""
    columns = IDENTITY_FIELDS + FEATURE_FIELDS                 # never SELECT *: that would include labels
    query = f'SELECT {", ".join(columns)} FROM network_data WHERE rowid = ?'
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as con:   # read-only, closed after
        row = con.execute(query, (row_id,)).fetchone()
    if row is None:
        raise ValueError(f'no flow with row_id {row_id} in {db_path}')
    return Flow(**dict(zip(columns, row)))                     # validates types and ranges

