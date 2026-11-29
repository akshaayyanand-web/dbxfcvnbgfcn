"""Claude research worker: settings, result validation, and merging a
completed research job into a search.

A Claude Code session (see CLAUDE.md and worker.py) claims queued jobs,
researches the subject on the open web and posts back one JSON result. This
module checks that result and folds it into the same EntityStore every other
source feeds, so the graph, detectors, score, briefing and documents stay one
result.

What may change the score, and when:
  - Entities and relationships merge straight away, through the normal
    resolver (similar-looking records are linked, never merged on a guess).
    Their own risk_flags are ignored.
  - Sanctions hits, PEP status and adverse media are claims about a real
    person. They wait as pending until a human confirms each one; only then
    do they set flags or reach a detector. Dismissed items never do.
Claude adds evidence; the deterministic detectors still produce the score.
"""
import re
import time
from typing import Dict, List, Optional, Tuple

import db
from resolve import EntityStore
from schema import (
    ADDRESS, COMPANY, DIRECTS, LINKED_TO, OWNS, PERSON, REGISTERED_AT,
    SHAREHOLDER_OF, Edge, Node,
)

SOURCE_TAG = "claude_research"
ONLINE_WINDOW_SECONDS = 120

SOURCE_OPTIONS = [
    ("opensanctions", "OpenSanctions entity pages"),
    ("ofac", "OFAC SDN search"),
    ("un", "UN Security Council consolidated list"),
    ("eu", "EU financial sanctions"),
    ("uk_ofsi", "UK OFSI consolidated list"),
    ("uae_local", "UAE Local Terrorist List"),
    ("fatf", "FATF grey and black lists"),
    ("opencorporates", "OpenCorporates"),
    ("companies_house", "UK Companies House"),
    ("uae_free_zones", "UAE free-zone registers"),
    ("news", "News and adverse media"),
]
DEFAULT_SETTINGS = {
    "depth": "standard",
    "sources": [key for key, _ in SOURCE_OPTIONS],
    "languages": ["English", "Arabic"],
    "max_sources": 40,
    "news_years": 10,
}
DEPTHS = ("standard", "enhanced")
LEGAL_STATUSES = ("allegation", "investigation", "charge", "conviction", "acquittal", "settled")
CONFIDENCE_WORDS = ("high", "medium", "low", "possible, needs human review")
ENTITY_TYPES = (PERSON, COMPANY, ADDRESS)
RELATIONSHIP_TYPES = (OWNS, DIRECTS, SHAREHOLDER_OF, REGISTERED_AT, LINKED_TO)
DECISIONS = ("confirmed", "dismissed")
MAX_QUOTE_WORDS = 25
MAX_SUMMARY_WORDS = 120

RULES = [
    "Every finding is a lead for a human reviewer, never a verdict; allegations "
    "are kept separate from convictions.",
    "Every claim cites a URL the researcher opened during this job; nothing is "
    "invented, and pages that would not load are listed as limitations.",
    "Uncertain identity is reported as \"possible match, needs review\", never as a match.",
    "SAR/STR drafts are never filed by the app or by the researcher.",
    "Only data needed for AML/CFT screening is collected (UAE PDPL and GDPR purpose limitation).",
]


# --- settings, token, heartbeat ------------------------------------------

def get_settings() -> dict:
    saved = db.kv_get("research_settings", {}) or {}
    return {**DEFAULT_SETTINGS, **saved}


def clean_settings(body: dict) -> Tuple[Optional[dict], Optional[str]]:
    settings = get_settings()
    if "depth" in body:
        if body["depth"] not in DEPTHS:
            return None, "depth must be standard or enhanced"
        settings["depth"] = body["depth"]
    if "sources" in body:
        allowed = {key for key, _ in SOURCE_OPTIONS}
        sources = [s for s in body["sources"] or [] if s in allowed]
        settings["sources"] = sources
    if "languages" in body:
        settings["languages"] = [str(l).strip() for l in body["languages"] or [] if str(l).strip()][:10]
    for key, low, high in (("max_sources", 5, 200), ("news_years", 1, 30)):
        if key in body:
            try:
                value = int(body[key])
            except (TypeError, ValueError):
                return None, f"{key} must be a whole number"
            if not low <= value <= high:
                return None, f"{key} must be between {low} and {high}"
            settings[key] = value
    return settings, None


