"""
OpenSearch client with sentence-transformer embeddings and cross-encoder reranking.
Models are lazy-loaded singletons to avoid loading at DAG parse time.
"""
import os
import logging
from opensearchpy import OpenSearch, helpers

logger = logging.getLogger(__name__)

# ── Config ──

EMBEDDING_DIM = 384
EMBED_MODEL = "all-MiniLM-L6-v2"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# ── Lazy-loaded model singletons ──

_encoder = None
_cross_encoder = None


def get_encoder():
    """Lazy-load the bi-encoder embedding model."""
    global _encoder
    if _encoder is None:
        from sentence_transformers import SentenceTransformer
        _encoder = SentenceTransformer(EMBED_MODEL)
        logger.info(f"Loaded embedding model: {EMBED_MODEL}")
    return _encoder


def get_cross_encoder():
    """Lazy-load the cross-encoder reranking model."""
    global _cross_encoder
    if _cross_encoder is None:
        from sentence_transformers import CrossEncoder
        _cross_encoder = CrossEncoder(RERANK_MODEL)
        logger.info(f"Loaded cross-encoder: {RERANK_MODEL}")
    return _cross_encoder


def embed(texts):
    """Encode a list of texts into 384-dim vectors. Returns list of lists."""
    if not texts:
        return []
    encoder = get_encoder()
    vectors = encoder.encode(texts, show_progress_bar=False, batch_size=32)
    return vectors.tolist()


# ── OpenSearch connection ──

def get_client():
    host = os.getenv("OPENSEARCH_HOST", "opensearch")
    return OpenSearch(
        hosts=[{"host": host, "port": 9200}],
        http_compress=True,
        use_ssl=False,
        verify_certs=False,
    )


# ── Index definitions ──

_KNN_FIELD = {
    "type": "knn_vector",
    "dimension": EMBEDDING_DIM,
    "method": {
        "name": "hnsw",
        "space_type": "cosinesimil",
        "engine": "lucene",
    },
}

INDICES = {
    "pharma_trials": {
        "nct_id": {"type": "keyword"},
        "brief_title": {"type": "text"},
        "phase": {"type": "keyword"},
        "overall_status": {"type": "keyword"},
        "sponsor": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "drug": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "primary_endpoint": {"type": "text"},
        "enrollment_target": {"type": "integer"},
        "est_completion_date": {"type": "date", "format": "yyyy-MM-dd||epoch_millis", "ignore_malformed": True},
        "combined_text": {"type": "text"},
        "embedding": _KNN_FIELD,
    },
    "pharma_faers": {
        "safety_report_id": {"type": "keyword"},
        "drug_name": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "reaction": {"type": "text"},
        "outcome": {"type": "keyword"},
        "seriousness": {"type": "keyword"},
        "country": {"type": "keyword"},
        "age": {"type": "float"},
        "sex": {"type": "keyword"},
        "indication": {"type": "text"},
        "narrative_text": {"type": "text"},
        "combined_text": {"type": "text"},
        "embedding": _KNN_FIELD,
    },
    "pharma_pubmed": {
        "pmid": {"type": "keyword"},
        "title": {"type": "text"},
        "journal": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "pub_date": {"type": "date", "format": "yyyy-MM-dd||yyyy-MM||yyyy||epoch_millis", "ignore_malformed": True},
        "first_author": {"type": "text"},
        "abstract": {"type": "text"},
        "combined_text": {"type": "text"},
        "embedding": _KNN_FIELD,
    },
    "pharma_alerts": {
        "alert_id": {"type": "integer"},
        "nct_id": {"type": "keyword"},
        "change_type": {"type": "keyword"},
        "sponsor": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "priority": {"type": "keyword"},
        "narrative": {"type": "text"},
        "combined_text": {"type": "text"},
        "embedding": _KNN_FIELD,
    },
}


def create_indices():
    """Create all 4 indices if they don't exist."""
    client = get_client()
    for name, properties in INDICES.items():
        if not client.indices.exists(index=name):
            body = {
                "settings": {
                    "index": {
                        "knn": True,
                        "number_of_shards": 1,
                        "number_of_replicas": 0,
                    }
                },
                "mappings": {"properties": properties},
            }
            client.indices.create(index=name, body=body)
            logger.info(f"Created index: {name}")
        else:
            logger.info(f"Index already exists: {name}")


# ── Bulk indexing ──

BATCH_SIZE = 500  # Keep memory bounded: model (~90MB) + 500 vectors fits inside 1GB container limit


