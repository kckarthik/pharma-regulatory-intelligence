"""
DAG 1: Bronze Ingestion
───────────────────────
Pulls incremental data from ClinicalTrials.gov, openFDA, and PubMed.
Queries are driven by the config.watchlist table.
Raw JSON lands in MinIO Bronze layer.
Runs daily at 2AM UTC.
"""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.operators.trigger_dagrun import TriggerDagRunOperator

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from utils.db import get_watchlist, execute
from utils.minio_client import write_bronze
from utils.ctgov_client import (
    fetch_studies_by_condition,
    fetch_studies_by_intervention,
    fetch_studies_by_sponsor,
    deduplicate_studies,
)
from utils.openfda_client import fetch_adverse_events
from utils.pubmed_client import search_articles

import json
import logging

logger = logging.getLogger(__name__)

default_args = {
    "owner": "pharma-intel",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}


def _log_ingestion(metadata: dict, query_params: dict):
    """Write to bronze.ingestion_log."""
    execute(
        """INSERT INTO bronze.ingestion_log
           (source_name, batch_id, record_count, payload_hash, minio_path, query_params, status)
           VALUES (%s, %s, %s, %s, %s, %s, 'SUCCESS')""",
        (
            metadata["source_name"],
            metadata["batch_id"],
            metadata["record_count"],
            metadata["payload_hash"],
            metadata["minio_path"],
            json.dumps(query_params),
        ),
    )


LOOKBACK_DAYS = 30  # rolling window — Silver upserts handle deduplication


def _since_date(execution_date: str) -> str:
    """Always look back 30 days from execution date."""
    dt = datetime.strptime(execution_date, "%Y-%m-%d") - timedelta(days=LOOKBACK_DAYS)
    return dt.strftime("%Y-%m-%d")


def ingest_clinicaltrials(**context):
    """Pull from ClinicalTrials.gov based on watchlist queries."""
    execution_date = context["ds"]  # YYYY-MM-DD
    watchlist = get_watchlist()
    since_date = _since_date(execution_date)

    all_studies = []

    # Fetch by conditions
    for entry in watchlist.get("condition", []):
        studies = fetch_studies_by_condition(entry["query_value"], since_date)
        all_studies.extend(studies)
        logger.info(f"CT.gov condition '{entry['query_value']}': {len(studies)} studies")

    # Fetch by interventions
    for entry in watchlist.get("intervention", []):
        studies = fetch_studies_by_intervention(entry["query_value"], since_date)
        all_studies.extend(studies)
        logger.info(f"CT.gov intervention '{entry['query_value']}': {len(studies)} studies")

    # Fetch by sponsors
    for entry in watchlist.get("sponsor", []):
        studies = fetch_studies_by_sponsor(entry["query_value"], since_date)
        all_studies.extend(studies)
        logger.info(f"CT.gov sponsor '{entry['query_value']}': {len(studies)} studies")

    # Deduplicate (same trial can match multiple queries)
    unique_studies = deduplicate_studies(all_studies)
    logger.info(f"CT.gov total: {len(all_studies)} raw → {len(unique_studies)} deduplicated")

    if not unique_studies:
        logger.info("No new/updated studies from ClinicalTrials.gov")
        return

    # Write to MinIO Bronze
    batch_id = f"ctgov_{execution_date}"
    metadata = write_bronze("clinicaltrials", unique_studies, execution_date, batch_id)
    _log_ingestion(metadata, {"since_date": since_date, "watchlist_queries": len(all_studies)})

    # Push count to XCom for downstream
    context["ti"].xcom_push(key="ctgov_count", value=len(unique_studies))


def ingest_openfda(**context):
    """Pull adverse events from openFDA for watchlist drugs."""
    execution_date = context["ds"]
    watchlist = get_watchlist()
    since_date = _since_date(execution_date).replace("-", "")  # YYYYMMDD format

    all_events = []
    drugs_queried = []

    for entry in watchlist.get("intervention", []):
        drug = entry["query_value"]
        events = fetch_adverse_events(drug, since_date)
        if events:
            all_events.extend(events)
            drugs_queried.append(drug)
        logger.info(f"openFDA FAERS '{drug}': {len(events)} events")

    if not all_events:
        logger.info("No new adverse events from openFDA")
        return

    batch_id = f"openfda_{execution_date}"
    metadata = write_bronze("openfda", all_events, execution_date, batch_id)
    _log_ingestion(metadata, {"since_date": since_date, "drugs": drugs_queried})
    context["ti"].xcom_push(key="openfda_count", value=len(all_events))


def ingest_pubmed(**context):
    """Pull new articles from PubMed for watchlist conditions + interventions."""
    execution_date = context["ds"]
    watchlist = get_watchlist()
    since_date = _since_date(execution_date).replace("-", "/")  # YYYY/MM/DD format

    all_articles = []
    seen_pmids = set()

    # Build combined queries: condition + intervention pairs
    conditions = [e["query_value"] for e in watchlist.get("condition", [])]
    interventions = [e["query_value"] for e in watchlist.get("intervention", [])]

    queries = []
    for cond in conditions[:3]:  # limit to avoid too many queries
        queries.append(cond)
        for intr in interventions[:3]:
            queries.append(f"{cond} {intr}")

    for query in queries:
        articles = search_articles(query, since_date, max_results=50)
        for article in articles:
            if article["pmid"] not in seen_pmids:
                seen_pmids.add(article["pmid"])
                all_articles.append(article)
        logger.info(f"PubMed '{query}': {len(articles)} articles")

    if not all_articles:
        logger.info("No new articles from PubMed")
        return

    batch_id = f"pubmed_{execution_date}"
    metadata = write_bronze("pubmed", all_articles, execution_date, batch_id)
    _log_ingestion(metadata, {"since_date": since_date, "queries": queries})
    context["ti"].xcom_push(key="pubmed_count", value=len(all_articles))


# ── DAG Definition ──

with DAG(
    dag_id="bronze_ingest",
    default_args=default_args,
    description="Daily ingestion from public pharma data sources into MinIO Bronze layer",
    schedule_interval="0 2 * * *",  # 2 AM UTC daily
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["bronze", "ingestion"],
) as dag:

    task_ctgov = PythonOperator(
        task_id="ingest_clinicaltrials",
        python_callable=ingest_clinicaltrials,
    )

    task_openfda = PythonOperator(
        task_id="ingest_openfda",
        python_callable=ingest_openfda,
    )

    task_pubmed = PythonOperator(
        task_id="ingest_pubmed",
        python_callable=ingest_pubmed,
    )

    trigger_silver = TriggerDagRunOperator(
        task_id="trigger_silver_transform",
        trigger_dag_id="silver_transform",
        wait_for_completion=False,
    )

    # All three sources run in parallel, then trigger Silver
    [task_ctgov, task_openfda, task_pubmed] >> trigger_silver
