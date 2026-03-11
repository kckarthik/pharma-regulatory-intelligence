# Pharma Regulatory Intelligence Platform

A self-hosted competitive intelligence system for pharmaceutical R&D and regulatory affairs teams. Automatically monitors ClinicalTrials.gov, FDA adverse event reports, and PubMed — surfacing what matters to your pipeline before your competitors act on it.

---

## The Business Problem

Drug development teams need to know:

- Which competitors just entered your indication with a new Phase 3 trial?
- Did a rival's trial just change status — from recruiting to completed?
- Are serious adverse events being reported for a drug competing with yours?
- What did the published literature say about your target mechanism this month?

Today, most teams answer these questions manually — a regulatory affairs associate spends hours each week scanning ClinicalTrials.gov, running PubMed searches, and compiling a Word document that is already stale by the time it gets reviewed. This platform automates that entire workflow end to end, delivering a prioritized, narrative-driven intelligence feed every day.

---

## What It Does

```
ClinicalTrials.gov ──┐
openFDA (FAERS)    ──┼──► Bronze (raw) ──► Silver (normalized) ──► Gold (intelligence)
PubMed             ──┘
                                                                         │
                                         ┌───────────────────────────────┼────────────────────────┐
                                         │                               │                        │
                                    Alert Feed                    Weekly Brief               Q&A Interface
                               (prioritized changes)         (executive summary)        (cited answers)
```

**Daily workflow:**
1. Pipeline runs at 2 AM UTC — ingests the last 30 days of activity from all three sources
2. Change detection fires — every trial status change, enrollment shift, new registration, or results posting generates an alert
3. Alerts are scored and ranked by competitive relevance (0.0 → 1.0)
4. Narrative summaries are generated for every alert — template-based for all, LLM-enriched for the top 15
5. A weekly brief compiles everything into an executive-ready markdown report
6. Analysts interact with the dashboard, filter by priority, and ask free-text questions backed by hybrid semantic search

---

## Therapeutic Focus: NASH / Metabolic Liver Disease

Out of the box, the platform monitors the **NASH (nonalcoholic steatohepatitis / MASH)** competitive landscape — one of the most active therapeutic areas in pharma, with multiple late-stage programs from major sponsors and a recently approved drug (Rezdiffra).

**Tracked TIER1 competitors:**

| Sponsor | Drug | Aliases |
|---|---|---|
| Novo Nordisk | Semaglutide | Ozempic, Wegovy, NNC0113-0217 |
| Eli Lilly | Tirzepatide | Mounjaro, Zepbound, LY3298176 |
| Madrigal Pharmaceuticals | Resmetirom | Rezdiffra, MGL-3196 |
| Boehringer Ingelheim | Survodutide | BI 456906 |

**TIER2:** All other sponsors with trials in NASH/MASH/metabolic liver disease indications.

Changing the watchlist (`config.watchlist`) redirects the entire platform to any other indication — oncology, CNS, cardiovascular, or a custom drug/sponsor combination. No code changes needed.

---

## Relevance Scoring

Every trial and alert carries a numeric relevance score (0.0 → 1.0). The scoring is fully transparent and rule-based — no black box, every score is explainable to a stakeholder.

### Stage 1: Trial Score (Competitive Landscape)

| Signal | Points | Rationale |
|---|---|---|
| TIER1 competitor on your watchlist | +0.30 | Directly tracked strategic competitor |
| TIER2 / untracked sponsor | +0.10 | In-indication but lower strategic priority |
| Phase 3 or Phase 4 | +0.20 | Late-stage — closest to market |
| Actively recruiting / not recruiting | +0.20 | Trial is executing, not stalled |
| Primary endpoint recorded | +0.10 | Data maturity signal |
| **Maximum possible** | **0.80** | |

**Tier thresholds:** HIGH ≥ 0.60 · MEDIUM ≥ 0.40 · LOW < 0.40

### Stage 2: Alert Score (Change Events)

The trial's landscape score serves as a **base**. Each detected change type adds a bonus:

| Change Type | Bonus | Rationale |
|---|---|---|
| NEW_TRIAL | +0.20 | New competitive entry — highest urgency |
| RESULTS_POSTED | +0.20 | Efficacy and safety data is now public |
| STATUS_CHANGE | +0.15 | Trial trajectory has shifted |
| COMPLETION_DATE_CHANGE | +0.10 | Regulatory timeline implications |
| ENROLLMENT_CHANGE | +0.05 | Possible protocol amendment |

