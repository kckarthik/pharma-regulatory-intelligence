"""
DAG 3: Gold Enrichment
──────────────────────
Builds business-ready datasets from Silver layer.
- Task 1: Build competitive landscape table (SQL aggregation + rule-based scoring)
- Task 2: Prioritize change alerts (rule-based scoring)
- Task 3: Generate narratives for HIGH/MEDIUM alerts (Qwen 2.5 1.5B)
- Task 4: Compile weekly brief (Jinja2 template, no SLM)
Triggered by silver_transform DAG.
"""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.python import PythonOperator

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from utils.db import get_connection, fetch_all, fetch_one, execute
from utils.llm_client import generate_alert_narrative
from utils.opensearch_client import create_indices, index_alerts

from jinja2 import Template
import json
import logging

logger = logging.getLogger(__name__)

default_args = {
    "owner": "pharma-intel",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
}


# ──────────────────────────────────────────────
# Task 1: Build competitive landscape
# ──────────────────────────────────────────────

def build_competitive_landscape(**context):
    """
    Aggregate Silver data into a denormalized competitive landscape table.
    Relevance scoring is rule-based:
      - TIER1 competitor: +0.3
      - Phase 3: +0.2
      - Matching endpoint class: +0.2
      - Active/Recruiting status: +0.2
      - Has results posted: +0.1
    """
    with get_connection() as conn:
        cur = conn.cursor()

        # Clear and rebuild
        cur.execute("DELETE FROM gold.competitive_landscape")

        cur.execute("""
            INSERT INTO gold.competitive_landscape
                (nct_id, sponsor, sponsor_id, drug, drug_id, indication,
                 phase, overall_status, primary_endpoint, endpoint_class,
                 enrollment_target, start_date, est_completion_date,
                 relevance_score, relevance_tier, competitor_tier, updated_at)
            SELECT DISTINCT ON (t.nct_id)
                t.nct_id,
                COALESCE(t.sponsor_canonical, t.sponsor_raw) as sponsor,
                t.sponsor_canonical_id,
                i.drug_canonical_name,
                i.drug_canonical_id,
                'NASH' as indication,  -- from watchlist context
                t.phase,
                t.overall_status,
                o.measure as primary_endpoint,
                o.endpoint_class,
                t.enrollment_target,
                t.start_date,
                t.est_completion_date,

                -- Relevance score calculation
                (
                    CASE WHEN w.priority = 'TIER1' THEN 0.3 ELSE 0.1 END  -- competitor tier
                    + CASE WHEN t.phase IN ('PHASE3', 'PHASE4') THEN 0.2 ELSE 0.0 END
                    + CASE WHEN t.overall_status IN ('RECRUITING', 'ACTIVE_NOT_RECRUITING', 'ENROLLING_BY_INVITATION') THEN 0.2 ELSE 0.0 END
                    + CASE WHEN o.measure IS NOT NULL THEN 0.1 ELSE 0.0 END
                ) as relevance_score,

                -- Relevance tier
                CASE
                    WHEN (
                        CASE WHEN w.priority = 'TIER1' THEN 0.3 ELSE 0.1 END
                        + CASE WHEN t.phase IN ('PHASE3', 'PHASE4') THEN 0.2 ELSE 0.0 END
                        + CASE WHEN t.overall_status IN ('RECRUITING', 'ACTIVE_NOT_RECRUITING') THEN 0.2 ELSE 0.0 END
                    ) >= 0.6 THEN 'HIGH'
                    WHEN (
                        CASE WHEN w.priority = 'TIER1' THEN 0.3 ELSE 0.1 END
                        + CASE WHEN t.phase IN ('PHASE3', 'PHASE4') THEN 0.2 ELSE 0.0 END
                    ) >= 0.4 THEN 'MEDIUM'
                    ELSE 'LOW'
                END as relevance_tier,

                COALESCE(w.priority, 'TIER2') as competitor_tier,
                NOW()

            FROM silver.dim_trial t
            LEFT JOIN silver.fact_intervention i
                ON t.nct_id = i.nct_id AND i.intervention_type = 'DRUG'
            LEFT JOIN silver.fact_outcome o
                ON t.nct_id = o.nct_id AND o.outcome_type = 'PRIMARY'
            LEFT JOIN config.sponsor_dictionary sd
                ON t.sponsor_canonical_id = sd.canonical_id
            LEFT JOIN config.watchlist w
                ON (
                    (w.query_type = 'sponsor' AND LOWER(COALESCE(t.sponsor_canonical, t.sponsor_raw)) LIKE LOWER('%' || w.query_value || '%'))
                    OR (w.query_type = 'intervention' AND LOWER(COALESCE(i.drug_canonical_name, i.intervention_name)) LIKE LOWER('%' || w.query_value || '%'))
                )
                AND w.active = TRUE
            WHERE t.valid_to IS NULL  -- current version only
            ORDER BY t.nct_id, w.priority NULLS LAST, i.drug_canonical_name NULLS LAST, o.measure NULLS LAST

            ON CONFLICT (nct_id) DO UPDATE SET
                sponsor = EXCLUDED.sponsor,
                phase = EXCLUDED.phase,
                overall_status = EXCLUDED.overall_status,
                primary_endpoint = EXCLUDED.primary_endpoint,
                relevance_score = EXCLUDED.relevance_score,
                relevance_tier = EXCLUDED.relevance_tier,
                updated_at = NOW()
        """)

        landscape_count = cur.rowcount
        conn.commit()
        cur.close()

    logger.info(f"Competitive landscape rebuilt: {landscape_count} trials")


