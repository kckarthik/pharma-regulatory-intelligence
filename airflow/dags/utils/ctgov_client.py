"""ClinicalTrials.gov API v2 client."""
import time
import logging
from datetime import datetime
from urllib.parse import urlencode, quote
import requests

BASE_URL = "https://clinicaltrials.gov/api/v2/studies"
RATE_LIMIT_DELAY = 1.0  # seconds between paginated requests
PAGE_SIZE = 100

logger = logging.getLogger(__name__)


def _date_filter(since_date: str) -> str:
    """Convert YYYY-MM-DD to the CT.gov v2 filter.advanced AREA syntax (MM/DD/YYYY)."""
    dt = datetime.strptime(since_date, "%Y-%m-%d")
    return f"AREA[LastUpdatePostDate]RANGE[{dt.strftime('%m/%d/%Y')},MAX]"


def fetch_studies_by_condition(condition: str, since_date: str, max_pages: int = 50) -> list:
    """
    Fetch studies matching a condition, updated since a given date.

    Args:
        condition: e.g. "NASH"
        since_date: ISO date string e.g. "2026-03-08"
        max_pages: safety limit on pagination

    Returns:
        List of study JSON objects
    """
    params = {
        "query.cond": condition,
        "filter.advanced": _date_filter(since_date),
        "pageSize": PAGE_SIZE,
        "format": "json",
    }
    return _paginate(params, max_pages)


def fetch_studies_by_intervention(intervention: str, since_date: str, max_pages: int = 50) -> list:
    """Fetch studies matching an intervention name."""
    params = {
        "query.intr": intervention,
        "filter.advanced": _date_filter(since_date),
        "pageSize": PAGE_SIZE,
        "format": "json",
    }
    return _paginate(params, max_pages)


def fetch_studies_by_sponsor(sponsor: str, since_date: str, max_pages: int = 50) -> list:
    """Fetch studies by sponsor/collaborator."""
    params = {
        "query.spons": sponsor,
        "filter.advanced": _date_filter(since_date),
        "pageSize": PAGE_SIZE,
        "format": "json",
    }
    return _paginate(params, max_pages)


def fetch_study_by_nct(nct_id: str) -> dict | None:
    """Fetch a single study by NCT ID."""
    url = f"{BASE_URL}/{nct_id}"
    try:
        resp = requests.get(url, params={"format": "json"}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        logger.error(f"Failed to fetch {nct_id}: {e}")
        return None


def _build_url(params: dict) -> str:
    """Build URL manually so filter.advanced CTQL brackets/slashes are not double-encoded."""
    parts = []
    for k, v in params.items():
        if k == "filter.advanced":
            # Keep CTQL chars unencoded: [ ] , / are meaningful to the API
            parts.append(f"filter.advanced={quote(str(v), safe='[],/')}")
        else:
            parts.append(f"{quote(k, safe='.')}={quote(str(v), safe='')}")
    return f"{BASE_URL}?{'&'.join(parts)}"


def _paginate(params: dict, max_pages: int) -> list:
    """Handle pagination through the API."""
    all_studies = []
    next_page_token = None
    page = 0

    while page < max_pages:
        if next_page_token:
            params["pageToken"] = next_page_token

        try:
            url = _build_url(params)
            resp = requests.get(url, timeout=60)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.error(f"API request failed on page {page}: {e}")
            break

        studies = data.get("studies", [])
        all_studies.extend(studies)

        total = data.get("totalCount", 0)
        logger.info(f"Page {page + 1}: fetched {len(studies)} studies (total available: {total})")

        next_page_token = data.get("nextPageToken")
        if not next_page_token:
            break

        page += 1
        time.sleep(RATE_LIMIT_DELAY)

    logger.info(f"Total studies fetched: {len(all_studies)}")
    return all_studies


def deduplicate_studies(studies: list) -> list:
    """Deduplicate studies by NCT ID (same trial may match multiple watchlist queries)."""
    seen = set()
    unique = []
    for study in studies:
        nct_id = _extract_nct_id(study)
        if nct_id and nct_id not in seen:
            seen.add(nct_id)
            unique.append(study)
    return unique


def _extract_nct_id(study: dict) -> str | None:
    """Extract NCT ID from the nested study JSON."""
    try:
        return study["protocolSection"]["identificationModule"]["nctId"]
    except (KeyError, TypeError):
        return None