**Worked example:** Novo Nordisk Phase 3 trial changes status to COMPLETED
- TIER1 (0.30) + Phase 3 (0.20) + was recruiting (0.20) + STATUS_CHANGE (0.15) = **score 0.85 → HIGH alert**

The watchlist is the primary lever. A TIER1 entry starts at 0.30 base vs 0.10 for untracked sponsors — that alone determines whether most trials surface as HIGH or get buried as LOW.

---

## Architecture

### Medallion Data Pipeline

```
┌─────────────────────────────────────────────────────────────┐
│  BRONZE — Raw Ingestion (MinIO object storage)              │
│  • ClinicalTrials.gov JSON via v2 API (rolling 30-day)      │
│  • openFDA FAERS adverse event reports                      │
│  • PubMed abstracts via Entrez API                          │
│  • Deduplication via MD5 hash — no duplicate records        │
│  • Audit trail: bronze.ingestion_log per batch              │
└────────────────────────────┬────────────────────────────────┘
                             │ auto-triggered
┌────────────────────────────▼────────────────────────────────┐
│  SILVER — Normalized & Versioned (PostgreSQL)               │
│  • dim_trial: SCD2 versioning — every update creates a      │
│    new row with valid_from / valid_to; full history kept     │
│  • fact_intervention, fact_outcome, fact_eligibility        │
│  • fact_change_event: SQL diff of consecutive trial versions │
│  • Entity resolution via sponsor + drug dictionaries        │
│  • 4 OpenSearch indices with 384-dim sentence vectors       │
└────────────────────────────┬────────────────────────────────┘
                             │ auto-triggered
┌────────────────────────────▼────────────────────────────────┐
│  GOLD — Intelligence Layer (PostgreSQL)                     │
│  • competitive_landscape: scored, denormalized view         │
│  • prioritized_alerts: scored change events                 │
│  • alert_narratives: template + LLM-generated summaries     │
│  • weekly_briefs: executive intelligence reports            │
└─────────────────────────────────────────────────────────────┘
```

### DAG Flow

```
bronze_ingest (daily 2 AM UTC)
  ├── ingest_clinicaltrials ─┐
  ├── ingest_openfda         ├──► silver_transform
  └── ingest_pubmed         ─┘      ├── parse_structured_fields
                                    ├── parse_adverse_events
                                    ├── parse_publications
                                    ├── resolve_entities
                                    ├── extract_eligibility (rule-based regex)
                                    ├── detect_changes
                                    └── index_to_opensearch
                                              │
                                              └──► gold_enrich
                                                     ├── build_competitive_landscape
                                                     ├── prioritize_alerts
                                                     ├── generate_narratives
                                                     │     ├── template for all alerts (instant)
                                                     │     └── LLM override for top 15 (Qwen)
                                                     ├── index_alerts_to_opensearch
                                                     └── compile_weekly_brief
```

### Key Design Decisions

**SCD2 for trial versioning** — every update to a trial creates a new version row rather than overwriting, preserving the full history of status, enrollment, and timeline changes. Change detection diffs consecutive versions to generate events.

**Rolling 30-day window, not watermarks** — the pipeline always re-fetches the last 30 days from all sources. This handles late-arriving data (FDA adverse events have a 6-month reporting lag), corrects upstream data errors, and makes every run idempotent.

**Rule-based eligibility extraction** — early versions used the LLM to parse eligibility criteria, taking 45 seconds per trial. This was replaced with regex-based categorisation (age, BMI, diagnosis, comorbidities, etc.) that runs in milliseconds with equivalent accuracy for structured criteria.

**Two-stage narrative generation** — template narratives cover all 1,400+ alerts instantly (deterministic, no LLM). The top 15 highest-scored alerts then get LLM-enriched text via Ollama. This gives 100% coverage without waiting hours for inference.

**Hybrid retrieval for Q&A** — the Q&A interface uses BM25 keyword search + kNN semantic search merged via Reciprocal Rank Fusion (k=60), then cross-encoder reranking (top 50 → top 10). This consistently outperforms either retrieval method alone, particularly for clinical terminology where exact terms matter (BM25) but synonyms and paraphrases also need to match (kNN).

---

## Stack

