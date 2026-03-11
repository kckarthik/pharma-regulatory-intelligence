"""PubMed E-utilities client for literature monitoring."""
import time
import logging
import requests
import xml.etree.ElementTree as ET

BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
RATE_LIMIT_DELAY = 0.34  # 3 requests/sec without API key

logger = logging.getLogger(__name__)


def search_articles(query: str, since_date: str, max_results: int = 100) -> list:
    """
    Search PubMed and return article metadata.

    Args:
        query: search term e.g. "NASH semaglutide"
        since_date: YYYY/MM/DD format
        max_results: cap on results

    Returns:
        List of article dicts with pmid, title, abstract, authors, journal, pub_date
    """
    # Step 1: esearch to get PMIDs
    pmids = _esearch(query, since_date, max_results)
    if not pmids:
        return []

    # Step 2: efetch to get article details
    articles = _efetch(pmids)
    return articles


def _esearch(query: str, since_date: str, max_results: int) -> list:
    """Search PubMed and return list of PMIDs."""
    params = {
        "db": "pubmed",
        "term": query,
        "datetype": "edat",
        "mindate": since_date,
        "maxdate": "3000",
        "retmax": max_results,
        "retmode": "json",
    }

    try:
        resp = requests.get(f"{BASE_URL}/esearch.fcgi", params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        pmids = data.get("esearchresult", {}).get("idlist", [])
        logger.info(f"PubMed search '{query}': found {len(pmids)} articles")
        return pmids
    except requests.RequestException as e:
        logger.error(f"PubMed esearch failed: {e}")
        return []


def _efetch(pmids: list) -> list:
    """Fetch article details for a list of PMIDs."""
    if not pmids:
        return []

    # Batch in groups of 50
    articles = []
    for i in range(0, len(pmids), 50):
        batch = pmids[i:i + 50]
        params = {
            "db": "pubmed",
            "id": ",".join(batch),
            "retmode": "xml",
        }

        try:
            resp = requests.get(f"{BASE_URL}/efetch.fcgi", params=params, timeout=60)
            resp.raise_for_status()
            batch_articles = _parse_pubmed_xml(resp.text)
            articles.extend(batch_articles)
        except requests.RequestException as e:
            logger.error(f"PubMed efetch failed for batch: {e}")

        time.sleep(RATE_LIMIT_DELAY)

    return articles


def _parse_pubmed_xml(xml_text: str) -> list:
    """Parse PubMed XML response into article dicts."""
    articles = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.error(f"XML parse error: {e}")
        return []

    for article_elem in root.findall(".//PubmedArticle"):
        try:
            medline = article_elem.find("MedlineCitation")
            pmid = medline.findtext("PMID", "")
            art = medline.find("Article")

            title = art.findtext("ArticleTitle", "") if art is not None else ""

            # Abstract
            abstract_elem = art.find("Abstract") if art is not None else None
            abstract = ""
            if abstract_elem is not None:
                parts = abstract_elem.findall("AbstractText")
                abstract = " ".join(
                    (p.get("Label", "") + ": " if p.get("Label") else "") + (p.text or "")
                    for p in parts
                )

            # Journal
            journal = ""
            journal_elem = art.find("Journal") if art is not None else None
            if journal_elem is not None:
                journal = journal_elem.findtext("Title", "")

            # Authors
            authors = []
            author_list = art.find("AuthorList") if art is not None else None
            if author_list is not None:
                for author in author_list.findall("Author"):
                    last = author.findtext("LastName", "")
                    first = author.findtext("ForeName", "")
                    if last:
                        authors.append(f"{last} {first}".strip())

            # Publication date
            pub_date = ""
            pd_elem = art.find(".//PubDate") if art is not None else None
            if pd_elem is not None:
                year = pd_elem.findtext("Year", "")
                month = pd_elem.findtext("Month", "")
                day = pd_elem.findtext("Day", "")
                pub_date = f"{year}-{month}-{day}".strip("-")

            articles.append({
                "pmid": pmid,
                "title": title,
                "abstract": abstract,
                "authors": authors,
                "journal": journal,
                "pub_date": pub_date,
            })
        except Exception as e:
            logger.warning(f"Failed to parse article: {e}")
            continue

    return articles