def _bulk_upsert(index_name, docs, id_field):
    """Embed combined_text in batches and bulk upsert documents.

    Processes BATCH_SIZE records at a time so the scheduler container
    never holds more than one batch of vectors in memory simultaneously.
    """
    if not docs:
        return 0

    total_success = 0
    client = get_client()

    for i in range(0, len(docs), BATCH_SIZE):
        batch = docs[i:i + BATCH_SIZE]
        texts = [d.get("combined_text", "")[:512] for d in batch]
        vectors = embed(texts)

        actions = []
        for doc, vec in zip(batch, vectors):
            doc["embedding"] = vec
            actions.append({
                "_op_type": "index",
                "_index": index_name,
                "_id": str(doc[id_field]),
                "_source": doc,
            })

        success, errors = helpers.bulk(client, actions, raise_on_error=False)
        if errors:
            logger.warning(f"Bulk index errors for {index_name} batch {i//BATCH_SIZE + 1}: {len(errors)}")
        total_success += success
        logger.info(f"{index_name}: indexed batch {i//BATCH_SIZE + 1}/{-(-len(docs)//BATCH_SIZE)} ({success} docs)")

    logger.info(f"Total indexed into {index_name}: {total_success}/{len(docs)}")
    return total_success


def index_trials(trials):
    return _bulk_upsert("pharma_trials", trials, "nct_id")


def index_faers(events):
    return _bulk_upsert("pharma_faers", events, "safety_report_id")


def index_pubmed(publications):
    return _bulk_upsert("pharma_pubmed", publications, "pmid")


def index_alerts(alerts):
    return _bulk_upsert("pharma_alerts", alerts, "alert_id")


# ── Hybrid search (BM25 + kNN with Reciprocal Rank Fusion) ──

def hybrid_search(query_text, indices=None, top_k=50):
    """
    BM25 keyword search + kNN semantic search, merged via RRF.

    Returns list of (rrf_score, doc) tuples.
    """
    if indices is None:
        indices = list(INDICES.keys())

    client = get_client()
    query_vec = embed([query_text])[0]
    index_str = ",".join(indices)

    # BM25 keyword search
    bm25_body = {
        "size": top_k,
        "query": {
            "multi_match": {
                "query": query_text,
                "fields": [
                    "combined_text", "brief_title^2", "title^2",
                    "narrative^2", "abstract", "reaction",
                ],
                "type": "best_fields",
            }
        },
        "_source": {"excludes": ["embedding"]},
    }

    # kNN semantic search
    knn_body = {
        "size": top_k,
        "query": {
            "knn": {
                "embedding": {
                    "vector": query_vec,
                    "k": top_k,
                }
            }
        },
        "_source": {"excludes": ["embedding"]},
    }

    bm25_hits = client.search(index=index_str, body=bm25_body)["hits"]["hits"]
    knn_hits = client.search(index=index_str, body=knn_body)["hits"]["hits"]

    # Reciprocal Rank Fusion (k=60 per original RRF paper)
    rrf_k = 60
    scores = {}

    for rank, hit in enumerate(bm25_hits):
        doc_id = f"{hit['_index']}:{hit['_id']}"
        src = hit["_source"]
        src["_index"] = hit["_index"]
        existing_score = scores.get(doc_id, (0.0, src))[0]
        scores[doc_id] = (existing_score + 1.0 / (rrf_k + rank + 1), src)

    for rank, hit in enumerate(knn_hits):
        doc_id = f"{hit['_index']}:{hit['_id']}"
        src = hit["_source"]
        src["_index"] = hit["_index"]
        existing_score = scores.get(doc_id, (0.0, src))[0]
        scores[doc_id] = (existing_score + 1.0 / (rrf_k + rank + 1), src)

    ranked = sorted(scores.values(), key=lambda x: x[0], reverse=True)
    return ranked[:top_k]


# ── Cross-encoder reranking ──

def rerank(query_text, candidates, top_n=10):
    """
    Rerank hybrid search candidates using cross-encoder.

    Args:
        query_text: user query
        candidates: list of (rrf_score, doc) from hybrid_search
        top_n: final number of results

    Returns:
        List of (ce_score, doc) tuples
    """
    if not candidates:
        return []

    cross_enc = get_cross_encoder()
    pairs = [(query_text, doc.get("combined_text", "")[:512]) for _, doc in candidates]
    ce_scores = cross_enc.predict(pairs)

    scored = list(zip(ce_scores.tolist(), [doc for _, doc in candidates]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_n]