# ──────────────────────────────────────────────
# Task 2: Prioritize alerts
# ──────────────────────────────────────────────

def prioritize_alerts(**context):
    """
    Score and prioritize change events.
    Uses competitive landscape relevance + change type severity.
    """
    execution_date = context["ds"]

    with get_connection() as conn:
        cur = conn.cursor()

        # Get unprocessed change events
        cur.execute("""
            SELECT ce.id, ce.nct_id, ce.change_type,
                   COALESCE(cl.sponsor, t.sponsor_raw) as sponsor,
                   COALESCE(cl.relevance_score, 0) as base_score,
                   COALESCE(cl.competitor_tier, 'TIER2') as competitor_tier
            FROM silver.fact_change_event ce
            LEFT JOIN gold.competitive_landscape cl ON ce.nct_id = cl.nct_id
            LEFT JOIN silver.dim_trial t ON ce.nct_id = t.nct_id AND t.valid_to IS NULL
            WHERE ce.id NOT IN (SELECT change_event_id FROM gold.prioritized_alerts WHERE change_event_id IS NOT NULL)
              AND DATE(ce.detected_date) = %s
        """, (execution_date,))

        events = cur.fetchall()
        if not events:
            logger.info("No new change events to prioritize")
            conn.commit()
            cur.close()
            return

        for event in events:
            evt_id, nct_id, change_type, sponsor, base_score, comp_tier = event

            # Change type severity bonus
            type_score = {
                "NEW_TRIAL": 0.2,
                "STATUS_CHANGE": 0.15,
                "RESULTS_POSTED": 0.2,
                "ENROLLMENT_CHANGE": 0.05,
                "COMPLETION_DATE_CHANGE": 0.1,
            }.get(change_type, 0.0)

            final_score = round(float(base_score) + type_score, 2)

            if final_score >= 0.6:
                priority = "HIGH"
            elif final_score >= 0.35:
                priority = "MEDIUM"
            else:
                priority = "LOW"

            cur.execute("""
                INSERT INTO gold.prioritized_alerts
                    (nct_id, change_event_id, change_type, sponsor, priority, relevance_score, detected_date)
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
            """, (nct_id, evt_id, change_type, sponsor, priority, final_score))

        conn.commit()
        cur.close()

    logger.info(f"Prioritized {len(events)} alerts")


