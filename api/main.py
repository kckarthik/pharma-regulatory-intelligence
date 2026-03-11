import os
import requests
import psycopg2
import psycopg2.extras
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from opensearchpy import OpenSearch
from typing import List, Optional

# ── Lazy-loaded model singletons (loaded once on first search request) ──
_encoder = None
_cross_encoder = None


def get_encoder():
    global _encoder
    if _encoder is None:
        from sentence_transformers import SentenceTransformer
        _encoder = SentenceTransformer("all-MiniLM-L6-v2")
    return _encoder


def get_cross_encoder():
    global _cross_encoder
    if _cross_encoder is None:
        from sentence_transformers import CrossEncoder
        _cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
    return _cross_encoder

app = FastAPI(title="Pharma Regulatory Intelligence API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PARAMS = {
    "host": os.getenv("POSTGRES_HOST", "postgres"),
    "dbname": os.getenv("POSTGRES_DB", "pharma_intel"),
    "user": os.getenv("POSTGRES_USER", "app"),
    "password": os.getenv("POSTGRES_PASSWORD", "changeme123"),
    "port": 5432,
}

OPENSEARCH_HOST = os.getenv("OPENSEARCH_HOST", "opensearch")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "ollama")
OLLAMA_PORT = os.getenv("OLLAMA_PORT", "11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")


def get_db():
    return psycopg2.connect(**DB_PARAMS)


def get_opensearch():
    return OpenSearch(
        hosts=[{"host": OPENSEARCH_HOST, "port": 9200}],
        use_ssl=False,
        verify_certs=False,
        http_compress=True,
    )


def query(sql, params=None):
    conn = get_db()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def query_one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


@app.get("/api/health")
def get_health():
    status = {}

    # Postgres
    try:
        query_one("SELECT 1")
        status["postgres"] = {"ok": True, "label": "PostgreSQL"}
    except Exception as e:
        status["postgres"] = {"ok": False, "label": "PostgreSQL", "error": str(e)}

    # OpenSearch
    try:
        info = get_opensearch().info()
        status["opensearch"] = {"ok": True, "label": f"OpenSearch v{info['version']['number']}"}
    except Exception as e:
        status["opensearch"] = {"ok": False, "label": "OpenSearch", "error": str(e)}

    # Ollama
    try:
        resp = requests.get(
            f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/tags", timeout=5
        )
        models = [m["name"] for m in resp.json().get("models", [])]
        status["ollama"] = {
            "ok": bool(models),
            "label": f"Ollama — {', '.join(models)}" if models else "Ollama — no models loaded",
        }
    except Exception as e:
        status["ollama"] = {"ok": False, "label": "Ollama", "error": str(e)}

    # MinIO (check via S3 endpoint)
    try:
        minio_host = os.getenv("MINIO_ENDPOINT", "minio:9000")
        resp = requests.get(f"http://{minio_host}/minio/health/live", timeout=5)
        status["minio"] = {"ok": resp.status_code == 200, "label": "MinIO"}
    except Exception as e:
        status["minio"] = {"ok": False, "label": "MinIO", "error": str(e)}

    return status


@app.get("/api/stats")
def get_stats():
    try:
        row = query_one("""
            SELECT
                (SELECT COUNT(*) FROM silver.dim_trial WHERE valid_to IS NULL)   AS total_trials,
                (SELECT COUNT(*) FROM gold.prioritized_alerts WHERE priority = 'HIGH')   AS high_alerts,
                (SELECT COUNT(*) FROM gold.prioritized_alerts WHERE priority = 'MEDIUM') AS medium_alerts,
                (SELECT COUNT(*) FROM silver.dim_adverse_event)                  AS total_faers,
                (SELECT COUNT(*) FROM silver.dim_publication)                    AS total_publications,
                (SELECT COUNT(*) FROM gold.alert_narratives)                     AS total_narratives,
                (SELECT COUNT(*) FROM gold.weekly_briefs)                        AS total_briefs,
                (SELECT COUNT(*) FROM silver.fact_change_event)                  AS total_changes
        """)
        return row
    except Exception as e:
        return {k: 0 for k in ["total_trials","high_alerts","medium_alerts","total_faers",
                                 "total_publications","total_narratives","total_briefs","total_changes",
                                 ]} | {"error": str(e)}


