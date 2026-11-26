"""Olist ETL: extract, transform, validate, load staging, rebuild the warehouse.

Flow:
    extract -> transform -> data_quality -> load_staging -> build_warehouse -> summarize

Behaviour:
  * Retries: every task retries twice with exponential backoff, except
    data_quality, which never retries because rule violations are deterministic.
  * A data quality ERROR stops the run before anything is loaded.
  * load_staging is incremental by default; full_refresh forces a full load.
  * Every load is recorded in etl.run_log in the warehouse database.
"""

import logging
from datetime import datetime, timedelta

from airflow.sdk import DAG, Param, get_current_context, task

log = logging.getLogger(__name__)


def log_failure(context):
    """Failure callback: write one clear line to the task log."""
    ti = context.get("task_instance")
    log.error("ETL task failed: dag=%s task=%s error=%s",
              getattr(ti, "dag_id", "?"), getattr(ti, "task_id", "?"),
              context.get("exception"))


default_args = {
    "owner": "data-engineering",
    "retries": 2,
    "retry_delay": timedelta(minutes=1),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=10),
    "execution_timeout": timedelta(minutes=30),
    "on_failure_callback": log_failure,
}

with DAG(
    dag_id="olist_etl",
    description="Olist e-commerce ETL into the PostgreSQL star schema.",
    doc_md=__doc__,
    start_date=datetime(2026, 1, 1),
    schedule="0 2 * * *",
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(hours=1),
    default_args=default_args,
    params={
        "full_refresh": Param(
            False, type="boolean",
            description="Reload every row instead of only recent orders."),
        "lookback_days": Param(
            30, type="integer", minimum=0,
            description="Incremental mode: reprocess orders this many days "
                        "before the latest one already loaded."),
    },
    tags=["olist", "etl"],
):

    @task
    def extract() -> dict:
        from etl_tasks import run_extract
        return run_extract()

    @task
    def transform() -> dict:
        from etl_tasks import run_transform
        return run_transform()

    @task(retries=0)
    def data_quality() -> dict:
        from etl_tasks import run_quality
        return run_quality()

    @task
    def load_staging() -> dict:
        from etl_tasks import run_load
        params = get_current_context().get("params", {})
        return run_load(full=bool(params.get("full_refresh", False)),
                        lookback_days=int(params.get("lookback_days", 30)))

    @task
    def build_warehouse() -> None:
        from etl_tasks import run_build_warehouse
        run_build_warehouse()

    @task
    def summarize() -> dict:
        from etl_tasks import run_summary
        return run_summary()

    (extract() >> transform() >> data_quality()
     >> load_staging() >> build_warehouse() >> summarize())