# ──────────────────────────────────────────────
# Task 3: Narrative generation (template + LLM top-N override)
# ──────────────────────────────────────────────

_STATUS_MEANING = {
    "RECRUITING":               "the trial is actively enrolling patients",
    "ACTIVE_NOT_RECRUITING":    "enrollment is complete and the trial is ongoing",
    "COMPLETED":                "the trial has finished — results may be forthcoming",
    "TERMINATED":               "the trial was stopped early",
    "SUSPENDED":                "enrollment has been temporarily halted",
    "WITHDRAWN":                "the trial was withdrawn before enrolling any patients",
    "ENROLLING_BY_INVITATION":  "enrollment is by invitation only",
    "NOT_YET_RECRUITING":       "the trial has not yet started enrolling",
    "UNKNOWN":                  "status is currently unknown",
}

_PHASE_LABEL = {
    "PHASE1": "Phase 1", "PHASE2": "Phase 2", "PHASE3": "Phase 3",
    "PHASE4": "Phase 4", "PHASE1_PHASE2": "Phase 1/2", "PHASE2_PHASE3": "Phase 2/3",
    "NA": "non-interventional", "EARLY_PHASE1": "early Phase 1",
}


def _template_narrative(alert: dict) -> str:
    """3-sentence deterministic narrative. Runs in microseconds, no LLM."""
    nct_id     = alert.get("nct_id", "Unknown")
    sponsor    = alert.get("sponsor") or "An unknown sponsor"
    change     = alert.get("change_type", "UNKNOWN")
    old_val    = alert.get("old_value") or "unknown"
    new_val    = alert.get("new_value") or "unknown"
    phase      = _PHASE_LABEL.get(alert.get("phase") or "NA", alert.get("phase") or "unknown phase")
    drug       = alert.get("drug") or ""
    enrollment = alert.get("enrollment_target")
    completion = alert.get("est_completion_date")
    endpoint   = alert.get("primary_endpoint") or "not specified"
    title      = alert.get("brief_title") or nct_id
    tier       = "a TIER1 key competitor" if alert.get("competitor_tier") == "TIER1" else "a tracked competitor"

    drug_str  = f" ({drug})" if drug else ""
    enr_str   = f"{enrollment:,} patients" if enrollment else "an undisclosed number of patients"
    comp_str  = str(completion)[:7] if completion else "an unspecified date"

    if change == "NEW_TRIAL":
        s1 = f"{sponsor} registered a new {phase} trial{drug_str} ({nct_id}): \"{title}\", targeting {enr_str}."
        s2 = f"As {tier}, this entry expands competitive activity at {phase} — pipeline density at this stage directly affects partnering and market timing."
        s3 = f"Primary endpoint: {endpoint}. Estimated completion: {comp_str}."

    elif change == "STATUS_CHANGE":
        new_m = _STATUS_MEANING.get(new_val, new_val)
        old_m = _STATUS_MEANING.get(old_val, old_val)
        s1 = f"{sponsor}'s {phase}{drug_str} trial ({nct_id}) changed status from {old_val} to {new_val}."
        s2 = f"This means {new_m} — previously {old_m}. For {tier} at {phase}, this transition signals a shift in competitive timeline."
        s3 = f"Enrollment: {enr_str}. Estimated completion: {comp_str}."

    elif change == "ENROLLMENT_CHANGE":
        try:
            delta = int(new_val) - int(old_val)
            direction = f"increased by {delta:,}" if delta > 0 else f"decreased by {abs(delta):,}"
            implication = "a potential scope expansion or safety monitoring requirement" if delta > 0 else "a possible protocol amendment or feasibility concern"
        except (ValueError, TypeError):
            direction = f"changed from {old_val} to {new_val}"
            implication = "a protocol amendment"
        s1 = f"{sponsor}'s {phase}{drug_str} trial ({nct_id}) {direction} in enrollment target, now {new_val} patients."
        s2 = f"Mid-trial enrollment changes typically reflect {implication}, which may affect competitive timelines."
        s3 = f"Estimated completion: {comp_str}. Primary endpoint: {endpoint}."

    elif change == "COMPLETION_DATE_CHANGE":
        s1 = f"{sponsor}'s {phase}{drug_str} trial ({nct_id}) shifted estimated completion from {old_val} to {new_val}."
        try:
            from datetime import datetime as _dt
            months = int((_dt.strptime(str(new_val)[:10], "%Y-%m-%d") - _dt.strptime(str(old_val)[:10], "%Y-%m-%d")).days / 30)
            s2 = (f"The {months}-month delay may reflect enrollment challenges, protocol amendments, or a safety hold."
                  if months > 0 else
                  f"The {abs(months)}-month acceleration suggests strong enrollment — a positive signal for {tier}'s timeline.")
        except Exception:
            s2 = f"Timeline shifts for {tier} at {phase} may affect market entry sequencing and NDA submission windows."
        s3 = f"Enrollment: {enr_str}. Primary endpoint: {endpoint}."

    elif change == "RESULTS_POSTED":
        s1 = f"{sponsor} posted results for its {phase}{drug_str} trial ({nct_id}): \"{title}\"."
        s2 = f"Posted results from {tier} at {phase} provide direct efficacy and safety data for competitive positioning and regulatory benchmarking."
        s3 = f"Primary endpoint: {endpoint}. Enrollment: {enr_str}."

    else:
        s1 = f"{sponsor}'s trial ({nct_id}) recorded a change: {change}."
        s2 = f"This update from {tier} warrants review in the context of the broader competitive landscape."
        s3 = f"Phase: {phase}. Estimated completion: {comp_str}."

    return f"{s1} {s2} {s3}"


