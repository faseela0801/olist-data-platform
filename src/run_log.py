"""Write pipeline run records to etl.run_log.

Each call uses its own short transaction, so a 'failed' record survives even
when the main load transaction is rolled back.
"""

import json

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

MAX_ERROR_LENGTH = 2000


def _to_py(ts: pd.Timestamp | None):
    return None if ts is None else ts.to_pydatetime()


def start_run(engine: Engine, mode: str,
              watermark_before: pd.Timestamp | None) -> int:
    with engine.begin() as conn:
        return conn.execute(
            text("INSERT INTO etl.run_log (status, load_mode, watermark_before) "
                 "VALUES ('running', :mode, :wm) RETURNING run_id"),
            {"mode": mode, "wm": _to_py(watermark_before)},
        ).scalar_one()


def finish_run(engine: Engine, run_id: int, status: str,
               watermark_after: pd.Timestamp | None,
               rows_sent: dict[str, int] | None,
               error: str | None) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE etl.run_log SET finished_at = now(), status = :status, "
                 "watermark_after = :wm, rows_sent = CAST(:rows AS jsonb), "
                 "error_message = :err WHERE run_id = :run_id"),
            {
                "status": status,
                "wm": _to_py(watermark_after),
                "rows": None if rows_sent is None else json.dumps(rows_sent),
                "err": None if error is None else error[:MAX_ERROR_LENGTH],
                "run_id": run_id,
            },
        )