def touch_worker() -> None:
    db.kv_set("worker_last_seen", time.time())


def worker_status(token_configured: bool) -> dict:
    last_seen = db.kv_get("worker_last_seen")
    online = bool(token_configured and last_seen and time.time() - last_seen <= ONLINE_WINDOW_SECONDS)
    return {"online": online, "last_seen": last_seen, "enabled": token_configured}


# --- result validation ---------------------------------------------------

def _words(text) -> int:
    return len(str(text or "").split())


def _is_url(value) -> bool:
    return isinstance(value, str) and bool(re.match(r"^https?://\S+$", value.strip()))


def _confidence_ok(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0 <= value <= 1
    return isinstance(value, str) and value.strip().lower() in CONFIDENCE_WORDS


def validate_result(result) -> List[str]:
    """Every problem with a research result, in plain words; empty when valid."""
    errors: List[str] = []
    if not isinstance(result, dict):
        return ["the result must be one JSON object"]

    list_keys = ("sanctions_hits", "entities", "relationships", "adverse_media",
                 "other_findings", "sources", "research_log", "limitations")
    for key in ("subject_resolution", "pep", "summary", *list_keys):
        if key not in result:
            errors.append(f"missing key: {key}")
    for key in list_keys:
        if key in result and not isinstance(result[key], list):
            errors.append(f"{key} must be a list")
    if errors:
        return errors

    cited: List[Tuple[str, str]] = []

    def need(obj, where, *fields):
        for f in fields:
            if obj.get(f) in (None, ""):
                errors.append(f"{where}: missing {f}")

    def url_at(obj, where, field="url"):
        value = obj.get(field)
        if not _is_url(value):
            errors.append(f"{where}: {field} must be an http(s) URL")
        else:
            cited.append((where, value.strip()))

    resolution = result["subject_resolution"]
    if not isinstance(resolution, dict):
        errors.append("subject_resolution must be an object")
    else:
        if "matched_identity" not in resolution:
            errors.append("subject_resolution: missing matched_identity (use null for no match)")
        if not _confidence_ok(resolution.get("confidence")):
            errors.append("subject_resolution: confidence must be 0-1 or one of " + ", ".join(CONFIDENCE_WORDS))
        namesakes = resolution.get("namesakes_excluded")
        if not isinstance(namesakes, list):
            errors.append("subject_resolution: namesakes_excluded must be a list")
        else:
            for i, n in enumerate(namesakes):
                if not isinstance(n, dict) or not n.get("name") or not n.get("reason"):
                    errors.append(f"namesakes_excluded[{i}]: needs name and reason")

    for i, hit in enumerate(result["sanctions_hits"]):
        where = f"sanctions_hits[{i}]"
        if not isinstance(hit, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(hit, where, "list", "entry_name", "programme")
        url_at(hit, where)
        if not _confidence_ok(hit.get("match_confidence")):
            errors.append(f"{where}: match_confidence must be 0-1 or one of " + ", ".join(CONFIDENCE_WORDS))

    pep = result["pep"]
    if not isinstance(pep, dict) or not isinstance(pep.get("is_pep"), bool):
        errors.append("pep: needs is_pep true/false")
    else:
        for key in ("positions", "relatives_close_associates"):
            if not isinstance(pep.get(key), list):
                errors.append(f"pep: {key} must be a list")
        for i, pos in enumerate(pep.get("positions") or []):
            where = f"pep.positions[{i}]"
            if not isinstance(pos, dict):
                errors.append(f"{where}: must be an object")
                continue
            need(pos, where, "title")
            url_at(pos, where)
        for i, rel in enumerate(pep.get("relatives_close_associates") or []):
            where = f"pep.relatives_close_associates[{i}]"
            if not isinstance(rel, dict):
                errors.append(f"{where}: must be an object")
                continue
            need(rel, where, "name", "relationship")
            url_at(rel, where)
        if pep.get("is_pep") and not pep.get("positions"):
            errors.append("pep: is_pep is true but no positions are listed")

    entity_ids = set()
    subjects = 0
    for i, ent in enumerate(result["entities"]):
        where = f"entities[{i}]"
        if not isinstance(ent, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(ent, where, "id", "name")
        if ent.get("type") not in ENTITY_TYPES:
            errors.append(f"{where}: type must be one of {', '.join(ENTITY_TYPES)}")
        if ent.get("source") != SOURCE_TAG:
            errors.append(f'{where}: source must be "{SOURCE_TAG}"')
        url_at(ent, where, "source_url")
        if ent.get("id") in entity_ids:
            errors.append(f"{where}: duplicate id {ent.get('id')}")
        entity_ids.add(ent.get("id"))
        subjects += 1 if ent.get("is_subject") else 0
    if subjects > 1:
        errors.append("entities: at most one entity can have is_subject true")

    for i, rel in enumerate(result["relationships"]):
        where = f"relationships[{i}]"
        if not isinstance(rel, dict):
            errors.append(f"{where}: must be an object")
            continue
        for end in ("source", "target"):
            if rel.get(end) not in entity_ids:
                errors.append(f"{where}: {end} must be the id of an entity in entities[]")
        if rel.get("type") not in RELATIONSHIP_TYPES:
            errors.append(f"{where}: type must be one of {', '.join(RELATIONSHIP_TYPES)}")
        # On an edge "source" is the from-entity, so provenance goes in the
        # Edge shape's own "origin" field instead.
        if rel.get("origin") != SOURCE_TAG:
            errors.append(f'{where}: origin must be "{SOURCE_TAG}"')
        url_at(rel, where, "source_url")

    for i, item in enumerate(result["adverse_media"]):
        where = f"adverse_media[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(item, where, "category", "outlet", "quote", "date", "severity")
        url_at(item, where)
        if item.get("legal_status") not in LEGAL_STATUSES:
            errors.append(f"{where}: legal_status must be one of {', '.join(LEGAL_STATUSES)}")
        if _words(item.get("quote")) > MAX_QUOTE_WORDS:
            errors.append(f"{where}: quote is longer than {MAX_QUOTE_WORDS} words")
        if not _confidence_ok(item.get("match_confidence")):
            errors.append(f"{where}: match_confidence must be 0-1 or one of " + ", ".join(CONFIDENCE_WORDS))

    for i, item in enumerate(result["other_findings"]):
        where = f"other_findings[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(item, where, "title", "detail")
        url_at(item, where)

    opened = set()
    for i, src in enumerate(result["sources"]):
        where = f"sources[{i}]"
        if not isinstance(src, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(src, where, "title", "accessed_at")
        if _is_url(src.get("url")):
            opened.add(src["url"].strip())
        else:
            errors.append(f"{where}: url must be an http(s) URL")
    for where, url in cited:
        if url not in opened:
            errors.append(f"{where}: cites {url}, which is not in sources[] (cite only pages you opened)")

    if not result["research_log"]:
        errors.append("research_log is empty: log every query you ran")
    if not isinstance(result["summary"], str) or not result["summary"].strip():
        errors.append("summary must be non-empty text")
    elif _words(result["summary"]) > MAX_SUMMARY_WORDS:
        errors.append(f"summary is longer than {MAX_SUMMARY_WORDS} words")
    return errors


# --- reviewable findings -------------------------------------------------

def review_items(result: dict) -> List[dict]:
    """Every claim a human must confirm or dismiss, each with a stable key."""
    items = []
    for i, hit in enumerate(result.get("sanctions_hits") or []):
        items.append({
            "key": f"sanctions:{i}", "kind": "sanctions",
            "title": f"Sanctions: {hit.get('entry_name')} on {hit.get('list')}",
            "detail": f"Programme {hit.get('programme')}"
                      + (f", listed {hit['listed_on']}" if hit.get("listed_on") else "")
                      + f". Match confidence: {hit.get('match_confidence')}.",
            "url": hit.get("url"), "severity": "high",
        })
    pep = result.get("pep") or {}
    if pep.get("is_pep"):
        positions = "; ".join(
            f"{p.get('title')}" + (f", {p['organisation']}" if p.get("organisation") else "")
            + (f" ({p.get('from') or '?'}–{p.get('to') or 'present'})" if p.get("from") or p.get("to") else "")
            for p in pep.get("positions") or [])
        items.append({
            "key": "pep", "kind": "pep", "title": "Politically exposed person",
            "detail": positions, "url": (pep.get("positions") or [{}])[0].get("url"),
            "severity": "medium",
        })
    from graph import LEGAL_STATUS_LABEL, adverse_media_severity
    for i, item in enumerate(result.get("adverse_media") or []):
        items.append({
            "key": f"adverse:{i}", "kind": "adverse_media",
            "title": f"{item.get('category')}: {LEGAL_STATUS_LABEL.get(item.get('legal_status'), item.get('legal_status'))}",
            "detail": f"{item.get('outlet')}, {item.get('date')}: “{item.get('quote')}”",
            "url": item.get("url"), "date": item.get("date"),
            "legal_status": item.get("legal_status"),
            "severity": adverse_media_severity(item),
        })
    for i, item in enumerate(result.get("other_findings") or []):
        items.append({
            "key": f"other:{i}", "kind": "other", "title": item.get("title"),
            "detail": item.get("detail"), "url": item.get("url"), "severity": None,
        })
    return items


def is_review_key(result: dict, key: str) -> bool:
    return any(item["key"] == key for item in review_items(result))


def _confirmed(reviews: dict, key: str) -> Optional[dict]:
    review = reviews.get(key)
    return review if review and review["decision"] == "confirmed" else None


# --- merging into a search -----------------------------------------------

def _node_from_entity(job_id: int, ent: dict) -> Node:
    node = Node(
        id=f"research:{job_id}:{ent['id']}",
        type=ent.get("type") or PERSON,
        name=str(ent.get("name") or "").strip(),
        country=ent.get("country") or ent.get("nationality"),
        birth_date=str(ent["birth_date"]) if ent.get("birth_date") else None,
        reg_number=ent.get("reg_number"),
        jurisdiction=ent.get("jurisdiction"),
        status=ent.get("status"),
    )
    node.sources.add(SOURCE_TAG)
    node.aliases |= {a for a in ent.get("aliases") or [] if a}
    if ent.get("source_url"):
        node.source_urls.append(ent["source_url"])
    node.notes.append(f"Added by Claude research (job #{job_id}).")
    return node


def _subject_node(job: dict) -> Node:
    subject = job.get("subject") or {}
    entity_type = subject.get("type") if subject.get("type") in (PERSON, COMPANY) else PERSON
    node = Node(
        id=f"research:{job['id']}:subject", type=entity_type, name=subject.get("name") or "Subject",
        country=subject.get("nationality") or subject.get("country"),
        birth_date=str(subject["birth_date"]) if subject.get("birth_date") else None,
        reg_number=(subject.get("identifiers") or {}).get("registration_number")
        if isinstance(subject.get("identifiers"), dict) else None,
    )
    node.sources.add(SOURCE_TAG)
    node.notes.append(f"Subject of Claude research job #{job['id']}.")
    return node


def apply_to_store(store: EntityStore, roots: List[str], job: dict,
                   reviews: Dict[str, dict]) -> Tuple[List[str], Optional[str]]:
    """Fold a completed job into the store. Returns (roots, subject node id)."""
    result = job.get("result") or {}
    job_id = job["id"]
    mapping: Dict[str, str] = {}
    subject_id: Optional[str] = None

    for ent in result.get("entities") or []:
        canonical = store.add_node(_node_from_entity(job_id, ent))
        mapping[ent["id"]] = canonical
        if ent.get("is_subject"):
            subject_id = canonical

    for rel in result.get("relationships") or []:
        source, target = mapping.get(rel.get("source")), mapping.get(rel.get("target"))
        if not source or not target:
            continue
        share = rel.get("share_pct")
        store.add_edge(Edge(
            source=source, target=target, type=rel["type"],
            share_pct=float(share) if isinstance(share, (int, float)) else None,
            role=rel.get("role"), origin=SOURCE_TAG,
            start_date=rel.get("start_date"), end_date=rel.get("end_date"),
            source_url=rel.get("source_url"),
        ))

    items = review_items(result)
    needs_subject = any(_confirmed(reviews, item["key"]) for item in items if item["kind"] != "other")
    if subject_id is None and needs_subject:
        subject_id = store.add_node(_subject_node(job))
    subject_id = store.canonical(subject_id)

    if subject_id and subject_id in store.nodes:
        subject = store.nodes[subject_id]
        for i, hit in enumerate(result.get("sanctions_hits") or []):
            review = _confirmed(reviews, f"sanctions:{i}")
            if review:
                subject.risk_flags.add("sanctioned")
                subject.notes.append(
                    f"Sanctions: {hit['entry_name']} on {hit['list']} ({hit['programme']}). "
                    f"Confirmed by {review['reviewer'] or 'a reviewer'} from Claude research.")
                if hit["url"] not in subject.source_urls:
                    subject.source_urls.append(hit["url"])
        pep = result.get("pep") or {}
        review = _confirmed(reviews, "pep")
        if pep.get("is_pep") and review:
            subject.risk_flags.add("pep")
            subject.notes.append(
                "PEP (confirmed by " + (review["reviewer"] or "a reviewer") + "): "
                + "; ".join(p.get("title", "") for p in pep.get("positions") or []))
        for i, item in enumerate(result.get("adverse_media") or []):
            review = _confirmed(reviews, f"adverse:{i}")
            if review:
                subject.adverse_media.append({
                    **{k: item.get(k) for k in ("category", "severity", "date", "outlet", "url",
                                                "quote", "match_confidence", "legal_status")},
                    "confirmed_by": review["reviewer"], "job_id": job_id,
                })
        if subject_id not in roots:
            roots = roots + [subject_id]
    return roots, subject_id


def payload_summary(job: dict, reviews: Dict[str, dict], subject_id: Optional[str]) -> dict:
    """What the browser, report and documents see of the research."""
    result = job.get("result") or {}
    items = review_items(result)
    for item in items:
        item["review"] = reviews.get(item["key"])
    timeline = sorted((i for i in items if i["kind"] == "adverse_media"),
                      key=lambda i: str(i.get("date") or ""), reverse=True)
    return {
        "job_id": job["id"],
        "status": job["status"],
        "depth": job.get("depth"),
        "completed_at": job.get("completed_at"),
        "subject_id": subject_id,
        "subject_resolution": result.get("subject_resolution"),
        "summary": result.get("summary"),
        "limitations": result.get("limitations") or [],
        "research_log": result.get("research_log") or [],
        "sources": result.get("sources") or [],
        "pep": result.get("pep"),
        "items": items,
        "adverse_timeline": timeline,
        "entity_count": len(result.get("entities") or []),
        "relationship_count": len(result.get("relationships") or []),
        "rules": RULES,
    }
