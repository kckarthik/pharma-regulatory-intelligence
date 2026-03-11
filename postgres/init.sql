-- ============================================
-- Pharma Regulatory Intelligence - Database Init
-- ============================================

-- Schemas
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
CREATE SCHEMA IF NOT EXISTS config;

-- ============================================
-- CONFIG: Watchlist
-- ============================================
CREATE TABLE config.watchlist (
    id SERIAL PRIMARY KEY,
    query_type VARCHAR(50) NOT NULL,      -- condition, intervention, sponsor
    query_value VARCHAR(255) NOT NULL,
    priority VARCHAR(10) DEFAULT 'TIER2', -- TIER1, TIER2
    active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Seed watchlist for NASH therapeutic area
INSERT INTO config.watchlist (query_type, query_value, priority) VALUES
    ('condition', 'NASH', 'TIER1'),
    ('condition', 'nonalcoholic steatohepatitis', 'TIER1'),
    ('condition', 'metabolic dysfunction-associated steatohepatitis', 'TIER1'),
    ('intervention', 'semaglutide', 'TIER1'),
    ('intervention', 'tirzepatide', 'TIER1'),
    ('intervention', 'survodutide', 'TIER1'),
    ('intervention', 'resmetirom', 'TIER1'),
    ('sponsor', 'Novo Nordisk', 'TIER1'),
    ('sponsor', 'Eli Lilly', 'TIER1'),
    ('sponsor', 'Madrigal Pharmaceuticals', 'TIER1'),
    ('sponsor', 'Boehringer Ingelheim', 'TIER2');

-- ============================================
-- CONFIG: Entity dictionaries
-- ============================================
CREATE TABLE config.sponsor_dictionary (
    id SERIAL PRIMARY KEY,
    variant_name VARCHAR(255) NOT NULL,
    canonical_name VARCHAR(255) NOT NULL,
    canonical_id VARCHAR(50) NOT NULL
);

INSERT INTO config.sponsor_dictionary (variant_name, canonical_name, canonical_id) VALUES
    ('Novo Nordisk', 'Novo Nordisk', 'SPONSOR_001'),
    ('Novo Nordisk A/S', 'Novo Nordisk', 'SPONSOR_001'),
    ('Novo-Nordisk', 'Novo Nordisk', 'SPONSOR_001'),
    ('Eli Lilly', 'Eli Lilly', 'SPONSOR_002'),
    ('Eli Lilly and Company', 'Eli Lilly', 'SPONSOR_002'),
    ('Lilly', 'Eli Lilly', 'SPONSOR_002'),
    ('Madrigal Pharmaceuticals', 'Madrigal Pharmaceuticals', 'SPONSOR_003'),
    ('Madrigal Pharmaceuticals, Inc.', 'Madrigal Pharmaceuticals', 'SPONSOR_003'),
    ('Boehringer Ingelheim', 'Boehringer Ingelheim', 'SPONSOR_004'),
    ('Boehringer', 'Boehringer Ingelheim', 'SPONSOR_004');

CREATE TABLE config.drug_dictionary (
    id SERIAL PRIMARY KEY,
    variant_name VARCHAR(255) NOT NULL,
    canonical_name VARCHAR(255) NOT NULL,
    canonical_id VARCHAR(50) NOT NULL
);

INSERT INTO config.drug_dictionary (variant_name, canonical_name, canonical_id) VALUES
    ('semaglutide', 'Semaglutide', 'DRUG_001'),
    ('Ozempic', 'Semaglutide', 'DRUG_001'),
    ('Wegovy', 'Semaglutide', 'DRUG_001'),
    ('NNC0113-0217', 'Semaglutide', 'DRUG_001'),
    ('tirzepatide', 'Tirzepatide', 'DRUG_002'),
    ('Mounjaro', 'Tirzepatide', 'DRUG_002'),
    ('Zepbound', 'Tirzepatide', 'DRUG_002'),
    ('LY3298176', 'Tirzepatide', 'DRUG_002'),
    ('survodutide', 'Survodutide', 'DRUG_003'),
    ('BI 456906', 'Survodutide', 'DRUG_003'),
    ('resmetirom', 'Resmetirom', 'DRUG_004'),
    ('Rezdiffra', 'Resmetirom', 'DRUG_004'),
    ('MGL-3196', 'Resmetirom', 'DRUG_004');

-- ============================================
-- BRONZE: Ingestion metadata
-- ============================================
CREATE TABLE bronze.ingestion_log (
    id SERIAL PRIMARY KEY,
    source_name VARCHAR(50) NOT NULL,     -- clinicaltrials_gov, openfda, pubmed
    batch_id VARCHAR(100) NOT NULL,
    ingestion_ts TIMESTAMP DEFAULT NOW(),
    record_count INTEGER,
    payload_hash VARCHAR(64),
    minio_path VARCHAR(500),
    query_params JSONB,
    status VARCHAR(20) DEFAULT 'SUCCESS', -- SUCCESS, FAILED, PARTIAL
    error_message TEXT
);

CREATE TABLE bronze.watermarks (
    source_name VARCHAR(50) PRIMARY KEY,
    last_update_date DATE NOT NULL,
    last_ingestion_ts TIMESTAMP DEFAULT NOW()
);

-- Initialize watermarks (30 days back for first run)
INSERT INTO bronze.watermarks (source_name, last_update_date) VALUES
    ('clinicaltrials_gov', CURRENT_DATE - INTERVAL '30 days'),
    ('openfda', CURRENT_DATE - INTERVAL '90 days'),
    ('pubmed', CURRENT_DATE - INTERVAL '30 days');

-- ============================================
-- SILVER: Core dimension tables
-- ============================================
CREATE TABLE silver.dim_trial (
    id SERIAL,
    nct_id VARCHAR(20) NOT NULL,
    brief_title TEXT,
    official_title TEXT,
    phase VARCHAR(20),
    overall_status VARCHAR(50),
    sponsor_raw VARCHAR(255),
    sponsor_canonical VARCHAR(255),
    sponsor_canonical_id VARCHAR(50),
    start_date DATE,
    est_completion_date DATE,
    last_update_date DATE,
    enrollment_target INTEGER,
    study_type VARCHAR(50),
    allocation VARCHAR(50),
    masking VARCHAR(50),
    source_system VARCHAR(50) DEFAULT 'clinicaltrials_gov',
    valid_from TIMESTAMP NOT NULL DEFAULT NOW(),
    valid_to TIMESTAMP,  -- NULL = current version (SCD2)
    PRIMARY KEY (id)
);

CREATE INDEX idx_trial_nct ON silver.dim_trial(nct_id);
CREATE INDEX idx_trial_status ON silver.dim_trial(overall_status);
CREATE INDEX idx_trial_current ON silver.dim_trial(nct_id) WHERE valid_to IS NULL;

CREATE TABLE silver.fact_intervention (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    intervention_type VARCHAR(50),
    intervention_name VARCHAR(255),
    drug_canonical_name VARCHAR(255),
    drug_canonical_id VARCHAR(50),
    dosage_text TEXT,
    arm_group_labels TEXT[]
);

CREATE INDEX idx_intervention_nct ON silver.fact_intervention(nct_id);

CREATE TABLE silver.fact_outcome (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    outcome_type VARCHAR(20),  -- PRIMARY, SECONDARY, OTHER
    measure TEXT,
    time_frame VARCHAR(255),
    description TEXT,
    endpoint_class VARCHAR(100)  -- classified by SLM
);

CREATE INDEX idx_outcome_nct ON silver.fact_outcome(nct_id);

CREATE TABLE silver.fact_eligibility (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    criterion_type VARCHAR(20),  -- INCLUSION, EXCLUSION
    category VARCHAR(100),
    structured_value JSONB,
    original_text TEXT
);

CREATE INDEX idx_eligibility_nct ON silver.fact_eligibility(nct_id);

CREATE TABLE silver.trial_texts (
    nct_id VARCHAR(20) NOT NULL,
    field_name VARCHAR(100) NOT NULL, -- detailed_description, eligibility_criteria, brief_summary
    raw_text TEXT,
    updated_at TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (nct_id, field_name)
);

-- ============================================
-- SILVER: Adverse events (from openFDA FAERS)
-- ============================================
CREATE TABLE silver.dim_adverse_event (
    id SERIAL PRIMARY KEY,
    safety_report_id VARCHAR(50),
    drug_name VARCHAR(255),
    drug_canonical VARCHAR(255),
    reaction TEXT,
    outcome VARCHAR(100),
    seriousness VARCHAR(50),
    receive_date DATE,
    country VARCHAR(100),
    age NUMERIC(5,1),
    sex VARCHAR(10),
    indication TEXT,
    narrative_text TEXT
);

CREATE INDEX idx_ae_drug ON silver.dim_adverse_event(drug_name);
CREATE INDEX idx_ae_report ON silver.dim_adverse_event(safety_report_id);

-- ============================================
-- SILVER: Publications (from PubMed)
-- ============================================
CREATE TABLE silver.dim_publication (
    pmid VARCHAR(20) PRIMARY KEY,
    title TEXT,
    journal VARCHAR(500),
    pub_date DATE,
    first_author VARCHAR(255),
    author_count INTEGER,
    abstract TEXT
);

CREATE INDEX idx_pub_date ON silver.dim_publication(pub_date);

-- ============================================
-- SILVER: Change tracking
-- ============================================
CREATE TABLE silver.fact_change_event (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    change_type VARCHAR(50) NOT NULL,  -- NEW_TRIAL, STATUS_CHANGE, RESULTS_POSTED, ENROLLMENT_CHANGE, COMPLETION_DATE_CHANGE
    field_changed VARCHAR(100),
    old_value TEXT,
    new_value TEXT,
    detected_date TIMESTAMP DEFAULT NOW(),
    batch_id VARCHAR(100)
);

CREATE INDEX idx_change_nct ON silver.fact_change_event(nct_id);
CREATE INDEX idx_change_date ON silver.fact_change_event(detected_date);

-- Unresolved entities flagged for manual review
CREATE TABLE silver.unresolved_entities (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(50),  -- sponsor, drug, condition
    raw_value VARCHAR(500),
    nct_id VARCHAR(20),
    flagged_at TIMESTAMP DEFAULT NOW(),
    resolved BOOLEAN DEFAULT FALSE,
    resolved_to VARCHAR(255)
);

-- ============================================
-- GOLD: Competitive landscape
-- ============================================
CREATE TABLE gold.competitive_landscape (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    sponsor VARCHAR(255),
    sponsor_id VARCHAR(50),
    drug VARCHAR(255),
    drug_id VARCHAR(50),
    indication VARCHAR(255),
    phase VARCHAR(20),
    overall_status VARCHAR(50),
    primary_endpoint TEXT,
    endpoint_class VARCHAR(100),
    enrollment_target INTEGER,
    start_date DATE,
    est_completion_date DATE,
    relevance_score NUMERIC(4,2),
    relevance_tier VARCHAR(10),   -- HIGH, MEDIUM, LOW
    competitor_tier VARCHAR(10),  -- TIER1, TIER2
    updated_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(nct_id)
);

-- ============================================
-- GOLD: Alerts
-- ============================================
CREATE TABLE gold.prioritized_alerts (
    id SERIAL PRIMARY KEY,
    nct_id VARCHAR(20) NOT NULL,
    change_event_id INTEGER REFERENCES silver.fact_change_event(id),
    change_type VARCHAR(50),
    sponsor VARCHAR(255),
    priority VARCHAR(10),  -- HIGH, MEDIUM, LOW
    relevance_score NUMERIC(4,2),
    detected_date TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE gold.alert_narratives (
    id SERIAL PRIMARY KEY,
    alert_id INTEGER REFERENCES gold.prioritized_alerts(id),
    nct_id VARCHAR(20),
    narrative TEXT,
    model_name VARCHAR(50),
    generation_ts TIMESTAMP DEFAULT NOW(),
    human_reviewed BOOLEAN DEFAULT FALSE,
    source_record_ids JSONB  -- traceability back to Silver
);

-- ============================================
-- GOLD: Weekly briefs
-- ============================================
CREATE TABLE gold.weekly_briefs (
    id SERIAL PRIMARY KEY,
    week_start DATE NOT NULL,
    week_end DATE NOT NULL,
    content TEXT NOT NULL,
    high_alert_count INTEGER,
    medium_alert_count INTEGER,
    low_alert_count INTEGER,
    generated_at TIMESTAMP DEFAULT NOW()
);