@app.get("/api/alerts")
def get_alerts(
    priority: List[str] = Query(default=["HIGH", "MEDIUM"]),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        placeholders = ",".join(["%s"] * len(priority))
        return query(f"""
            SELECT
                pa.id,
                pa.priority,
                pa.nct_id,
                pa.sponsor,
                pa.change_type,
                pa.relevance_score,
                pa.detected_date::text AS detected_date,
                an.narrative,
                an.model_name,
                t.brief_title,
                t.phase,
                t.overall_status
            FROM gold.prioritized_alerts pa
            LEFT JOIN gold.alert_narratives an ON pa.id = an.alert_id
            LEFT JOIN silver.dim_trial t ON pa.nct_id = t.nct_id AND t.valid_to IS NULL
            WHERE pa.priority IN ({placeholders})
            ORDER BY pa.relevance_score DESC, pa.detected_date DESC
            LIMIT %s OFFSET %s
        """, priority + [limit, offset])
    except Exception as e:
        return []


@app.get("/api/alerts/count")
def get_alert_count(priority: List[str] = Query(default=["HIGH", "MEDIUM"])):
    try:
        placeholders = ",".join(["%s"] * len(priority))
        row = query_one(
            f"SELECT COUNT(*) AS cnt FROM gold.prioritized_alerts WHERE priority IN ({placeholders})",
            priority,
        )
        return {"count": row["cnt"] if row else 0}
    except Exception as e:
        return {"count": 0, "error": str(e)}


@app.get("/api/landscape")
def get_landscape(
    sponsor: Optional[str] = Query(default=None),
    phase: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
):
    try:
        conditions, params = [], []
        if sponsor:
            conditions.append("sponsor ILIKE %s")
            params.append(f"%{sponsor}%")
        if phase:
            conditions.append("phase = %s")
            params.append(phase)
        if status:
            conditions.append("overall_status = %s")
            params.append(status)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        return query(f"""
            SELECT
                nct_id, sponsor, drug, phase, overall_status,
                primary_endpoint, enrollment_target,
                start_date::text AS start_date,
                est_completion_date::text AS est_completion_date,
                relevance_score, relevance_tier, competitor_tier
            FROM gold.competitive_landscape
            {where}
            ORDER BY relevance_score DESC
        """, params or None)
    except Exception as e:
        return []


@app.get("/api/landscape/filters")
def get_landscape_filters():
    try:
        sponsors  = [r["sponsor"]         for r in query("SELECT DISTINCT sponsor         FROM gold.competitive_landscape WHERE sponsor         IS NOT NULL ORDER BY sponsor")]
        phases    = [r["phase"]            for r in query("SELECT DISTINCT phase            FROM gold.competitive_landscape WHERE phase            IS NOT NULL ORDER BY phase")]
        statuses  = [r["overall_status"]   for r in query("SELECT DISTINCT overall_status   FROM gold.competitive_landscape WHERE overall_status   IS NOT NULL ORDER BY overall_status")]
        return {"sponsors": sponsors, "phases": phases, "statuses": statuses}
    except Exception as e:
        return {"sponsors": [], "phases": [], "statuses": [], "error": str(e)}


@app.get("/api/briefs")
def get_briefs():
    try:
        return query("""
            SELECT id,
                   week_start::text AS week_start,
                   week_end::text   AS week_end,
                   content,
                   high_alert_count, medium_alert_count, low_alert_count,
                   generated_at::text AS generated_at
            FROM gold.weekly_briefs
            ORDER BY generated_at DESC
            LIMIT 10
        """)
    except Exception as e:
        return []


class SearchRequest(BaseModel):
    question: str


@app.post("/api/search")
def search(req: SearchRequest):
    ALL_INDICES = "pharma_trials,pharma_faers,pharma_pubmed,pharma_alerts"

    # ── Step 1: Embed query ──
    try:
        encoder = get_encoder()
        query_vec = encoder.encode([req.question], show_progress_bar=False)[0].tolist()
    except Exception as e:
        return {"answer": f"Embedding error: {e}", "sources": []}

    # ── Step 2: BM25 + kNN search (top 50 each) ──
    try:
        os_client = get_opensearch()
        bm25_hits = os_client.search(
            index=ALL_INDICES,
            body={
                "size": 50,
                "query": {
                    "multi_match": {
                        "query": req.question,
                        "fields": ["combined_text", "brief_title^2", "title^2",
                                   "narrative^2", "abstract", "reaction"],
                        "type": "best_fields",
                    }
                },
                "_source": {"excludes": ["embedding"]},
            },
        )["hits"]["hits"]

        knn_hits = os_client.search(
            index=ALL_INDICES,
            body={
                "size": 50,
                "query": {"knn": {"embedding": {"vector": query_vec, "k": 50}}},
                "_source": {"excludes": ["embedding"]},
            },
        )["hits"]["hits"]
    except Exception as e:
        return {"answer": f"OpenSearch error: {e}", "sources": []}

    # ── Step 3: Reciprocal Rank Fusion (k=60) ──
    rrf_k = 60
    scores: dict = {}
    for rank, hit in enumerate(bm25_hits):
        doc_id = f"{hit['_index']}:{hit['_id']}"
        src = hit["_source"]
        src["_index"] = hit["_index"]
        scores[doc_id] = (scores.get(doc_id, (0.0, src))[0] + 1.0 / (rrf_k + rank + 1), src)
    for rank, hit in enumerate(knn_hits):
        doc_id = f"{hit['_index']}:{hit['_id']}"
        src = hit["_source"]
        src["_index"] = hit["_index"]
        scores[doc_id] = (scores.get(doc_id, (0.0, src))[0] + 1.0 / (rrf_k + rank + 1), src)

    ranked = sorted(scores.values(), key=lambda x: x[0], reverse=True)[:50]

    # ── Step 4: Cross-encoder reranking (top 50 → top 10) ──
    try:
        cross_enc = get_cross_encoder()
        pairs = [(req.question, doc.get("combined_text", "")[:512]) for _, doc in ranked]
        ce_scores = cross_enc.predict(pairs)
        reranked = sorted(
            zip(ce_scores.tolist(), [doc for _, doc in ranked]),
            key=lambda x: x[0], reverse=True,
        )[:10]
    except Exception as e:
        # fallback: use RRF top 10 without reranking
        reranked = [(0.0, doc) for _, doc in ranked[:10]]

    # ── Step 5: Build context + sources ──
    sources, context_parts = [], []
    for _, doc in reranked:
        idx = doc.get("_index", "")
        if "pharma_trials" in idx:
            sources.append({"type": "TRIAL",  "id": doc.get("nct_id", ""),
                            "title": doc.get("brief_title", ""),
                            "detail": f"{doc.get('sponsor','')} | {doc.get('phase','')} | {doc.get('overall_status','')}"})
            context_parts.append(f"[TRIAL] {doc.get('brief_title','')} — {doc.get('combined_text','')[:400]}")
        elif "pharma_faers" in idx:
            sources.append({"type": "FAERS",  "id": doc.get("safety_report_id", ""),
                            "title": f"{doc.get('drug_name','')} — {doc.get('reaction','')}",
                            "detail": f"{doc.get('seriousness','')} | {doc.get('outcome','')}"})
            context_parts.append(f"[FAERS] {doc.get('combined_text','')[:400]}")
        elif "pharma_pubmed" in idx:
            sources.append({"type": "PUBMED", "id": doc.get("pmid", ""),
                            "title": doc.get("title", ""), "detail": doc.get("journal", "")})
            context_parts.append(f"[PUBMED] {doc.get('title','')} — {doc.get('abstract','')[:400]}")
        elif "pharma_alerts" in idx:
            sources.append({"type": "ALERT",  "id": doc.get("nct_id", ""),
                            "title": f"{doc.get('change_type','')} | Priority: {doc.get('priority','')}",
                            "detail": doc.get("sponsor", "")})
            context_parts.append(f"[ALERT] {doc.get('combined_text','')[:400]}")

    context = "\n\n".join(context_parts)
    prompt = f"""You are a pharmaceutical regulatory intelligence assistant.
Answer the question using ONLY the provided data. Each item is tagged with its source: [TRIAL], [FAERS], [PUBMED], or [ALERT].
Cite the source tag when referencing data. If the data doesn't contain the answer, say so.

Data:
{context[:3000]}

Question: {req.question}

Answer concisely with source citations:"""

    # ── Step 6: Ollama answer generation ──
    try:
        resp = requests.post(
            f"http://{OLLAMA_HOST}:{OLLAMA_PORT}/api/generate",
            json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
                  "options": {"temperature": 0.2, "num_ctx": 4096}},
            timeout=120,
        )
        resp.raise_for_status()
        answer = resp.json().get("response", "No response generated.")
    except Exception as e:
        answer = f"Ollama error: {e}"

    return {"answer": answer, "sources": sources}