| Layer | Technology | Purpose |
|---|---|---|
| Orchestration | Apache Airflow 2.8 | DAG scheduling, retry logic, dependency management |
| Bronze storage | MinIO (S3-compatible) | Raw JSON object storage, audit log |
| Warehouse | PostgreSQL 16 | Silver + Gold normalized tables, full history |
| Search | OpenSearch 2.11 | BM25 + kNN vector search across 4 indices |
| Embeddings | all-MiniLM-L6-v2 | 384-dim sentence vectors (sentence-transformers) |
| Reranking | ms-marco-MiniLM-L-6-v2 | Cross-encoder passage reranking |
| LLM | Qwen 2.5 1.5B via Ollama | Alert narratives, Q&A answer generation |
| API | FastAPI | REST backend for the React dashboard |
| Frontend | React 18 + TypeScript + Tailwind | Dark-theme intelligence dashboard |

**Runs entirely on-premise.** No external API calls after initial data ingestion from public sources. No proprietary data leaves your environment.

---

## Dashboard

Accessible at `http://localhost:3000`

### Alert Feed
Prioritized list of trial changes detected in the last 30 days. Each alert shows:
- Priority badge (HIGH / MEDIUM / LOW) with live count per tier
- NCT ID linking directly to ClinicalTrials.gov
- Change type, sponsor, phase, and recruitment status
- AI-generated narrative explaining the competitive implication in plain English
- Template vs LLM badge indicating narrative source

### Competitive Landscape
Full searchable and filterable table of all tracked trials with relevance scores. Filter by sponsor, phase, and status. Summary metrics: total trials tracked, Phase 3 count, actively recruiting, HIGH relevance tier.

### Weekly Brief
Auto-compiled executive summary structured for senior stakeholders:
- **Top 10 HIGH-priority alerts** with full narratives and scores
- **MEDIUM alerts** grouped by change type and most active sponsors (not listed individually)
- **LOW count** — volume indicator only, not cluttering the brief
- **Landscape snapshot** — phase distribution, new registrations, status changes this week, top sponsors by trial count

### Q&A
Free-text question interface backed by hybrid retrieval across all four OpenSearch indices (trials, FAERS, PubMed, alerts). Each answer cites its source tags ([TRIAL], [FAERS], [PUBMED], [ALERT]).

Example questions:
- *"Which Phase 3 trials for semaglutide in NASH are currently recruiting?"*
- *"What serious adverse events have been reported for tirzepatide?"*
- *"Which sponsors posted trial results in the last 30 days?"*
- *"Summarize recent completion date changes for Novo Nordisk trials"*

---

## Getting Started

### Prerequisites
- Docker Desktop with WSL2 backend (Windows) or Docker Engine (Linux / macOS)
- 8 GB RAM minimum (16 GB recommended for comfortable headroom)
- 20 GB free disk space (Ollama model ~1 GB + OpenSearch data + pipeline outputs)

### 1. Clone and configure

```bash
git clone <repo-url>
cd pharma-reg-intel
# .env is pre-configured with defaults — change passwords for any non-local deployment
```

### 2. Start the stack

```bash
docker compose up -d
```

First startup takes 5–10 minutes. Ollama will automatically pull the `qwen2.5:1.5b` model (~1 GB download). All other services start immediately.

### 3. Verify services

| Service | URL | Credentials |
|---|---|---|
| React Dashboard | http://localhost:3000 | — |
| Airflow UI | http://localhost:8080 | admin / admin |
| FastAPI docs | http://localhost:8000/docs | — |
| MinIO console | http://localhost:9001 | minioadmin / minioadmin123 |
| OpenSearch | http://localhost:9200 | — |
| PostgreSQL | localhost:5432 | app / changeme123 |

### 4. Run the pipeline

In the Airflow UI (`http://localhost:8080`):
1. Navigate to **DAGs → bronze_ingest**
2. Click **Trigger DAG**
3. `silver_transform` and `gold_enrich` trigger automatically downstream
4. Full pipeline completes in ~15–30 minutes depending on API response times

The React dashboard will populate with trials, alerts, and a weekly brief once the Gold DAG completes.

### 5. Customise the watchlist

To monitor a different indication or competitor set, update the watchlist in Postgres — no code changes required:

```bash
docker compose exec postgres psql -U app -d pharma_intel
```

```sql
-- Add a TIER1 competitor sponsor
INSERT INTO config.watchlist (query_type, query_value, priority, active)
VALUES ('sponsor', 'AstraZeneca', 'TIER1', true);

-- Add a drug to track
INSERT INTO config.watchlist (query_type, query_value, priority, active)
VALUES ('intervention', 'GLP-1', 'TIER1', true);

-- Add a condition / indication
INSERT INTO config.watchlist (query_type, query_value, priority, active)
VALUES ('condition', 'Type 2 diabetes', 'TIER1', true);

-- View current watchlist
SELECT query_type, query_value, priority FROM config.watchlist WHERE active = TRUE;
```

