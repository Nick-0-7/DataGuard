-- =====================================================================
-- DataGuard: Intelligent Enterprise Data Trust & Autonomous Operations
-- Normalized MySQL 8.0 Database Schema
-- Competition: WCE Hackathon 2027 | Problem Statement: PS2
-- =====================================================================

CREATE DATABASE IF NOT EXISTS dataguard_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE dataguard_db;

-- 1. Users (RBAC: admin, analyst)
CREATE TABLE IF NOT EXISTS users (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    username        VARCHAR(64) NOT NULL UNIQUE,
    email           VARCHAR(120) NOT NULL UNIQUE,
    full_name       VARCHAR(120) NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    role            ENUM('admin', 'analyst') NOT NULL DEFAULT 'analyst',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_users_role (role)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Data Assets (Enterprise Catalog)
CREATE TABLE IF NOT EXISTS data_assets (
    id                       INT AUTO_INCREMENT PRIMARY KEY,
    asset_code               VARCHAR(32) NOT NULL UNIQUE,
    name                     VARCHAR(120) NOT NULL UNIQUE,
    display_name             VARCHAR(160) NOT NULL,
    description              TEXT,
    business_domain          VARCHAR(80) NOT NULL,
    owner_name               VARCHAR(120) NOT NULL,
    owner_email              VARCHAR(120) NOT NULL,
    source_type              VARCHAR(64) NOT NULL,
    storage_location         VARCHAR(255) NOT NULL,
    file_path                VARCHAR(255),
    expected_freshness_hours INT NOT NULL DEFAULT 24,
    baseline_record_count    INT NOT NULL DEFAULT 0,
    current_record_count     INT NOT NULL DEFAULT 0,
    baseline_null_rate       FLOAT NOT NULL DEFAULT 0.0,
    expected_schema_json     TEXT,
    is_report                BOOLEAN NOT NULL DEFAULT FALSE,
    purpose_criticality      VARCHAR(48) NOT NULL DEFAULT 'operational_etl',
    health_status            ENUM('healthy', 'warning', 'critical') NOT NULL DEFAULT 'healthy',
    quality_score            FLOAT NOT NULL DEFAULT 100.0,
    trust_score              FLOAT NOT NULL DEFAULT 100.0,
    last_updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at               DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at               DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_assets_domain (business_domain),
    INDEX idx_assets_health (health_status),
    INDEX idx_assets_report (is_report)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Asset Columns (Profiling & Schema Metadata)
CREATE TABLE IF NOT EXISTS asset_columns (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    asset_id           INT NOT NULL,
    column_name        VARCHAR(120) NOT NULL,
    data_type          VARCHAR(64) NOT NULL,
    is_nullable        BOOLEAN NOT NULL DEFAULT TRUE,
    null_count         INT NOT NULL DEFAULT 0,
    null_percentage    FLOAT NOT NULL DEFAULT 0.0,
    distinct_count     INT NOT NULL DEFAULT 0,
    sample_values_json TEXT,
    is_expected        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_asset_col (asset_id, column_name),
    INDEX idx_cols_asset (asset_id),
    CONSTRAINT fk_cols_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Lineage Relationships (Directed Graph Edges)
CREATE TABLE IF NOT EXISTS lineage_relationships (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    upstream_asset_id    INT NOT NULL,
    downstream_asset_id  INT NOT NULL,
    relationship_type    VARCHAR(48) NOT NULL DEFAULT 'etl_transform',
    transformation_notes TEXT,
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_lineage_edge (upstream_asset_id, downstream_asset_id),
    INDEX idx_lineage_up (upstream_asset_id),
    INDEX idx_lineage_down (downstream_asset_id),
    CONSTRAINT fk_lineage_up FOREIGN KEY (upstream_asset_id) REFERENCES data_assets(id) ON DELETE CASCADE,
    CONSTRAINT fk_lineage_down FOREIGN KEY (downstream_asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Pipeline Runs (Operational Events for RCA)
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    run_code           VARCHAR(48) NOT NULL UNIQUE,
    asset_id           INT NOT NULL,
    pipeline_name      VARCHAR(120) NOT NULL,
    source_system      VARCHAR(80) NOT NULL,
    status             ENUM('success', 'warning', 'partial', 'failed') NOT NULL DEFAULT 'success',
    records_expected   INT NOT NULL DEFAULT 0,
    records_processed  INT NOT NULL DEFAULT 0,
    duration_seconds   FLOAT NOT NULL DEFAULT 0.0,
    error_message      TEXT,
    started_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at        DATETIME,
    created_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_pipeline_asset (asset_id),
    INDEX idx_pipeline_status (status),
    INDEX idx_pipeline_started (started_at),
    CONSTRAINT fk_pipeline_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. Quality Checks (Rule Definitions)
CREATE TABLE IF NOT EXISTS quality_checks (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    asset_id           INT NOT NULL,
    check_type         ENUM('freshness', 'volume', 'schema', 'missing_values') NOT NULL,
    check_name         VARCHAR(140) NOT NULL,
    description        TEXT,
    threshold_warning  FLOAT NOT NULL DEFAULT 0.0,
    threshold_critical FLOAT NOT NULL DEFAULT 0.0,
    expected_value     VARCHAR(160),
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_qchecks_asset (asset_id),
    INDEX idx_qchecks_type (check_type),
    CONSTRAINT fk_qchecks_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. Quality Results (Historical Check Executions)
CREATE TABLE IF NOT EXISTS quality_results (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    check_id       INT NOT NULL,
    asset_id       INT NOT NULL,
    check_type     ENUM('freshness', 'volume', 'schema', 'missing_values') NOT NULL,
    status         ENUM('pass', 'warning', 'fail') NOT NULL DEFAULT 'pass',
    score          FLOAT NOT NULL DEFAULT 100.0,
    expected_value VARCHAR(255),
    observed_value VARCHAR(255),
    deviation_pct  FLOAT NOT NULL DEFAULT 0.0,
    details_json   TEXT,
    executed_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_qresults_check (check_id),
    INDEX idx_qresults_asset (asset_id),
    INDEX idx_qresults_time (executed_at),
    CONSTRAINT fk_qresults_check FOREIGN KEY (check_id) REFERENCES quality_checks(id) ON DELETE CASCADE,
    CONSTRAINT fk_qresults_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. Incidents (Anomaly & Failure Records)
CREATE TABLE IF NOT EXISTS incidents (
    id                     INT AUTO_INCREMENT PRIMARY KEY,
    incident_code          VARCHAR(48) NOT NULL UNIQUE,
    asset_id               INT NOT NULL,
    title                  VARCHAR(200) NOT NULL,
    issue_type             VARCHAR(64) NOT NULL,
    severity               ENUM('low', 'medium', 'high', 'critical') NOT NULL DEFAULT 'medium',
    status                 ENUM('open', 'investigating', 'resolved', 'dismissed') NOT NULL DEFAULT 'open',
    description            TEXT NOT NULL,
    probable_root_cause    TEXT,
    root_cause_asset_id    INT NULL,
    confidence_level       ENUM('low', 'medium', 'high') NOT NULL DEFAULT 'medium',
    confidence_score       FLOAT NOT NULL DEFAULT 50.0,
    recommended_steps_json TEXT,
    detected_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at            DATETIME NULL,
    updated_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_incidents_asset (asset_id),
    INDEX idx_incidents_severity (severity),
    INDEX idx_incidents_status (status),
    INDEX idx_incidents_detected (detected_at),
    CONSTRAINT fk_incidents_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE,
    CONSTRAINT fk_incidents_rca_asset FOREIGN KEY (root_cause_asset_id) REFERENCES data_assets(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. Incident Evidence (Ranked Evidence for Explainable RCA)
CREATE TABLE IF NOT EXISTS incident_evidence (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    incident_id     INT NOT NULL,
    source_asset_id INT NULL,
    evidence_type   VARCHAR(48) NOT NULL,
    title           VARCHAR(160) NOT NULL,
    summary         TEXT NOT NULL,
    weight_score    FLOAT NOT NULL DEFAULT 0.0,
    details_json    TEXT,
    rank_order      INT NOT NULL DEFAULT 1,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_evidence_incident (incident_id),
    CONSTRAINT fk_evidence_incident FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    CONSTRAINT fk_evidence_asset FOREIGN KEY (source_asset_id) REFERENCES data_assets(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 10. Trust Scores (Explainable 4-Dimension History)
CREATE TABLE IF NOT EXISTS trust_scores (
    id                       INT AUTO_INCREMENT PRIMARY KEY,
    asset_id                 INT NOT NULL,
    overall_score            FLOAT NOT NULL,
    freshness_score          FLOAT NOT NULL,
    quality_score            FLOAT NOT NULL,
    lineage_score            FLOAT NOT NULL,
    governance_score         FLOAT NOT NULL,
    trust_tier               ENUM('high', 'moderate', 'low') NOT NULL,
    purpose_assessments_json TEXT,
    deductions_json          TEXT,
    calculated_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_trust_asset (asset_id),
    INDEX idx_trust_time (calculated_at),
    CONSTRAINT fk_trust_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 11. Governance Reviews (Human-in-the-Loop Decisions)
CREATE TABLE IF NOT EXISTS governance_reviews (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    finding_code     VARCHAR(48) NOT NULL UNIQUE,
    incident_id      INT NOT NULL,
    asset_id         INT NOT NULL,
    reviewer_id      INT NULL,
    issue_summary    VARCHAR(255) NOT NULL,
    evidence_summary TEXT,
    probable_cause   TEXT,
    confidence_level ENUM('low', 'medium', 'high') NOT NULL DEFAULT 'medium',
    suggested_action TEXT NOT NULL,
    decision         ENUM('pending', 'approved', 'rejected', 'investigation_requested') NOT NULL DEFAULT 'pending',
    notes            TEXT,
    reviewed_at      DATETIME NULL,
    created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_gov_incident (incident_id),
    INDEX idx_gov_decision (decision),
    CONSTRAINT fk_gov_incident FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    CONSTRAINT fk_gov_asset FOREIGN KEY (asset_id) REFERENCES data_assets(id) ON DELETE CASCADE,
    CONSTRAINT fk_gov_reviewer FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 12. Activity Logs (System & Governance Audit Trail)
CREATE TABLE IF NOT EXISTS activity_logs (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    user_id       INT NULL,
    actor_name    VARCHAR(120) NOT NULL,
    action_type   VARCHAR(64) NOT NULL,
    entity_type   VARCHAR(64) NOT NULL,
    entity_id     VARCHAR(64),
    description   TEXT NOT NULL,
    metadata_json TEXT,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_activity_type (action_type),
    INDEX idx_activity_time (created_at),
    CONSTRAINT fk_activity_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 13. Incident AI Summaries (Guardrailed LLM / Deterministic Fallback Narratives)
CREATE TABLE IF NOT EXISTS incident_ai_summaries (
    id                         INT AUTO_INCREMENT PRIMARY KEY,
    incident_id                INT NOT NULL,
    generation_mode            VARCHAR(32) NOT NULL DEFAULT 'deterministic_fallback',
    provider                   VARCHAR(32) NOT NULL DEFAULT 'rule_engine',
    model_name                 VARCHAR(80),
    summary_text               TEXT NOT NULL,
    key_findings_json          TEXT,
    recommended_checks_json    TEXT,
    cited_evidence_ids_json    TEXT,
    invalid_citations_stripped INT NOT NULL DEFAULT 0,
    uncertainty_note           TEXT NOT NULL,
    disclaimer                 TEXT NOT NULL,
    fallback_reason            TEXT,
    generated_by_id            INT NULL,
    generated_by_name          VARCHAR(120) NOT NULL DEFAULT 'DataGuard System',
    created_at                 DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_ai_sum_incident (incident_id),
    INDEX idx_ai_sum_created (created_at),
    CONSTRAINT fk_ai_sum_incident FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    CONSTRAINT fk_ai_sum_user FOREIGN KEY (generated_by_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 14. Monitoring Schedules (Automated Quality Scan Configuration & Lease Lock)
CREATE TABLE IF NOT EXISTS monitoring_schedules (
    id                    INT AUTO_INCREMENT PRIMARY KEY,
    schedule_key          VARCHAR(48) NOT NULL UNIQUE,
    is_enabled            BOOLEAN NOT NULL DEFAULT FALSE,
    interval_minutes      INT NOT NULL DEFAULT 60,
    create_incidents      BOOLEAN NOT NULL DEFAULT TRUE,
    running_since         DATETIME NULL,
    last_run_at           DATETIME NULL,
    next_run_at           DATETIME NULL,
    last_run_status       VARCHAR(24),
    last_run_trigger      VARCHAR(24),
    last_run_summary      TEXT,
    last_duration_seconds FLOAT,
    total_runs            INT NOT NULL DEFAULT 0,
    updated_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 15. Monitoring Runs (Execution History for Scheduled & Cron Quality Scans)
CREATE TABLE IF NOT EXISTS monitoring_runs (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    run_code          VARCHAR(48) NOT NULL UNIQUE,
    trigger_type      VARCHAR(24) NOT NULL DEFAULT 'manual',
    actor_name        VARCHAR(120) NOT NULL DEFAULT 'Scheduler',
    status            VARCHAR(24) NOT NULL DEFAULT 'success',
    assets_checked    INT NOT NULL DEFAULT 0,
    checks_failed     INT NOT NULL DEFAULT 0,
    checks_warning    INT NOT NULL DEFAULT 0,
    incidents_created INT NOT NULL DEFAULT 0,
    duration_seconds  FLOAT NOT NULL DEFAULT 0.0,
    summary           TEXT,
    error_message     TEXT,
    started_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at       DATETIME NULL,
    INDEX idx_mon_runs_started (started_at),
    INDEX idx_mon_runs_trigger (trigger_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 16. Chat Messages (Per-User Grounded AI Copilot Conversation History)
CREATE TABLE IF NOT EXISTS chat_messages (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    user_id         INT NOT NULL,
    role            ENUM('user', 'assistant') NOT NULL,
    content         TEXT NOT NULL,
    generation_mode VARCHAR(32),
    provider        VARCHAR(32),
    model_name      VARCHAR(80),
    citations_json  TEXT,
    follow_ups_json TEXT,
    page_context    VARCHAR(160),
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_chat_user_time (user_id, created_at),
    CONSTRAINT fk_chat_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
