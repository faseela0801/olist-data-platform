-- Audit schema: one row per pipeline execution.
CREATE SCHEMA IF NOT EXISTS etl;

CREATE TABLE IF NOT EXISTS etl.run_log (
    run_id            BIGSERIAL PRIMARY KEY,
    started_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ,
    status            TEXT NOT NULL
                      CHECK (status IN ('running', 'success', 'failed')),
    load_mode         TEXT NOT NULL
                      CHECK (load_mode IN ('full', 'incremental')),
    watermark_before  TIMESTAMP,
    watermark_after   TIMESTAMP,
    rows_sent         JSONB,
    error_message     TEXT
);