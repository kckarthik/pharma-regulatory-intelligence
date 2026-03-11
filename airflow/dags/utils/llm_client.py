"""Ollama REST client for Qwen 2.5 1.5B inference."""
import os
import json
import logging
import requests
import time

OLLAMA_URL = "http://{host}:{port}/api/generate"

logger = logging.getLogger(__name__)


def _get_url():
    host = os.getenv("OLLAMA_HOST", "ollama")
    port = os.getenv("OLLAMA_PORT", "11434")
    return OLLAMA_URL.format(host=host, port=port)


def _get_model():
    return os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")


def generate(prompt: str, temperature: float = 0.1, max_retries: int = 3) -> str:
    """
    Call Ollama generate endpoint.

    Args:
        prompt: the full prompt string
        temperature: lower = more deterministic
        max_retries: retry count on failure

    Returns:
        Generated text string
    """
    payload = {
        "model": _get_model(),
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": temperature,
            "num_ctx": 4096,
        },
    }

    for attempt in range(max_retries):
        try:
            resp = requests.post(_get_url(), json=payload, timeout=120)
            resp.raise_for_status()
            return resp.json().get("response", "")
        except requests.RequestException as e:
            logger.warning(f"Ollama request failed (attempt {attempt + 1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)

    logger.error("Ollama request failed after all retries")
    return ""


# ──────────────────────────────────────────────
# SILVER: Eligibility criteria extraction (rule-based)
# ──────────────────────────────────────────────

import re

_CATEGORY_PATTERNS = [
    ("AGE",            re.compile(r'\b(?:age[ds]?|year[s]?[\s-]?old|adults?|pediatric|geriatric|elderly|adolescent)\b', re.I)),
    ("BMI",            re.compile(r'\bbmi\b', re.I)),
    ("DIAGNOSIS",      re.compile(r'\b(?:diagnos|confirmed|documented|histolog|biopsy|nash|fibrosis|cirrhosis|diabetes|steatohepatitis|nafld|mafld|mash|steatosis)\b', re.I)),
    ("LAB_VALUE",      re.compile(r'\b(?:hba1c|alt|ast|platelet|albumin|bilirubin|creatinine|egfr|hemoglobin|hgb|wbc|neutrophil|glucose|ldl|hdl|triglyceride|alp|ggt|inr|[\d]+\s*(?:g/dl|mg/dl|mmol|iu/l|u/l|x10|%))\b', re.I)),
    ("PRIOR_THERAPY",  re.compile(r'\b(?:prior|previous|history of (?:treatment|therapy)|treated with|washout|naive|experienced|refractory|resistant|prior use)\b', re.I)),
    ("COMORBIDITY",    re.compile(r'\b(?:hypertension|cardiac|cardiovascular|renal|hepatic|liver disease|cancer|malignancy|hiv|autoimmune|inflammatory|thyroid|obesity|heart failure|stroke)\b', re.I)),
    ("ORGAN_FUNCTION", re.compile(r'\b(?:organ function|hepatic function|renal function|cardiac function|creatinine clearance|child[\s-]?pugh|meld score|egfr)\b', re.I)),
    ("PREGNANCY",      re.compile(r'\b(?:pregnant|pregnancy|lactating|breastfeeding|contraception|fertile|nursing)\b', re.I)),
]

_INC_PATTERN = re.compile(r'inclusion\s+criteria[\s:]*', re.I)
_EXC_PATTERN = re.compile(r'exclusion\s+criteria[\s:]*', re.I)
_ITEM_SPLIT  = re.compile(r'(?:\r?\n|\r|;|\d+\.\s+|\s*[-•*]\s+)+')


def _categorize(text: str) -> str:
    for category, pattern in _CATEGORY_PATTERNS:
        if pattern.search(text):
            return category
    return "OTHER"


def _parse_section(text: str, criterion_type: str, cap: int = 30) -> list:
    criteria = []
    for item in _ITEM_SPLIT.split(text):
        item = item.strip()
        if len(item) < 10:
            continue
        criteria.append({
            "type": criterion_type,
            "category": _categorize(item),
            "value": item[:200],
            "text": item[:500],
        })
        if len(criteria) >= cap:
            break
    return criteria


def extract_eligibility(eligibility_text: str) -> list:
    """
    Rule-based extraction of structured eligibility criteria from free text.
    Splits on Inclusion/Exclusion headers, then tokenises by newline/bullets.
    Returns list of dicts with keys: type, category, value, text.
    """
    if not eligibility_text or len(eligibility_text.strip()) < 20:
        return []

    text = eligibility_text[:5000]
    inc_m = _INC_PATTERN.search(text)
    exc_m = _EXC_PATTERN.search(text)

    if inc_m and exc_m:
        if inc_m.start() < exc_m.start():
            inc_text = text[inc_m.end():exc_m.start()]
            exc_text = text[exc_m.end():]
        else:
            exc_text = text[exc_m.end():inc_m.start()]
            inc_text = text[inc_m.end():]
    elif inc_m:
        inc_text, exc_text = text[inc_m.end():], ""
    elif exc_m:
        inc_text, exc_text = "", text[exc_m.end():]
    else:
        inc_text, exc_text = text, ""

    criteria = []
    if inc_text:
        criteria.extend(_parse_section(inc_text, "INCLUSION"))
    if exc_text:
        criteria.extend(_parse_section(exc_text, "EXCLUSION"))
    return criteria


# ──────────────────────────────────────────────
# GOLD: Alert narrative generation
# ──────────────────────────────────────────────

NARRATIVE_PROMPT = """You are a pharmaceutical regulatory intelligence analyst. Write a brief 3-sentence alert.

Sentence 1: State what changed.
Sentence 2: Why it matters competitively.
Sentence 3: Potential impact on timelines.

Facts:
- Trial: {nct_id} — {brief_title}
- Sponsor: {sponsor}
- Phase: {phase}
- Change: {change_type} — {field_changed} changed from "{old_value}" to "{new_value}"
- Primary endpoint: {primary_endpoint}
- Enrollment: {enrollment}
- Est. completion: {est_completion}

Write exactly 3 concise sentences:"""


def generate_alert_narrative(context: dict) -> str:
    """
    Generate a narrative summary for a change alert.

    Args:
        context: dict with keys matching the NARRATIVE_PROMPT placeholders

    Returns:
        Narrative string or empty string on failure
    """
    # Fill defaults for missing keys
    defaults = {
        "nct_id": "Unknown",
        "brief_title": "Unknown trial",
        "sponsor": "Unknown sponsor",
        "phase": "Unknown",
        "change_type": "UNKNOWN",
        "field_changed": "",
        "old_value": "",
        "new_value": "",
        "primary_endpoint": "Not specified",
        "enrollment": "Not specified",
        "est_completion": "Not specified",
    }
    filled = {**defaults, **context}
    prompt = NARRATIVE_PROMPT.format(**filled)

    narrative = generate(prompt, temperature=0.3)

    # Basic validation — should have at least 2 sentences
    if narrative and narrative.count(".") >= 2:
        return narrative.strip()

    logger.warning(f"Narrative too short or empty for {filled['nct_id']}")
    return narrative.strip() if narrative else ""


# ──────────────────────────────────────────────
# STREAMLIT: Q&A over Gold data
# ──────────────────────────────────────────────

QA_PROMPT = """You are a pharmaceutical regulatory intelligence assistant. Answer the question using ONLY the provided data. If the data doesn't contain the answer, say so.

Data:
{context}

Question: {question}

Answer concisely:"""


def answer_question(question: str, context: str) -> str:
    """Answer a question grounded in provided context data."""
    prompt = QA_PROMPT.format(context=context[:3000], question=question)
    return generate(prompt, temperature=0.2)
