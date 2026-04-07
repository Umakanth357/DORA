-- =============================================================
-- DORA METRICS PLATFORM — Database Schema
-- This is the normalized schema that ALL connectors write to.
-- GitHub writes here. GitLab will write here. ServiceNow will write here.
-- The schema never changes when you swap tools.
-- =============================================================

-- ---------------------------------------------------------
-- SCM: Commits
-- Source: GitHub (V1), GitLab/Bitbucket (V2)
-- DevLake connector populates this.
-- Dummy seeder populates this in V1.
-- ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS scm_commits (
    id                  SERIAL PRIMARY KEY,
    commit_sha          VARCHAR(64)  NOT NULL UNIQUE,
    repo_id             VARCHAR(128) NOT NULL,
    repo_name           VARCHAR(256),
    author_name         VARCHAR(128),
    author_email        VARCHAR(256),
    commit_message      TEXT,
    committed_at        TIMESTAMPTZ  NOT NULL,
    source_tool         VARCHAR(64)  DEFAULT 'github',  -- 'github','gitlab','bitbucket'
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

-- ---------------------------------------------------------
-- SCM: Pull Requests
-- Source: GitHub PRs, GitLab MRs, Bitbucket PRs
-- ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS scm_pull_requests (
    id                  SERIAL PRIMARY KEY,
    pr_id               VARCHAR(128) NOT NULL,
    repo_id             VARCHAR(128) NOT NULL,
    repo_name           VARCHAR(256),
    title               VARCHAR(512),
    author_name         VARCHAR(128),
    base_branch         VARCHAR(256),
    head_branch         VARCHAR(256),
    pr_created_at       TIMESTAMPTZ  NOT NULL,
    pr_merged_at        TIMESTAMPTZ,
    pr_closed_at        TIMESTAMPTZ,
    status              VARCHAR(32)  DEFAULT 'open',    -- 'open','merged','closed'
    source_tool         VARCHAR(64)  DEFAULT 'github',
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

-- ---------------------------------------------------------
-- CI/CD: Pipeline Runs
-- Source: GitHub Actions (V1), Jenkins/GitLab CI (V2)
-- ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS cicd_pipeline_runs (
    id                  SERIAL PRIMARY KEY,
    pipeline_run_id     VARCHAR(128) NOT NULL UNIQUE,
    repo_id             VARCHAR(128) NOT NULL,
    repo_name           VARCHAR(256),
    branch              VARCHAR(256),
    commit_sha          VARCHAR(64),
    pipeline_name       VARCHAR(256),
    environment         VARCHAR(64)  DEFAULT 'production',  -- 'production','staging','dev'
    status              VARCHAR(32)  NOT NULL,              -- 'success','failure','cancelled'
    triggered_at        TIMESTAMPTZ  NOT NULL,
    finished_at         TIMESTAMPTZ,
    duration_seconds    INTEGER,
    is_deploy           BOOLEAN      DEFAULT FALSE,         -- Was this a deployment pipeline?
    source_tool         VARCHAR(64)  DEFAULT 'github_actions',
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

-- ---------------------------------------------------------
-- APM: Incidents
-- Source: Postgres table (V1), ServiceNow/PagerDuty (V2)
-- This is the ITSM layer. Schema stays same when you plug in ServiceNow.
-- ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS itsm_incidents (
    id                  SERIAL PRIMARY KEY,
    incident_id         VARCHAR(128) NOT NULL UNIQUE,
    title               VARCHAR(512),
    severity            VARCHAR(32)  DEFAULT 'P2',    -- 'P1','P2','P3','P4'
    service_name        VARCHAR(256),
    app_id              VARCHAR(128),
    linked_pipeline_run VARCHAR(128),                 -- FK to cicd_pipeline_runs.pipeline_run_id
    linked_commit_sha   VARCHAR(64),                  -- FK to scm_commits.commit_sha
    is_deploy_caused    BOOLEAN      DEFAULT FALSE,   -- Did a deployment cause this? → CFR input
    opened_at           TIMESTAMPTZ  NOT NULL,
    resolved_at         TIMESTAMPTZ,
    mttr_minutes        INTEGER,                      -- Calculated on insert/update
    source_tool         VARCHAR(64)  DEFAULT 'simulated',  -- 'simulated','servicenow','pagerduty'
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

-- ---------------------------------------------------------
-- DORA: Final Metrics Table
-- This is what Grafana reads. Populated by the calculation job.
-- One row per deployment event.
-- ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS dora_metrics (
    id                      SERIAL PRIMARY KEY,
    deployment_id           VARCHAR(128) NOT NULL UNIQUE,
    repo_id                 VARCHAR(128),
    repo_name               VARCHAR(256),
    environment             VARCHAR(64),
    -- Lead Time
    first_commit_at         TIMESTAMPTZ,
    deployed_at             TIMESTAMPTZ  NOT NULL,
    lead_time_hours         NUMERIC(10,2),             -- deployed_at - first_commit_at
    -- Deploy Frequency (just need deployed_at for counting)
    deploy_success          BOOLEAN      DEFAULT TRUE,
    -- MTTR
    incident_id             VARCHAR(128),
    incident_opened_at      TIMESTAMPTZ,
    incident_resolved_at    TIMESTAMPTZ,
    mttr_minutes            INTEGER,
    -- CFR
    caused_incident         BOOLEAN      DEFAULT FALSE, -- TRUE = counts toward CFR
    -- Meta
    source_scm              VARCHAR(64),
    source_cicd             VARCHAR(64),
    source_itsm             VARCHAR(64),
    calculated_at           TIMESTAMPTZ  DEFAULT NOW()
);

-- ---------------------------------------------------------
-- VIEWS — Pre-built queries for Grafana panels
-- Grafana just selects from these views. No raw SQL in dashboards.
-- ---------------------------------------------------------

-- Deploy Frequency: daily deploy count
CREATE OR REPLACE VIEW v_deploy_frequency AS
SELECT
    DATE_TRUNC('day', deployed_at)  AS deploy_date,
    COUNT(*)                        AS deploy_count,
    SUM(CASE WHEN deploy_success THEN 1 ELSE 0 END) AS successful_deploys,
    SUM(CASE WHEN NOT deploy_success THEN 1 ELSE 0 END) AS failed_deploys
FROM dora_metrics
GROUP BY DATE_TRUNC('day', deployed_at)
ORDER BY deploy_date;

-- Lead Time: rolling average
CREATE OR REPLACE VIEW v_lead_time AS
SELECT
    DATE_TRUNC('week', deployed_at) AS week,
    ROUND(AVG(lead_time_hours), 2)  AS avg_lead_time_hours,
    ROUND(MIN(lead_time_hours), 2)  AS min_lead_time_hours,
    ROUND(MAX(lead_time_hours), 2)  AS max_lead_time_hours,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY lead_time_hours) AS p75_lead_time_hours
FROM dora_metrics
WHERE lead_time_hours IS NOT NULL
GROUP BY DATE_TRUNC('week', deployed_at)
ORDER BY week;

-- MTTR: per incident
CREATE OR REPLACE VIEW v_mttr AS
SELECT
    DATE_TRUNC('week', incident_opened_at) AS week,
    ROUND(AVG(mttr_minutes), 2)            AS avg_mttr_minutes,
    ROUND(AVG(mttr_minutes) / 60.0, 2)    AS avg_mttr_hours,
    COUNT(*)                               AS incident_count
FROM dora_metrics
WHERE mttr_minutes IS NOT NULL
GROUP BY DATE_TRUNC('week', incident_opened_at)
ORDER BY week;

-- CFR: change failure rate %
CREATE OR REPLACE VIEW v_cfr AS
SELECT
    DATE_TRUNC('week', deployed_at)         AS week,
    COUNT(*)                                AS total_deployments,
    SUM(CASE WHEN caused_incident THEN 1 ELSE 0 END) AS failed_deployments,
    ROUND(
        100.0 * SUM(CASE WHEN caused_incident THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    )                                       AS cfr_percent
FROM dora_metrics
GROUP BY DATE_TRUNC('week', deployed_at)
ORDER BY week;

-- Overall DORA summary (for the 4-metric summary panel)
CREATE OR REPLACE VIEW v_dora_summary AS
SELECT
    ROUND(AVG(lead_time_hours), 2)               AS avg_lead_time_hours,
    COUNT(*) / NULLIF(
        EXTRACT(DAY FROM (MAX(deployed_at) - MIN(deployed_at))), 0
    )                                            AS avg_deploys_per_day,
    ROUND(AVG(mttr_minutes), 2)                  AS avg_mttr_minutes,
    ROUND(
        100.0 * SUM(CASE WHEN caused_incident THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    )                                            AS overall_cfr_percent
FROM dora_metrics;

-- ---------------------------------------------------------
-- INDEXES — For Grafana query performance
-- ---------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_dora_deployed_at    ON dora_metrics(deployed_at);
CREATE INDEX IF NOT EXISTS idx_dora_repo           ON dora_metrics(repo_id);
CREATE INDEX IF NOT EXISTS idx_cicd_triggered_at   ON cicd_pipeline_runs(triggered_at);
CREATE INDEX IF NOT EXISTS idx_cicd_repo           ON cicd_pipeline_runs(repo_id);
CREATE INDEX IF NOT EXISTS idx_commits_committed   ON scm_commits(committed_at);
CREATE INDEX IF NOT EXISTS idx_incidents_opened    ON itsm_incidents(opened_at);
