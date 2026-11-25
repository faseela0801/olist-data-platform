"""Pipeline entry point: extract -> transform -> load, with run logging.

Usage (from the project root):
    python src/pipeline.py                     # incremental (full if staging is empty)
    python src/pipeline.py --full              # force a full load
    python src/pipeline.py --lookback-days 14  # change the reprocessing window
    python src/pipeline.py --as-of 2017-12-31  # simulate the source on a past date

Exits with a non-zero status on failure, which orchestrators like Airflow use
to detect a failed run.
"""

import argparse

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from config import get_db_url, setup_logging
from extract import extract_all
from incremental import (DEFAULT_LOOKBACK_DAYS, apply_as_of, get_watermark,
                         select_incremental)
from load import load_all
from run_log import finish_run, start_run
from transform import transform_all

logger = setup_logging()


def run_pipeline(engine: Engine, full: bool = False,
                 lookback_days: int = DEFAULT_LOOKBACK_DAYS,
                 as_of: str | None = None) -> dict[str, int]:
    """Run the whole ETL once and record it in etl.run_log."""
    watermark_before = get_watermark(engine)
    mode = "full" if (full or watermark_before is None) else "incremental"

    run_id = start_run(engine, mode, watermark_before)
    logger.info("Run %d started | mode=%s | watermark_before=%s | as_of=%s",
                run_id, mode, watermark_before, as_of)

    try:
        tables = transform_all(extract_all())
        if as_of:
            tables = apply_as_of(tables, as_of)
        if mode == "incremental":
            tables = select_incremental(tables, watermark_before, lookback_days)
            logger.info("Incremental selection: %s orders to load",
                        f"{len(tables['orders']):,}")

        rows_sent = load_all(engine, tables, strict_counts=(mode == "full"))
        watermark_after = get_watermark(engine)
        finish_run(engine, run_id, "success", watermark_after, rows_sent, None)
        logger.info("Run %d succeeded | watermark_after=%s",
                    run_id, watermark_after)
        return rows_sent
    except Exception as exc:
        logger.exception("Run %d failed", run_id)
        finish_run(engine, run_id, "failed", watermark_before, None,
                   f"{type(exc).__name__}: {exc}")
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Olist ETL pipeline.")
    parser.add_argument("--full", action="store_true",
                        help="force a full load")
    parser.add_argument("--lookback-days", type=int,
                        default=DEFAULT_LOOKBACK_DAYS,
                        help="reprocess orders this many days before the watermark")
    parser.add_argument("--as-of", metavar="YYYY-MM-DD",
                        help="simulate the source as of this date (demo/testing)")
    args = parser.parse_args()

    engine = create_engine(get_db_url())
    run_pipeline(engine, full=args.full, lookback_days=args.lookback_days,
                 as_of=args.as_of)


if __name__ == "__main__":
    main()