Re-run the full pipeline after updating. The competitive landscape and all scores will rebuild against the new watchlist.

---

## API Reference

All endpoints served at `http://localhost:8000`. Full interactive docs at `/docs`.

| Endpoint | Method | Description |
|---|---|---|
| `/api/stats` | GET | Summary counts: trials, alerts by priority, FAERS, publications, briefs |
| `/api/alerts` | GET | Paginated alert feed. Params: `priority[]`, `limit`, `offset` |
| `/api/alerts/count` | GET | Alert count by priority filter |
| `/api/landscape` | GET | Full competitive landscape. Params: `sponsor`, `phase`, `status` |
| `/api/landscape/filters` | GET | Available distinct values for each filter |
| `/api/briefs` | GET | Last 10 weekly briefs ordered by generation date |
| `/api/search` | POST | Hybrid Q&A search. Body: `{"question": "..."}` |

The `/api/search` endpoint runs the full retrieval pipeline: BM25 + kNN → Reciprocal Rank Fusion → cross-encoder reranking → Qwen 2.5 1.5B answer generation.

---

## Database Schema

### Config (seed data — configure once)
- `config.watchlist` — therapeutic areas, drugs, and sponsors to monitor
- `config.sponsor_dictionary` — sponsor name variants → canonical name mapping
- `config.drug_dictionary` — drug name variants and trade names → canonical mapping

### Bronze (audit layer)
- `bronze.ingestion_log` — per-batch audit: source, record count, payload hash, query params
- `bronze.watermarks` — last successful pull date per source (informational only; 30-day window is used)

### Silver (normalized warehouse)
- `silver.dim_trial` — trial records with SCD2 versioning (`valid_from` / `valid_to`)
- `silver.fact_intervention` — drugs and interventions per trial
- `silver.fact_outcome` — primary and secondary endpoints
- `silver.fact_eligibility` — structured eligibility criteria (rule-extracted)
- `silver.fact_change_event` — detected changes between trial versions
- `silver.dim_adverse_event` — FDA FAERS adverse event reports
- `silver.dim_publication` — PubMed article metadata and abstracts
- `silver.unresolved_entities` — sponsors/drugs that didn't match any dictionary entry

### Gold (intelligence layer)
- `gold.competitive_landscape` — denormalized, scored view of all tracked trials
- `gold.prioritized_alerts` — scored and tiered change alerts
- `gold.alert_narratives` — generated summaries (template or LLM)
- `gold.weekly_briefs` — compiled weekly intelligence reports

---

## Project Structure

```
pharma-reg-intel/
├── docker-compose.yml              # Full 10-service stack
├── .env                            # Service credentials and config
├── postgres/
│   └── init.sql                    # Schema + seed data (watchlist, dictionaries)
├── airflow/
│   ├── Dockerfile                  # Python 3.11 + ML models baked in
│   └── dags/
│       ├── bronze_ingest.py        # DAG 1: ingest from 3 sources → MinIO
│       ├── silver_transform.py     # DAG 2: normalize, version, change-detect, embed
│       ├── gold_enrich.py          # DAG 3: score, narrate, brief
│       └── utils/
│           ├── ctgov_client.py     # ClinicalTrials.gov v2 API client
│           ├── openfda_client.py   # openFDA FAERS client
│           ├── pubmed_client.py    # PubMed Entrez client
│           ├── llm_client.py       # Ollama client + rule-based eligibility extraction
│           ├── opensearch_client.py # Embedding, indexing, hybrid search, reranking
│           ├── db.py               # PostgreSQL connection helpers
│           └── minio_client.py     # MinIO read/write helpers
├── api/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── main.py                     # FastAPI: stats, alerts, landscape, briefs, Q&A search
├── frontend/
│   ├── Dockerfile                  # Multi-stage: node:20 build → nginx:alpine serve
│   ├── nginx.conf                  # Proxies /api/* to api:8000
│   └── src/
│       ├── pages/                  # Dashboard, AlertFeed, Landscape, WeeklyBrief, QA
│       ├── components/             # Layout, StatCard, PriorityBadge
│       └── api/client.ts           # Typed API client
```

---

## Resource Usage

