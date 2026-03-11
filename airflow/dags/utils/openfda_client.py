"""openFDA FAERS (adverse events) and drug labeling client."""
import time
import logging
import requests

FAERS_URL = "https://api.fda.gov/drug/event.json"
LABEL_URL = "https://api.fda.gov/drug/label.json"
RATE_LIMIT_DELAY = 0.5
PAGE_SIZE = 100

logger = logging.getLogger(__name__)


def fetch_adverse_events(drug_name: str, since_date: str, max_records: int = 1000) -> list:
    """
    Fetch adverse events for a drug from openFDA FAERS.

    Args:
        drug_name: e.g. "semaglutide"
        since_date: YYYYMMDD format e.g. "20260101"
        max_records: safety cap

    Returns:
        List of adverse event records
    """
    all_events = []
    skip = 0

    while skip < max_records:
        params = {
            "search": f'patient.drug.openfda.generic_name:"{drug_name}" AND receivedate:[{since_date} TO *]',
            "limit": PAGE_SIZE,
            "skip": skip,
        }

        try:
            resp = requests.get(FAERS_URL, params=params, timeout=60)
            if resp.status_code == 404:
                logger.info(f"No FAERS records for {drug_name} since {since_date}")
                break
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error(f"openFDA FAERS request failed: {e}")
            break

        results = data.get("results", [])
        if not results:
            break

        all_events.extend(results)
        total = data.get("meta", {}).get("results", {}).get("total", 0)
        logger.info(f"Fetched {len(all_events)}/{total} FAERS events for {drug_name}")

        if len(all_events) >= total:
            break

        skip += PAGE_SIZE
        time.sleep(RATE_LIMIT_DELAY)

    return all_events


def fetch_drug_labels(drug_name: str, limit: int = 10) -> list:
    """Fetch drug labeling information."""
    params = {
        "search": f'openfda.generic_name:"{drug_name}"',
        "limit": limit,
    }

    try:
        resp = requests.get(LABEL_URL, params=params, timeout=30)
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        return resp.json().get("results", [])
    except requests.RequestException as e:
        logger.error(f"openFDA label request failed: {e}")
        return []