def generate_narratives(**context):
    """
    Step 1: Template narrative for every pending HIGH/MEDIUM alert — instant, covers all.
    Step 2: LLM override (Ollama) for the top 15 by relevance score — ~5 min, richer text.
    """
    LLM_TOP_N = 15

    alerts = fetch_all("""
        SELECT DISTINCT ON (pa.id)
            pa.id as alert_id, pa.nct_id, pa.change_type, pa.sponsor, pa.priority,
            pa.relevance_score,
            COALESCE(cl.competitor_tier, 'TIER2') as competitor_tier,
            ce.field_changed, ce.old_value, ce.new_value,
            t.brief_title, t.phase, t.enrollment_target, t.est_completion_date,
            i.drug_canonical_name as drug,
            o.measure as primary_endpoint
        FROM gold.prioritized_alerts pa
        JOIN silver.fact_change_event ce ON pa.change_event_id = ce.id
        LEFT JOIN silver.dim_trial t ON pa.nct_id = t.nct_id AND t.valid_to IS NULL
        LEFT JOIN silver.fact_outcome o ON pa.nct_id = o.nct_id AND o.outcome_type = 'PRIMARY'
        LEFT JOIN silver.fact_intervention i ON pa.nct_id = i.nct_id AND i.intervention_type = 'DRUG'
        LEFT JOIN gold.competitive_landscape cl ON pa.nct_id = cl.nct_id
        WHERE pa.priority IN ('HIGH', 'MEDIUM')
          AND pa.id NOT IN (SELECT alert_id FROM gold.alert_narratives WHERE alert_id IS NOT NULL)
        ORDER BY pa.id, pa.relevance_score DESC
    """)

    if not alerts:
        logger.info("No alerts needing narrative generation")
        return

    # Step 1: bulk insert template narratives for all pending alerts
    rows = [
        (a["alert_id"], a["nct_id"], _template_narrative(dict(a)), "template",
         json.dumps({"alert_id": a["alert_id"]}))
        for a in alerts
    ]
    with get_connection() as conn:
        cur = conn.cursor()
        cur.executemany(
            """INSERT INTO gold.alert_narratives
               (alert_id, nct_id, narrative, model_name, source_record_ids)
               VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            rows,
        )
        conn.commit()
        cur.close()
    logger.info(f"Template narratives inserted: {len(rows)}")

    # Step 2: override top LLM_TOP_N with Ollama
    model_name = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
    top_alerts = sorted(alerts, key=lambda r: float(r["relevance_score"] or 0), reverse=True)[:LLM_TOP_N]
    llm_count = 0
    for alert in top_alerts:
        narrative = generate_alert_narrative({
            "nct_id": alert["nct_id"],
            "brief_title": alert.get("brief_title", "Unknown"),
            "sponsor": alert.get("sponsor", "Unknown"),
            "phase": alert.get("phase", "Unknown"),
            "change_type": alert["change_type"],
            "field_changed": alert.get("field_changed", ""),
            "old_value": alert.get("old_value", ""),
            "new_value": alert.get("new_value", ""),
            "primary_endpoint": alert.get("primary_endpoint", "Not specified"),
            "enrollment": str(alert.get("enrollment_target", "Not specified")),
            "est_completion": str(alert.get("est_completion_date", "Not specified")),
        })
        if narrative:
            execute(
                "UPDATE gold.alert_narratives SET narrative = %s, model_name = %s WHERE alert_id = %s",
                (narrative, model_name, alert["alert_id"]),
            )
            llm_count += 1
            logger.info(f"LLM override: {alert['nct_id']} (score={alert['relevance_score']})")

    logger.info(f"Done: {len(rows)} template + {llm_count} LLM narratives")


# ──────────────────────────────────────────────
# Task: Index alerts to OpenSearch
# ──────────────────────────────────────────────

def index_alerts_to_opensearch(**context):
    """Incrementally index new prioritized alerts (last 2 days) with narratives into OpenSearch."""
    create_indices()

    alerts_data = fetch_all("""
        SELECT pa.id as alert_id, pa.nct_id, pa.change_type,
               pa.sponsor, pa.priority,
               COALESCE(an.narrative, '') as narrative,
               t.brief_title
        FROM gold.prioritized_alerts pa
        LEFT JOIN gold.alert_narratives an ON pa.id = an.alert_id
        LEFT JOIN silver.dim_trial t ON pa.nct_id = t.nct_id AND t.valid_to IS NULL
        WHERE pa.detected_date >= NOW() - INTERVAL '2 days'
    """)

    if not alerts_data:
        logger.info("No alerts to index into OpenSearch")
        return

    alert_docs = []
    for a in alerts_data:
        a = dict(a)
        a["combined_text"] = " ".join(filter(None, [
            a.get("nct_id", ""),
            a.get("change_type", ""),
            a.get("sponsor", ""),
            a.get("priority", ""),
            a.get("brief_title", ""),
            a.get("narrative", ""),
        ]))
        a.pop("brief_title", None)
        alert_docs.append(a)

    index_alerts(alert_docs)
    logger.info(f"Indexed {len(alert_docs)} alerts to OpenSearch")


# ──────────────────────────────────────────────
# Task 4: Weekly brief (Jinja2, no SLM)
# ──────────────────────────────────────────────

WEEKLY_BRIEF_TEMPLATE = Template("""# Weekly Competitive Intelligence Brief
## Week of {{ week_start }} → {{ week_end }}

---

## 🔴 High Priority — Top {{ high_alerts | length }} Alerts
*Showing the {{ high_alerts | length }} highest-scored alerts out of {{ high_total }} total HIGH alerts this week.*

{% for alert in high_alerts %}
### {{ loop.index }}. {{ alert.nct_id }} — {{ alert.change_type | replace("_", " ") | title }}
**Sponsor:** {{ alert.sponsor or "Unknown" }} | **Score:** {{ "%.2f" | format(alert.relevance_score | float) }}

{{ alert.narrative }}

---
{% endfor %}
{% if not high_alerts %}
No high-priority alerts this week.
{% endif %}

## 🟡 Medium Priority — Summary ({{ medium_total }} alerts)

**By change type:**
{% for row in medium_by_type %}
- **{{ row.change_type | replace("_", " ") | title }}**: {{ row.cnt }} alerts
{%- endfor %}

**Most active sponsors:**
{% for row in medium_by_sponsor %}
- {{ row.sponsor or "Unknown" }}: {{ row.cnt }} alerts
{%- endfor %}

---

## 🟢 Low Priority
{{ low_count }} low-priority changes detected. Review in the Alert Feed for details.

---

## 📊 Landscape Snapshot

| Metric | Count |
|--------|-------|
| Total trials tracked | {{ total_trials }} |
| New registrations this week | {{ new_trials }} |
| Status changes this week | {{ status_changes }} |
| Active Phase 3 trials | {{ phase3_active }} |

**Phase distribution (active trials):**
{% for row in phase_dist %}
- {{ row.phase or "Unknown" }}: {{ row.cnt }} trials ({{ row.recruiting }} recruiting)
{%- endfor %}

**Top sponsors by trial count:**
{% for row in top_sponsors %}
- {{ row.sponsor or "Unknown" }}: {{ row.cnt }} trials
{%- endfor %}

---
*Generated automatically. All alerts should be verified against primary sources.*
""")


def compile_weekly_brief(**context):
    """
    Compile weekly brief from Gold tables using Jinja2 template.
    Runs on Sundays or can be triggered manually.
    """
    execution_date = context["ds"]
    week_end = execution_date
    # Calculate week start (7 days back)
    from datetime import datetime as dt
    end_dt = dt.strptime(execution_date, "%Y-%m-%d")
    start_dt = end_dt - timedelta(days=7)
    week_start = start_dt.strftime("%Y-%m-%d")

    # Check if brief already exists for this week
    existing = fetch_one(
        "SELECT id FROM gold.weekly_briefs WHERE week_start = %s AND week_end = %s",
        (week_start, week_end)
    )
    if existing:
        logger.info(f"Weekly brief already exists for {week_start} to {week_end}")
        return

    date_params = (week_start, week_end)

    # TOP 10 HIGH alerts with narratives (not all 1,000+)
    high_alerts = fetch_all("""
        SELECT pa.nct_id, pa.sponsor, pa.change_type, pa.relevance_score,
               COALESCE(an.narrative, '') as narrative
        FROM gold.prioritized_alerts pa
        LEFT JOIN gold.alert_narratives an ON pa.id = an.alert_id
        WHERE pa.priority = 'HIGH'
          AND pa.detected_date >= %s AND pa.detected_date < (%s)::date + 1
        ORDER BY pa.relevance_score DESC
        LIMIT 10
    """, date_params)

    # MEDIUM: grouped summaries only — no individual narratives
    medium_by_type = fetch_all("""
        SELECT change_type, COUNT(*) as cnt
        FROM gold.prioritized_alerts
        WHERE priority = 'MEDIUM'
          AND detected_date >= %s AND detected_date < (%s)::date + 1
        GROUP BY change_type ORDER BY cnt DESC
    """, date_params)

    medium_by_sponsor = fetch_all("""
        SELECT COALESCE(sponsor, 'Unknown') as sponsor, COUNT(*) as cnt
        FROM gold.prioritized_alerts
        WHERE priority = 'MEDIUM'
          AND detected_date >= %s AND detected_date < (%s)::date + 1
        GROUP BY sponsor ORDER BY cnt DESC
        LIMIT 8
    """, date_params)

    # Aggregate counts + landscape breakdown in one query
    stats_row = fetch_one("""
        SELECT
            (SELECT COUNT(*) FROM gold.prioritized_alerts
             WHERE priority = 'HIGH'
               AND detected_date >= %s AND detected_date < (%s)::date + 1)  AS high_total,
            (SELECT COUNT(*) FROM gold.prioritized_alerts
             WHERE priority = 'MEDIUM'
               AND detected_date >= %s AND detected_date < (%s)::date + 1)  AS medium_total,
            (SELECT COUNT(*) FROM gold.prioritized_alerts
             WHERE priority = 'LOW'
               AND detected_date >= %s AND detected_date < (%s)::date + 1)  AS low_count,
            (SELECT COUNT(*) FROM silver.fact_change_event
             WHERE change_type = 'NEW_TRIAL'
               AND detected_date >= %s AND detected_date < (%s)::date + 1)  AS new_trials,
            (SELECT COUNT(*) FROM silver.fact_change_event
             WHERE change_type = 'STATUS_CHANGE'
               AND detected_date >= %s AND detected_date < (%s)::date + 1)  AS status_changes,
            (SELECT COUNT(*) FROM gold.competitive_landscape)                AS total_trials,
            (SELECT COUNT(*) FROM gold.competitive_landscape
             WHERE phase = 'PHASE3'
               AND overall_status IN ('RECRUITING', 'ACTIVE_NOT_RECRUITING')) AS phase3_active
    """, (week_start, week_end,
          week_start, week_end,
          week_start, week_end,
          week_start, week_end,
          week_start, week_end))

    # Phase distribution
    phase_dist = fetch_all("""
        SELECT phase,
               COUNT(*) as cnt,
               COUNT(*) FILTER (WHERE overall_status IN ('RECRUITING','ENROLLING_BY_INVITATION')) as recruiting
        FROM gold.competitive_landscape
        WHERE phase IS NOT NULL
        GROUP BY phase ORDER BY cnt DESC
        LIMIT 6
    """)

    # Top sponsors by trial count
    top_sponsors = fetch_all("""
        SELECT COALESCE(sponsor, 'Unknown') as sponsor, COUNT(*) as cnt
        FROM gold.competitive_landscape
        GROUP BY sponsor ORDER BY cnt DESC
        LIMIT 8
    """)

    s = stats_row or {}
    content = WEEKLY_BRIEF_TEMPLATE.render(
        week_start=week_start,
        week_end=week_end,
        high_alerts=high_alerts,
        high_total=s.get("high_total", 0),
        medium_total=s.get("medium_total", 0),
        medium_by_type=medium_by_type,
        medium_by_sponsor=medium_by_sponsor,
        low_count=s.get("low_count", 0),
        new_trials=s.get("new_trials", 0),
        status_changes=s.get("status_changes", 0),
        total_trials=s.get("total_trials", 0),
        phase3_active=s.get("phase3_active", 0),
        phase_dist=phase_dist,
        top_sponsors=top_sponsors,
    )

    execute("""
        INSERT INTO gold.weekly_briefs
            (week_start, week_end, content, high_alert_count, medium_alert_count, low_alert_count)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (week_start, week_end, content,
          s.get("high_total", 0), s.get("medium_total", 0), s.get("low_count", 0)))

    logger.info(f"Weekly brief compiled: {s.get('high_total',0)} HIGH, {s.get('medium_total',0)} MEDIUM, {s.get('low_count',0)} LOW")


# ── DAG Definition ──

with DAG(
    dag_id="gold_enrich",
    default_args=default_args,
    description="Build Gold layer: competitive landscape, alerts, narratives, weekly brief",
    schedule_interval=None,  # Triggered by silver_transform
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["gold", "enrichment", "slm"],
) as dag:

    task_landscape = PythonOperator(
        task_id="build_competitive_landscape",
        python_callable=build_competitive_landscape,
    )

    task_prioritize = PythonOperator(
        task_id="prioritize_alerts",
        python_callable=prioritize_alerts,
    )

    task_narratives = PythonOperator(
        task_id="generate_narratives",
        python_callable=generate_narratives,
    )

    task_brief = PythonOperator(
        task_id="compile_weekly_brief",
        python_callable=compile_weekly_brief,
    )

    task_index_alerts = PythonOperator(
        task_id="index_alerts_to_opensearch",
        python_callable=index_alerts_to_opensearch,
    )

    task_landscape >> task_prioritize >> task_narratives >> task_index_alerts >> task_brief
