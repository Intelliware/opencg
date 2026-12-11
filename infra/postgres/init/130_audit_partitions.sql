-- Weekly UTC partitions for opencg.audit_log (add-audit-partitions, design D1-D5).
--
-- Pre-creates one child partition per UTC week [Monday 00:00 UTC, next Monday
-- 00:00 UTC) named opencg.audit_log_pYYYYMMDD, and provides a read-only report
-- for operator-driven retention. Rows already in audit_log_default are never
-- moved or deleted: any week whose range already has rows in audit_log_default
-- is skipped and reported as `skipped_default_rows`.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=130_audit_partitions.sql

CREATE OR REPLACE FUNCTION opencg.ensure_audit_partitions(weeks_ahead int DEFAULT 4)
RETURNS TABLE (partition text, action text)
LANGUAGE plpgsql
AS $$
DECLARE
  clamped        int := GREATEST(0, LEAST(52, COALESCE(weeks_ahead, 0)));
  base_monday    timestamp := date_trunc('week', now() AT TIME ZONE 'UTC');
  i              int;
  week_start_utc timestamp;
  week_end_utc   timestamp;
  range_start    timestamptz;
  range_end      timestamptz;
  part_name      text;
BEGIN
  SET LOCAL lock_timeout = '5s';

  FOR i IN 0..clamped LOOP
    week_start_utc := base_monday + make_interval(days => i * 7);
    week_end_utc   := week_start_utc + interval '7 days';
    range_start    := week_start_utc AT TIME ZONE 'UTC';
    range_end      := week_end_utc AT TIME ZONE 'UTC';
    part_name      := 'audit_log_p' || to_char(week_start_utc, 'YYYYMMDD');

    IF to_regclass(format('opencg.%I', part_name)) IS NOT NULL THEN
      partition := part_name;
      action    := 'exists';
      RETURN NEXT;
      CONTINUE;
    END IF;

    IF EXISTS (
      SELECT 1
      FROM opencg.audit_log_default
      WHERE created_at >= range_start
        AND created_at < range_end
    ) THEN
      partition := part_name;
      action    := 'skipped_default_rows';
      RETURN NEXT;
      CONTINUE;
    END IF;

    BEGIN
      EXECUTE format(
        'CREATE TABLE opencg.%I PARTITION OF opencg.audit_log FOR VALUES FROM (%L) TO (%L)',
        part_name,
        to_char(week_start_utc, 'YYYY-MM-DD HH24:MI:SS"+00"'),
        to_char(week_end_utc, 'YYYY-MM-DD HH24:MI:SS"+00"')
      );
      partition := part_name;
      action    := 'created';
      RETURN NEXT;
    EXCEPTION
      WHEN duplicate_table THEN
        -- Another caller created the partition after the existence check.
        partition := part_name;
        action    := 'exists';
        RETURN NEXT;
      WHEN check_violation THEN
        -- A row landed in audit_log_default between the EXISTS check and DDL.
        partition := part_name;
        action    := 'skipped_default_rows';
        RETURN NEXT;
    END;
  END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION opencg.audit_partitions(retention_days int DEFAULT 90)
RETURNS TABLE (
  partition      text,
  range_from     timestamptz,
  range_to       timestamptz,
  has_legal_hold boolean,
  past_retention boolean
)
LANGUAGE sql
STABLE
AS $$
  SELECT
    c.relname::text AS partition,
    parsed.m[1]::timestamptz AS range_from,
    parsed.m[2]::timestamptz AS range_to,
    (held.tableoid IS NOT NULL) AS has_legal_hold,
    CASE
      WHEN bound.expr = 'DEFAULT' OR parsed.m[2] IS NULL THEN false
      WHEN retention_days IS NULL OR retention_days <= 0 THEN false
      ELSE parsed.m[2]::timestamptz <= now() - make_interval(days => retention_days)
    END AS past_retention
  FROM pg_inherits i
  JOIN pg_class c ON c.oid = i.inhrelid
  CROSS JOIN LATERAL (
    SELECT pg_get_expr(c.relpartbound, c.oid) AS expr
  ) bound
  CROSS JOIN LATERAL (
    SELECT regexp_match(
      bound.expr,
      '^FOR VALUES FROM \(''([^'']+)''(?:::[^)]+)?\) TO \(''([^'']+)''(?:::[^)]+)?\)$'
    ) AS m
  ) parsed
  LEFT JOIN (
    SELECT DISTINCT tableoid
    FROM opencg.audit_log
    WHERE legal_hold
  ) held ON held.tableoid = c.oid
  WHERE i.inhparent = 'opencg.audit_log'::regclass
  ORDER BY parsed.m[1]::timestamptz NULLS LAST, c.relname;
$$;

GRANT EXECUTE ON FUNCTION opencg.ensure_audit_partitions(int) TO CURRENT_USER;
GRANT EXECUTE ON FUNCTION opencg.audit_partitions(int) TO CURRENT_USER;

SELECT * FROM opencg.ensure_audit_partitions(4);