| Service | Allocated | Notes |
|---|---|---|
| Ollama | 2 GB | Qwen 2.5 1.5B quantised model |
| Airflow Scheduler | 1 GB | Sentence-transformer models baked into image |
| Airflow Webserver | 768 MB | |
| FastAPI | 768 MB | Sentence-transformer models loaded on first Q&A request |
| PostgreSQL | 512 MB | |
| OpenSearch | 512 MB | 256 MB JVM heap configured |
| MinIO | 300 MB | |
| React (nginx) | 128 MB | Static files only after build |
| **Total** | **~6 GB** | Fits on a standard developer laptop |

---

## Troubleshooting

**Dashboard shows zeros after pipeline run**
Check that the Gold DAG completed successfully in Airflow. The competitive landscape and alerts only populate after `gold_enrich` finishes — not after Silver.

**Ollama not responding**
Model may still be downloading on first run. Check: `docker logs pharma-reg-intel-ollama-1`. Allow 5–10 minutes for the ~1 GB model pull.

**OpenSearch Q&A slow on first query**
The sentence-transformer models (~180 MB) load into the API container on the first search request. Subsequent queries are fast. This is expected behaviour.

**No alerts generated despite trials in DB**
Alerts are generated from `fact_change_event` — they only appear when a trial's data *changes* between runs. On the very first run there is no previous version to diff against, so all trials are treated as NEW_TRIAL events. Run the pipeline twice to see status-change and enrollment-change alerts.

**Memory pressure / OOM kills**
Reduce Airflow parallelism in `.env`:
```
AIRFLOW__CORE__PARALLELISM=1
AIRFLOW__CORE__MAX_ACTIVE_TASKS_PER_DAG=1
```

**Unresolved sponsors or drugs**
Check `silver.unresolved_entities` in Postgres. Add the unresolved variant to `config.sponsor_dictionary` or `config.drug_dictionary` and re-run Silver transform.

```sql
-- Find unresolved entities
SELECT entity_type, raw_value, COUNT(*) as occurrences
FROM silver.unresolved_entities
GROUP BY entity_type, raw_value
ORDER BY occurrences DESC;

-- Add a sponsor variant
INSERT INTO config.sponsor_dictionary (variant_name, canonical_name, canonical_id)
VALUES ('Novo Nordisk Research Center', 'Novo Nordisk', 'SPONSOR_001');
```

---

## Extending the Platform

**Add a new data source** — implement a client in `airflow/dags/utils/`, store raw JSON to MinIO in `bronze_ingest.py`, add Silver normalisation in `silver_transform.py`, and add an OpenSearch index definition in `opensearch_client.py`.

**Change the indication** — update `config.watchlist` and the drug/sponsor dictionaries in Postgres. Re-run the pipeline. The entire scoring, alert, and narrative system rebuilds automatically.

**Upgrade to ML-based scoring** — the `relevance_score` column in `gold.competitive_landscape` is a plain float. Replace the SQL CASE expression in `build_competitive_landscape` with a model prediction. The rule-based scores serve as a strong, explainable baseline for v1.

**Production hardening** — replace LocalExecutor with CeleryExecutor or KubernetesExecutor, use an external PostgreSQL instance for Airflow metadata, enable the OpenSearch security plugin, rotate credentials via Docker secrets, and add Prometheus metrics scraping from the FastAPI `/metrics` endpoint.

---

## CI/CD

GitHub Actions pipeline defined in `.github/workflows/ci.yml`. Runs on every push to `main`/`develop` and on all pull requests.

| Job | Trigger | What it checks |
|---|---|---|
| **python-lint** | all PRs + pushes | `py_compile` syntax check on all `.py` files + `ruff` lint |
| **dag-validate** | all PRs + pushes | Airflow DAG files parse without import errors |
| **frontend-build** | all PRs + pushes | `tsc --noEmit` type check + `vite build` production bundle |
| **compose-validate** | all PRs + pushes | `docker compose config` validates the full stack definition |
| **api-smoke** | all PRs + pushes | 15 pytest tests against a real Postgres instance (via GH Actions service) |
| **docker-build** | after lint + frontend pass | Builds API, frontend, and Airflow images (no push) |
| **docker-push** | `main` branch only | Pushes tagged images to GitHub Container Registry (ghcr.io) |

**Image tags pushed to GHCR on merge to main:**
```
ghcr.io/<org>/pharma-reg-intel/pharma-api:latest
ghcr.io/<org>/pharma-reg-intel/pharma-api:<git-sha>
ghcr.io/<org>/pharma-reg-intel/pharma-frontend:latest
ghcr.io/<org>/pharma-reg-intel/pharma-airflow:latest
```

The `docker-push` job uses `GITHUB_TOKEN` automatically — no additional secrets needed for GHCR.

---

## License

MIT
