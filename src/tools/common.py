"""Shared, lazily loaded artefacts for the tools. No agent/LangGraph code here."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

import ids_pipeline as P

ART = Path('artifacts')
BUNDLE = Path('ids_lgbm_bundle.joblib')


class ToolError(ValueError):
    """Bad input to a tool (unknown case, feature or class). The message is shown to the LLM."""


@lru_cache
def bundle():
    return P.load_bundle(BUNDLE)


@lru_cache
def model_id():
    digest = hashlib.sha256(BUNDLE.read_bytes()).hexdigest()[:12]
    return f'lightgbm-ids-{digest}'


@lru_cache
def cases():
    return pd.read_parquet(ART / 'cases.parquet').set_index('case_id')


@lru_cache
def benign_stats():
    return json.loads((ART / 'benign_stats.json').read_text())


def get_case(case_id):
    """One case as a 1-row DataFrame of raw dataset fields."""
    df = cases()
    if case_id not in df.index:
        raise ToolError(f'unknown case_id {case_id!r}; known: {", ".join(df.index[:20])}')
    return df.loc[[case_id]].reset_index(drop=True)


def r3(x):
    return round(float(x), 3)
