"""
DAG 2: Silver Transformation
─────────────────────────────
Reads raw JSON from MinIO Bronze, transforms into normalized Postgres tables.
- Task 1: Parse structured fields → dim_trial, fact_intervention, fact_outcome
- Task 2: Entity resolution via lookup dictionaries
- Task 3: SLM-based eligibility criteria extraction (Qwen 2.5 1.5B)
- Task 4: Change detection via SQL diff
Triggered by bronze_ingest DAG.
"""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.operators.trigger_dagrun import TriggerDagRunOperator

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from utils.db import get_connection, fetch_all, fetch_one, execute
from utils.minio_client import read_bronze, list_bronze_files
from utils.llm_client import extract_eligibility
from utils.opensearch_client import create_indices, index_trials, index_faers, index_pubmed

import json
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

default_args = {
    "owner": "pharma-intel",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
}


# ──────────────────────────────────────────────
# Task 1: Parse structured fields from CT.gov JSON
# ──────────────────────────────────────────────

def parse_structured_fields(**context):
    """Parse ClinicalTrials.gov JSON and load into Silver tables."""
    execution_date = context["ds"]

    # Read from MinIO
    batch_id = f"ctgov_{execution_date}"
    try:
        studies = read_bronze("clinicaltrials", execution_date, batch_id)
    except Exception as e:
        logger.warning(f"No Bronze data for {batch_id}: {e}")
        return

    if not studies:
        logger.info("No studies to process")
        return

    parsed_count = 0
    with get_connection() as conn:
        cur = conn.cursor()
        for study in studies:
            try:
                _upsert_trial(cur, study, execution_date)
                _insert_interventions(cur, study)
                _insert_outcomes(cur, study)
                _store_raw_texts(cur, study)
                parsed_count += 1
            except Exception as e:
                logger.error(f"Failed to parse study: {e}")
                continue
        conn.commit()
        cur.close()

    logger.info(f"Parsed {parsed_count}/{len(studies)} studies into Silver")
    context["ti"].xcom_push(key="parsed_count", value=parsed_count)


def _normalize_date(date_str):
    """Normalize partial CT.gov dates (YYYY-MM or YYYY) to full YYYY-MM-DD for Postgres."""
    if not date_str:
        return None
    parts = str(date_str).strip().split("-")
    if len(parts) == 1:
        return f"{parts[0]}-01-01"
    if len(parts) == 2:
        return f"{parts[0]}-{parts[1]}-01"
    return date_str


def _extract_field(study, *keys, default=None):
    """Safely navigate nested JSON."""
    node = study
    for key in keys:
        if isinstance(node, dict):
            node = node.get(key, default)
        else:
            return default
    return node if node is not None else default


