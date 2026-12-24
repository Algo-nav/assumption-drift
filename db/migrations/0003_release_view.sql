-- 0003: release_rows, the view the web app reads the record from, and two columns on company_requests.
--
-- Only the statements db/schema.sql gained in this change. Every one is idempotent, so running it twice changes
-- nothing. It creates objects in the current schema: run it where the other tables are (public, unless STORE_SCHEMA
-- says otherwise). It needs 0002 applied first, and Postgres 15 or later (security_invoker).

-- What the web app reads: one row per statement it shows, with the fields of a release row (research_record/schema.py's
-- ResearchRecord, as scripts/export_release.py writes them), plus review_tier. assumption, outcome and
-- acknowledgement_evidence are json objects, nested as in the release. Every date is text, YYYY-MM-DD, and every
-- fetched_at is text, YYYY-MM-DDTHH:MM:SSZ in UTC: the strings the release carries, whatever the session's settings.
--
-- Two kinds of row are in it:
--   * a row the export writes: approved by a person (y or v), in the queue of a company marked publish, and a valid
--     record (published_status is NULL on an approved row that is not one, and the export leaves that row out);
--   * a machine-tier row (the worker sets the tier once a build has succeeded) that no person has decided. Its status is
--     the rubric's proposed one, as in the "it is live" email. A rejected row is never here, whatever its tier.
--
-- security_invoker: the view reads statements as the role that queries it, so row level security still applies and the
-- view does not open the table to a role that cannot read it.
CREATE OR REPLACE VIEW release_rows WITH (security_invoker = true) AS
SELECT
    s.record_id,
    s.company,
    s.ticker,
    s.cik,
    s.claim,
    json_build_object(
        'text', s.assumption_text,
        'metric', s.metric,
        'target_low', s.target_low::double precision,
        'target_high', s.target_high::double precision,
        'unit', s.unit,
        'target_period', s.target_period,
        'stated_at', to_char(s.stated_at, 'YYYY-MM-DD'),
        'evidence', json_build_object(
            'source_url', s.assumption_source_url,
            'accession_number', s.assumption_accession,
            'filing_type', s.assumption_filing_type,
            'filed_at', to_char(s.assumption_filed_at, 'YYYY-MM-DD'),
            'fetched_at', to_char(s.assumption_fetched_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
            'content_sha256', s.assumption_content_sha256,
            'excerpt', s.assumption_excerpt
        )
    ) AS assumption,
    CASE WHEN s.outcome_reported_at IS NOT NULL THEN json_build_object(
        'reported_value', s.outcome_reported_value::double precision,
        'reported_at', to_char(s.outcome_reported_at, 'YYYY-MM-DD'),
        'evidence', json_build_object(
            'source_url', s.outcome_source_url,
            'accession_number', s.outcome_accession,
            'filing_type', s.outcome_filing_type,
            'filed_at', to_char(s.outcome_filed_at, 'YYYY-MM-DD'),
            'fetched_at', to_char(s.outcome_fetched_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
            'content_sha256', s.outcome_content_sha256,
            'excerpt', s.outcome_excerpt
        )
    ) END AS outcome,
    s.invalidation_condition,
    COALESCE(s.published_status, s.aid_proposed_status) AS status,
    to_char(s.acknowledged_at, 'YYYY-MM-DD') AS acknowledged_at,
    CASE WHEN s.acknowledged_at IS NOT NULL THEN json_build_object(
        'source_url', s.ack_source_url,
        'accession_number', s.ack_accession,
        'filing_type', s.ack_filing_type,
        'filed_at', to_char(s.ack_filed_at, 'YYYY-MM-DD'),
        'fetched_at', to_char(s.ack_fetched_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
        'content_sha256', s.ack_content_sha256,
        'excerpt', s.ack_excerpt
    ) END AS acknowledgement_evidence,
    s.days_to_falsifiable,
    s.days_to_acknowledged,
    to_char(s.last_reviewed_at, 'YYYY-MM-DD') AS last_reviewed_at,
    s.reviewer,
    s.review_tier
FROM statements s
JOIN companies c ON c.cik = s.cik
WHERE s.queue_seq IS NOT NULL
  AND NOT COALESCE(s.empty_block, false)
  AND ((s.review_decision IN ('y', 'v') AND s.published_status IS NOT NULL AND c.publish)
       OR (s.review_tier = 'machine' AND s.review_decision IS NULL));

-- token: the public handle of a request, for its status page, so the page's address does not count requests.
-- ip_hash: a salted hash the web app writes. The worker never reads it.
ALTER TABLE company_requests ADD COLUMN IF NOT EXISTS token uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE;
ALTER TABLE company_requests ADD COLUMN IF NOT EXISTS ip_hash text;
