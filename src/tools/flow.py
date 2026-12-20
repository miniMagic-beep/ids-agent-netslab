"""One network flow (a Zeek conn record), as the agent harness hands it to the tools.

Two kinds of fields:
  identity  who talked to whom (uid, IPs, source port). Kept for the trace, the report and
            later per-host analysis. Never a model feature; tools don't show it to the LLM.
  features  the 19 Zeek fields the detector was trained on (ids_pipeline CAT_COLS + RAW_NUM_COLS).

Label columns (attack_category, attack_type, traffic_type) are not fields at all, and
extra='forbid' rejects them, so a label can't leak in through the input.
"""
from typing import Annotated

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress

import ids_pipeline as P

IDENTITY_FIELDS = ['uid', 'src_ip', 'src_port', 'dst_ip']
FEATURE_FIELDS = P.CAT_COLS + P.RAW_NUM_COLS      # same order the detector was trained with
# The fields the LLM sees at the start of every investigation, so it does not guess them.
SUMMARY_FIELDS = ['proto', 'service', 'dst_port', 'duration', 'conn_state', 'history',
                  'src_pkts', 'dst_pkts', 'src_bytes', 'dst_bytes', 'src_ip_bytes', 'dst_ip_bytes']

# Value limits live in the TYPE (Annotated); whether a field is required is decided by
# giving it a default or not. (Writing `x: int = Field(ge=0)` would make x required.)
Port = Annotated[int, Field(ge=0, le=65535)]
Count = Annotated[int, Field(ge=0)]
Amount = Annotated[float, Field(ge=0)]           # byte counts / seconds stored as floats
Flag = Annotated[int, Field(ge=0, le=1)]


class Flow(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    # --- identity: optional (default None), a record may arrive without them ---
    uid: str | None = None
    src_ip: IPvAnyAddress | None = None          # accepts IPv4 and IPv6
    src_port: Port | None = None
    dst_ip: IPvAnyAddress | None = None

    # --- features: categorical (required: no default) ---
    proto: str
    service: str                                 # '-' = no application protocol recognised
    conn_state: str
    history: str

    # --- features: numeric (required: no default) ---
    dst_port: Port
    duration: Amount
    src_bytes: Amount                            # float in the data, keep it float
    dst_bytes: Amount
    missed_bytes: Count
    src_pkts: Count
    src_ip_bytes: Count
    dst_pkts: Count
    dst_ip_bytes: Count
    ip_proto: Count
    http_trans_depth: Count
    files_total_bytes: Amount
    is_GET_mthd: Flag
    http_status_error: Flag
    is_file_transfered: Flag                     # dataset's spelling

    def features(self) -> dict:
        """The 19 detector fields only: identity dropped."""
        return self.model_dump(include=set(FEATURE_FIELDS))

    def summary(self) -> dict:
        """The main raw fields (SUMMARY_FIELDS), exactly as recorded: shown to the LLM at the start."""
        return {field: getattr(self, field) for field in SUMMARY_FIELDS}   # in SUMMARY_FIELDS order

    def to_frame(self) -> pd.DataFrame:
        """One-row DataFrame in training column order, for P.predict / the preprocessor."""
        return pd.DataFrame([self.features()], columns=FEATURE_FIELDS)

    def identity(self) -> dict:
        """uid/IPs/port as plain JSON (IPs become strings), for the trace and report."""
        return self.model_dump(include=set(IDENTITY_FIELDS), mode='json')


# Fail at import time if this class and the detector's column lists ever drift apart.
assert set(Flow.model_fields) == set(IDENTITY_FIELDS + FEATURE_FIELDS), 'Flow fields != pipeline columns'