def _upsert_trial(cur, study, execution_date):
    """Insert or update (SCD2) a trial record."""
    proto = study.get("protocolSection", {})
    ident = proto.get("identificationModule", {})
    status_mod = proto.get("statusModule", {})
    design = proto.get("designModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})

    nct_id = ident.get("nctId")
    if not nct_id:
        return

    # Extract fields
    brief_title = ident.get("briefTitle", "")
    official_title = ident.get("officialTitle", "")
    phase_list = _extract_field(design, "phases", default=[])
    phase = phase_list[0] if phase_list else "NA"
    overall_status = status_mod.get("overallStatus", "")
    sponsor_raw = _extract_field(sponsor_mod, "leadSponsor", "name", default="")

    start_info = status_mod.get("startDateStruct", {})
    start_date = start_info.get("date") if start_info else None
    completion_info = status_mod.get("completionDateStruct", {})
    est_completion = completion_info.get("date") if completion_info else None
    last_update = status_mod.get("lastUpdatePostDateStruct", {}).get("date")

    enrollment_info = design.get("enrollmentInfo", {})
    enrollment = enrollment_info.get("count") if enrollment_info else None

    study_type = design.get("studyType", "")
    design_info = design.get("designInfo", {})
    allocation = design_info.get("allocation", "") if design_info else ""
    masking_info = design_info.get("maskingInfo", {}) if design_info else {}
    masking = masking_info.get("masking", "") if masking_info else ""

    # Check if current version exists and has changed
    cur.execute(
        """SELECT id, overall_status, enrollment_target, est_completion_date, phase
           FROM silver.dim_trial WHERE nct_id = %s AND valid_to IS NULL""",
        (nct_id,)
    )
    existing = cur.fetchone()

    if existing:
        old_id, old_status, old_enrollment, old_completion, old_phase = existing
        changed = (
            old_status != overall_status
            or old_enrollment != enrollment
            or str(old_completion) != str(est_completion)
            or old_phase != phase
        )
        if not changed:
            return  # No meaningful change, skip

        # Close old version (SCD2)
        cur.execute(
            "UPDATE silver.dim_trial SET valid_to = NOW() WHERE id = %s",
            (old_id,)
        )

    # Insert new version
    cur.execute(
        """INSERT INTO silver.dim_trial
           (nct_id, brief_title, official_title, phase, overall_status,
            sponsor_raw, start_date, est_completion_date, last_update_date,
            enrollment_target, study_type, allocation, masking, valid_from)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, NOW())""",
        (nct_id, brief_title, official_title, phase, overall_status,
         sponsor_raw, _normalize_date(start_date), _normalize_date(est_completion),
         _normalize_date(last_update), enrollment, study_type, allocation, masking)
    )


def _insert_interventions(cur, study):
    """Insert intervention records (delete + reinsert for simplicity)."""
    proto = study.get("protocolSection", {})
    nct_id = _extract_field(proto, "identificationModule", "nctId")
    arms_module = proto.get("armsInterventionsModule", {})
    interventions = arms_module.get("interventions", [])

    if not nct_id or not interventions:
        return

    cur.execute("DELETE FROM silver.fact_intervention WHERE nct_id = %s", (nct_id,))

    for intr in interventions:
        cur.execute(
            """INSERT INTO silver.fact_intervention
               (nct_id, intervention_type, intervention_name, dosage_text, arm_group_labels)
               VALUES (%s, %s, %s, %s, %s)""",
            (
                nct_id,
                intr.get("type", ""),
                intr.get("name", ""),
                intr.get("description", ""),
                intr.get("armGroupLabels", []),
            )
        )


def _insert_outcomes(cur, study):
    """Insert outcome measure records."""
    proto = study.get("protocolSection", {})
    nct_id = _extract_field(proto, "identificationModule", "nctId")
    outcomes_mod = proto.get("outcomesModule", {})

    if not nct_id or not outcomes_mod:
        return

    cur.execute("DELETE FROM silver.fact_outcome WHERE nct_id = %s", (nct_id,))

    for otype, label in [("primaryOutcomes", "PRIMARY"), ("secondaryOutcomes", "SECONDARY")]:
        for outcome in outcomes_mod.get(otype, []):
            cur.execute(
                """INSERT INTO silver.fact_outcome
                   (nct_id, outcome_type, measure, time_frame, description)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    nct_id,
                    label,
                    outcome.get("measure", ""),
                    outcome.get("timeFrame", ""),
                    outcome.get("description", ""),
                )
            )


def _store_raw_texts(cur, study):
    """Store unstructured text fields for later SLM extraction."""
    proto = study.get("protocolSection", {})
    nct_id = _extract_field(proto, "identificationModule", "nctId")
    if not nct_id:
        return

    texts = {
        "brief_summary": _extract_field(proto, "descriptionModule", "briefSummary", default=""),
        "detailed_description": _extract_field(proto, "descriptionModule", "detailedDescription", default=""),
        "eligibility_criteria": _extract_field(proto, "eligibilityModule", "eligibilityCriteria", default=""),
    }

    for field_name, raw_text in texts.items():
        if raw_text:
            cur.execute(
                """INSERT INTO silver.trial_texts (nct_id, field_name, raw_text, updated_at)
                   VALUES (%s, %s, %s, NOW())
                   ON CONFLICT (nct_id, field_name) DO UPDATE
                   SET raw_text = EXCLUDED.raw_text, updated_at = NOW()""",
                (nct_id, field_name, raw_text)
            )


# ──────────────────────────────────────────────
# Task 2: Entity resolution
# ──────────────────────────────────────────────

def resolve_entities(**context):
    """Resolve sponsor and drug names using lookup dictionaries."""
    with get_connection() as conn:
        cur = conn.cursor()

        # Resolve sponsors
        cur.execute("""
            UPDATE silver.dim_trial t
            SET sponsor_canonical = d.canonical_name,
                sponsor_canonical_id = d.canonical_id
            FROM config.sponsor_dictionary d
            WHERE LOWER(t.sponsor_raw) = LOWER(d.variant_name)
              AND t.valid_to IS NULL
              AND t.sponsor_canonical IS NULL
        """)
        sponsor_count = cur.rowcount
        logger.info(f"Resolved {sponsor_count} sponsor names")

        # Resolve drug names in interventions
        cur.execute("""
            UPDATE silver.fact_intervention i
            SET drug_canonical_name = d.canonical_name,
                drug_canonical_id = d.canonical_id
            FROM config.drug_dictionary d
            WHERE LOWER(i.intervention_name) = LOWER(d.variant_name)
              AND i.drug_canonical_id IS NULL
        """)
        drug_count = cur.rowcount
        logger.info(f"Resolved {drug_count} drug names in interventions")

        # Resolve drug names in FAERS adverse events
        cur.execute("""
            UPDATE silver.dim_adverse_event ae
            SET drug_canonical = d.canonical_name
            FROM config.drug_dictionary d
            WHERE LOWER(ae.drug_name) = LOWER(d.variant_name)
              AND ae.drug_canonical IS NULL
        """)
        faers_drug_count = cur.rowcount
        logger.info(f"Resolved {faers_drug_count} drug names in FAERS")

        # Flag unresolved sponsors
        cur.execute("""
            INSERT INTO silver.unresolved_entities (entity_type, raw_value, nct_id)
            SELECT 'sponsor', sponsor_raw, nct_id
            FROM silver.dim_trial
            WHERE valid_to IS NULL
              AND sponsor_canonical IS NULL
              AND sponsor_raw IS NOT NULL
              AND sponsor_raw != ''
            ON CONFLICT DO NOTHING
        """)

        # Flag unresolved drugs
        cur.execute("""
            INSERT INTO silver.unresolved_entities (entity_type, raw_value, nct_id)
            SELECT 'drug', intervention_name, nct_id
            FROM silver.fact_intervention
            WHERE drug_canonical_id IS NULL
              AND intervention_type = 'DRUG'
              AND intervention_name IS NOT NULL
            ON CONFLICT DO NOTHING
        """)

        conn.commit()
        cur.close()


# ──────────────────────────────────────────────
# Task 3: SLM-based eligibility extraction
# ──────────────────────────────────────────────

def extract_eligibility_criteria(**context):
    """Use Qwen 2.5 1.5B to extract structured eligibility criteria from free text.
    Processes up to 50 trials per run with a 5-minute time budget to avoid blocking the pipeline.
    Remaining trials are picked up on the next DAG run.
    """
    import time as _time
    TIME_BUDGET_SECS = 300  # 5 minutes max — remaining trials caught on next run
    BATCH_SIZE = 50

    trials = fetch_all("""
        SELECT t.nct_id, t.raw_text
        FROM silver.trial_texts t
        LEFT JOIN silver.fact_eligibility e ON t.nct_id = e.nct_id
        WHERE t.field_name = 'eligibility_criteria'
          AND t.raw_text IS NOT NULL
          AND t.raw_text != ''
          AND e.id IS NULL
        LIMIT %s
    """, (BATCH_SIZE,))

    if not trials:
        logger.info("No new eligibility texts to extract")
        return

    extracted_count = 0
    start_time = _time.time()

    for trial in trials:
        if _time.time() - start_time > TIME_BUDGET_SECS:
            logger.info(f"Time budget reached — stopping at {extracted_count}/{len(trials)} trials. Remainder picked up next run.")
            break

        nct_id = trial["nct_id"]
        raw_text = trial["raw_text"]

        criteria = extract_eligibility(raw_text)

        if criteria:
            with get_connection() as conn:
                cur = conn.cursor()
                for c in criteria:
                    cur.execute(
                        """INSERT INTO silver.fact_eligibility
                           (nct_id, criterion_type, category, structured_value, original_text)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (
                            nct_id,
                            c.get("type", "OTHER"),
                            c.get("category", "OTHER"),
                            json.dumps({"value": c.get("value", "")}),
                            c.get("text", ""),
                        )
                    )
                conn.commit()
                cur.close()
            extracted_count += 1
            logger.info(f"Extracted {len(criteria)} criteria for {nct_id}")
        else:
            logger.warning(f"SLM extraction returned empty for {nct_id}")

    logger.info(f"Eligibility extraction complete: {extracted_count}/{len(trials)} trials in {int(_time.time()-start_time)}s")


# ──────────────────────────────────────────────
# Task: Parse FAERS adverse events from MinIO
# ──────────────────────────────────────────────

def parse_adverse_events(**context):
    """Parse openFDA FAERS JSON from MinIO Bronze into silver.dim_adverse_event."""
    execution_date = context["ds"]
    batch_id = f"openfda_{execution_date}"
    try:
        events = read_bronze("openfda", execution_date, batch_id)
    except Exception as e:
        logger.warning(f"No FAERS Bronze data for {batch_id}: {e}")
        return

    if not events:
        logger.info("No FAERS events to process")
        return

    parsed = 0
    with get_connection() as conn:
        cur = conn.cursor()

        # Delete existing records for this batch to prevent duplicates on re-run
        safety_ids = [evt.get("safetyreportid", "") for evt in events if evt.get("safetyreportid")]
        if safety_ids:
            cur.execute(
                "DELETE FROM silver.dim_adverse_event WHERE safety_report_id = ANY(%s)",
                (safety_ids,)
            )
            logger.info(f"Cleared {cur.rowcount} existing FAERS records for re-ingestion")

        for evt in events:
            try:
                patient = evt.get("patient", {})
                drugs = patient.get("drug", [{}])
                reactions = patient.get("reaction", [{}])

                safety_report_id = evt.get("safetyreportid", "")
                receive_date_raw = evt.get("receivedate", "")
                receive_date = (
                    f"{receive_date_raw[:4]}-{receive_date_raw[4:6]}-{receive_date_raw[6:8]}"
                    if len(receive_date_raw) == 8 else None
                )
                country = evt.get("occurcountry", "")
                seriousness = "serious" if evt.get("serious", "") == "1" else "non-serious"
                age = patient.get("patientonsetage")
                sex_code = patient.get("patientsex", "")
                sex = {"1": "Male", "2": "Female"}.get(sex_code, "Unknown")

                for drug_info in drugs[:3]:
                    drug_name = drug_info.get("medicinalproduct", "")
                    indication = drug_info.get("drugindication", "")
                    for rxn in reactions[:5]:
                        reaction = rxn.get("reactionmeddrapt", "")
                        outcome = rxn.get("reactionoutcome", "")
                        narrative = f"{drug_name} for {indication}: {reaction} ({outcome})"

                        cur.execute("""
                            INSERT INTO silver.dim_adverse_event
                            (safety_report_id, drug_name, reaction, outcome,
                             seriousness, receive_date, country, age, sex,
                             indication, narrative_text)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        """, (safety_report_id, drug_name, reaction, outcome,
                              seriousness, receive_date, country, age, sex,
                              indication, narrative))
                        parsed += 1
            except Exception as e:
                logger.error(f"Failed to parse FAERS event: {e}")
                continue
        conn.commit()
        cur.close()

    logger.info(f"Parsed {parsed} adverse event records into Silver")


# ──────────────────────────────────────────────
# Task: Parse PubMed publications from MinIO
# ──────────────────────────────────────────────

def parse_publications(**context):
    """Parse PubMed JSON from MinIO Bronze into silver.dim_publication."""
    execution_date = context["ds"]
    batch_id = f"pubmed_{execution_date}"
    try:
        articles = read_bronze("pubmed", execution_date, batch_id)
    except Exception as e:
        logger.warning(f"No PubMed Bronze data for {batch_id}: {e}")
        return

    if not articles:
        logger.info("No PubMed articles to process")
        return

    parsed = 0
    with get_connection() as conn:
        cur = conn.cursor()
        for art in articles:
            try:
                pmid = art.get("pmid", "")
                title = art.get("title", "")
                journal = art.get("journal", "")
                pub_date = art.get("pub_date") or None
                authors = art.get("authors", [])
                first_author = authors[0] if authors else ""
                author_count = len(authors)
                abstract = art.get("abstract", "")

                cur.execute("""
                    INSERT INTO silver.dim_publication
                    (pmid, title, journal, pub_date, first_author, author_count, abstract)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (pmid) DO UPDATE SET
                        title = EXCLUDED.title,
                        abstract = EXCLUDED.abstract,
                        journal = EXCLUDED.journal
                """, (pmid, title, journal, pub_date, first_author, author_count, abstract))
                parsed += 1
            except Exception as e:
                logger.error(f"Failed to parse PubMed article: {e}")
                continue
        cur.close()

    logger.info(f"Parsed {parsed} publications into Silver")


# ──────────────────────────────────────────────
# Task: Index Silver data into OpenSearch
# ──────────────────────────────────────────────

def index_to_opensearch(**context):
    """Incrementally embed and bulk-index new/changed Silver records into OpenSearch.

    Trials:  only versions created in the last 2 days (new inserts or SCD2 updates).
    FAERS:   matching the 30-day rolling window used by bronze ingest.
    PubMed:  matching the 30-day rolling window used by bronze ingest.
    """
    execution_date = context["ds"]
    since_date = (datetime.strptime(execution_date, "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")

    create_indices()

    # --- Index trials (new/changed in last 2 days) ---
    trials = fetch_all("""
        SELECT t.nct_id, t.brief_title, t.phase, t.overall_status,
               COALESCE(t.sponsor_canonical, t.sponsor_raw) as sponsor,
               i.drug_canonical_name as drug,
               o.measure as primary_endpoint,
               t.enrollment_target,
               t.est_completion_date::text as est_completion_date,
               tt_desc.raw_text as description,
               tt_elig.raw_text as eligibility_text
        FROM silver.dim_trial t
        LEFT JOIN silver.fact_intervention i
            ON t.nct_id = i.nct_id AND i.intervention_type = 'DRUG'
        LEFT JOIN silver.fact_outcome o
            ON t.nct_id = o.nct_id AND o.outcome_type = 'PRIMARY'
        LEFT JOIN silver.trial_texts tt_desc
            ON t.nct_id = tt_desc.nct_id AND tt_desc.field_name = 'brief_summary'
        LEFT JOIN silver.trial_texts tt_elig
            ON t.nct_id = tt_elig.nct_id AND tt_elig.field_name = 'eligibility_criteria'
        WHERE t.valid_to IS NULL
          AND t.valid_from >= NOW() - INTERVAL '2 days'
    """)
    trial_docs = []
    for t in trials:
        t = dict(t)
        t["combined_text"] = " ".join(filter(None, [
            t.get("brief_title", ""),
            t.get("sponsor", ""),
            t.get("drug", ""),
            t.get("phase", ""),
            t.get("overall_status", ""),
            t.get("primary_endpoint", ""),
            t.get("description", ""),
            t.get("eligibility_text", ""),
        ]))
        t.pop("description", None)
        t.pop("eligibility_text", None)
        trial_docs.append(t)
    if trial_docs:
        index_trials(trial_docs)
    logger.info(f"Indexed {len(trial_docs)} trials to OpenSearch")

    # --- Index FAERS (all records, FAERS has multi-month FDA lag so date filter is unreliable) ---
    faers = fetch_all("""
        SELECT safety_report_id, drug_name, reaction, outcome,
               seriousness, country, age, sex, indication, narrative_text
        FROM silver.dim_adverse_event
        LIMIT 5000
    """)
    faers_docs = []
    for f in faers:
        f = dict(f)
        f["combined_text"] = " ".join(filter(None, [
            f.get("drug_name", ""),
            f.get("reaction", ""),
            f.get("indication", ""),
            f.get("outcome", ""),
            f.get("narrative_text", ""),
        ]))
        faers_docs.append(f)
    if faers_docs:
        index_faers(faers_docs)
    logger.info(f"Indexed {len(faers_docs)} FAERS events to OpenSearch")

    # --- Index PubMed (30-day rolling window) ---
    pubs = fetch_all("""
        SELECT pmid, title, journal, pub_date::text as pub_date,
               first_author, abstract
        FROM silver.dim_publication
        WHERE pub_date >= %s
    """, (since_date,))
    pub_docs = []
    for p in pubs:
        p = dict(p)
        p["combined_text"] = " ".join(filter(None, [
            p.get("title", ""),
            p.get("abstract", ""),
        ]))
        pub_docs.append(p)
    if pub_docs:
        index_pubmed(pub_docs)
    logger.info(f"Indexed {len(pub_docs)} PubMed articles to OpenSearch")


# ──────────────────────────────────────────────
# Task 4: Change detection (pure SQL)
# ──────────────────────────────────────────────

def detect_changes(**context):
    """Detect changes by comparing current vs previous Silver snapshots."""
    execution_date = context["ds"]

    with get_connection() as conn:
        cur = conn.cursor()

        # Detect NEW trials (valid_from is today, no previous version)
        cur.execute("""
            INSERT INTO silver.fact_change_event
                (nct_id, change_type, field_changed, new_value, detected_date, batch_id)
            SELECT
                nct_id, 'NEW_TRIAL', 'nct_id', nct_id, NOW(), %s
            FROM silver.dim_trial
            WHERE valid_to IS NULL
              AND DATE(valid_from) = %s
              AND nct_id NOT IN (
                  SELECT DISTINCT nct_id FROM silver.dim_trial
                  WHERE valid_to IS NOT NULL
              )
        """, (f"change_{execution_date}", execution_date))
        new_trials = cur.rowcount
        logger.info(f"New trials detected: {new_trials}")

        # Detect STATUS changes (has a closed previous version with different status)
        cur.execute("""
            INSERT INTO silver.fact_change_event
                (nct_id, change_type, field_changed, old_value, new_value, detected_date, batch_id)
            SELECT
                curr.nct_id, 'STATUS_CHANGE', 'overall_status',
                prev.overall_status, curr.overall_status, NOW(), %s
            FROM silver.dim_trial curr
            JOIN silver.dim_trial prev
              ON curr.nct_id = prev.nct_id
              AND prev.valid_to IS NOT NULL
              AND DATE(prev.valid_to) = %s
            WHERE curr.valid_to IS NULL
              AND curr.overall_status != prev.overall_status
        """, (f"change_{execution_date}", execution_date))
        status_changes = cur.rowcount
        logger.info(f"Status changes detected: {status_changes}")

        # Detect ENROLLMENT changes
        cur.execute("""
            INSERT INTO silver.fact_change_event
                (nct_id, change_type, field_changed, old_value, new_value, detected_date, batch_id)
            SELECT
                curr.nct_id, 'ENROLLMENT_CHANGE', 'enrollment_target',
                prev.enrollment_target::text, curr.enrollment_target::text, NOW(), %s
            FROM silver.dim_trial curr
            JOIN silver.dim_trial prev
              ON curr.nct_id = prev.nct_id
              AND prev.valid_to IS NOT NULL
              AND DATE(prev.valid_to) = %s
            WHERE curr.valid_to IS NULL
              AND curr.enrollment_target IS DISTINCT FROM prev.enrollment_target
              AND curr.overall_status = prev.overall_status
        """, (f"change_{execution_date}", execution_date))
        enrollment_changes = cur.rowcount
        logger.info(f"Enrollment changes detected: {enrollment_changes}")

        # Detect COMPLETION DATE changes
        cur.execute("""
            INSERT INTO silver.fact_change_event
                (nct_id, change_type, field_changed, old_value, new_value, detected_date, batch_id)
            SELECT
                curr.nct_id, 'COMPLETION_DATE_CHANGE', 'est_completion_date',
                prev.est_completion_date::text, curr.est_completion_date::text, NOW(), %s
            FROM silver.dim_trial curr
            JOIN silver.dim_trial prev
              ON curr.nct_id = prev.nct_id
              AND prev.valid_to IS NOT NULL
              AND DATE(prev.valid_to) = %s
            WHERE curr.valid_to IS NULL
              AND curr.est_completion_date IS DISTINCT FROM prev.est_completion_date
              AND curr.overall_status = prev.overall_status
        """, (f"change_{execution_date}", execution_date))
        date_changes = cur.rowcount
        logger.info(f"Completion date changes detected: {date_changes}")

        conn.commit()
        cur.close()

    total = new_trials + status_changes + enrollment_changes + date_changes
    logger.info(f"Total change events: {total}")
    context["ti"].xcom_push(key="total_changes", value=total)


# ── DAG Definition ──

with DAG(
    dag_id="silver_transform",
    default_args=default_args,
    description="Transform Bronze data into normalized Silver tables with SLM extraction",
    schedule_interval=None,  # Triggered by bronze_ingest
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["silver", "transform"],
) as dag:

    task_parse = PythonOperator(
        task_id="parse_structured_fields",
        python_callable=parse_structured_fields,
    )

    task_adverse_events = PythonOperator(
        task_id="parse_adverse_events",
        python_callable=parse_adverse_events,
    )

    task_publications = PythonOperator(
        task_id="parse_publications",
        python_callable=parse_publications,
    )

    task_entities = PythonOperator(
        task_id="resolve_entities",
        python_callable=resolve_entities,
    )

    task_eligibility = PythonOperator(
        task_id="extract_eligibility_criteria",
        python_callable=extract_eligibility_criteria,
    )

    task_changes = PythonOperator(
        task_id="detect_changes",
        python_callable=detect_changes,
    )

    task_opensearch = PythonOperator(
        task_id="index_to_opensearch",
        python_callable=index_to_opensearch,
    )

    trigger_gold = TriggerDagRunOperator(
        task_id="trigger_gold_enrich",
        trigger_dag_id="gold_enrich",
        wait_for_completion=False,
    )

    # Parse CT.gov first; FAERS + PubMed + entity resolution + eligibility + changes run in parallel.
    # Eligibility no longer gates change detection or OpenSearch — it runs concurrently.
    task_parse >> [task_adverse_events, task_publications, task_entities, task_eligibility, task_changes]
    [task_adverse_events, task_publications, task_entities, task_eligibility, task_changes] >> task_opensearch >> trigger_gold
