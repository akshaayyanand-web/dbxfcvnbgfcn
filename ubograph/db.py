"""SQLite persistence for cases, the watchlist, and the activity log.

Render's free tier has no managed database and this app has otherwise been
entirely stateless (one request in, one response out) — a single SQLite file
on local disk is the simplest thing that actually works there, and gunicorn's
worker processes share it safely (SQLite handles concurrent access from
multiple processes on its own). The one honest limit: it does NOT survive a
redeploy or the free tier's spin-down-to-zero — the filesystem resets each
time. Fine for a single-user workspace; not a system of record for real
casework without a real, persistent database behind it.
"""
import json
import sqlite3
import time
from pathlib import Path
from typing import Optional

_DB_PATH = Path(__file__).resolve().parent / "data" / "sanctionsplus.db"


def _connect() -> sqlite3.Connection:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    conn = _connect()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            node_id TEXT NOT NULL,
            node_name TEXT,
            payload TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS watchlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            entity_type TEXT NOT NULL DEFAULT 'any',
            nationality TEXT,
            birth_date TEXT,
            last_flags TEXT NOT NULL DEFAULT '[]',
            last_band TEXT,
            last_checked_at REAL,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            at REAL NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS adverse_media_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            query TEXT NOT NULL DEFAULT '',
            classifications TEXT NOT NULL DEFAULT '[]',
            overall_decision TEXT NOT NULL DEFAULT 'unreviewed',
            rationale TEXT NOT NULL DEFAULT '',
            screened_by TEXT NOT NULL DEFAULT '',
            case_ref TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS research_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER,
            subject TEXT NOT NULL,
            query TEXT NOT NULL DEFAULT '{}',
            depth TEXT NOT NULL DEFAULT 'standard',
            status TEXT NOT NULL DEFAULT 'queued',
            result TEXT,
            error TEXT,
            input_name TEXT,
            input_mime TEXT,
            input_blob BLOB,
            created_at REAL NOT NULL,
            claimed_at REAL,
            completed_at REAL
        );
        CREATE TABLE IF NOT EXISTS research_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            decision TEXT NOT NULL,
            reviewer TEXT NOT NULL DEFAULT '',
            decided_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kv (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def log_activity(action: str, detail: str = "") -> None:
    conn = _connect()
    conn.execute("INSERT INTO activity_log (at, action, detail) VALUES (?, ?, ?)",
                 (time.time(), action, detail))
    conn.commit()
    conn.close()


def recent_activity(limit: int = 200) -> list:
    conn = _connect()
    rows = conn.execute(
        "SELECT id, at, action, detail FROM activity_log ORDER BY at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- cases ------------------------------------------------------------

def save_case(name: str, node_id: str, node_name: str, payload: dict, notes: str = "") -> int:
    now = time.time()
    conn = _connect()
    cur = conn.execute(
        "INSERT INTO cases (name, node_id, node_name, payload, notes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, node_id, node_name, json.dumps(payload), notes, now, now),
    )
    conn.commit()
    case_id = cur.lastrowid
    conn.close()
    log_activity("case_saved", f"#{case_id} {name} — {node_name}")
    return case_id


def list_cases() -> list:
    conn = _connect()
    rows = conn.execute(
        "SELECT id, name, node_id, node_name, notes, created_at, updated_at "
        "FROM cases ORDER BY updated_at DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_case(case_id: int) -> Optional[dict]:
    conn = _connect()
    row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    conn.close()
    if not row:
        return None
    case = dict(row)
    case["payload"] = json.loads(case["payload"])
    return case


def update_case_notes(case_id: int, notes: str) -> bool:
    conn = _connect()
    cur = conn.execute(
        "UPDATE cases SET notes = ?, updated_at = ? WHERE id = ?", (notes, time.time(), case_id)
    )
    conn.commit()
    changed = cur.rowcount > 0
    conn.close()
    if changed:
        log_activity("case_updated", f"#{case_id}")
    return changed


def delete_case(case_id: int) -> bool:
    conn = _connect()
    cur = conn.execute("DELETE FROM cases WHERE id = ?", (case_id,))
    conn.commit()
    changed = cur.rowcount > 0
    conn.close()
    if changed:
        log_activity("case_deleted", f"#{case_id}")
    return changed


# --- watchlist ----------------------------------------------------------

def add_watch(name: str, entity_type: str = "any", nationality: str = None,
              birth_date: str = None) -> int:
    conn = _connect()
    cur = conn.execute(
        "INSERT INTO watchlist (name, entity_type, nationality, birth_date, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (name, entity_type, nationality, birth_date, time.time()),
    )
    conn.commit()
    watch_id = cur.lastrowid
    conn.close()
    log_activity("watch_added", name)
    return watch_id


def list_watches() -> list:
    conn = _connect()
    rows = conn.execute("SELECT * FROM watchlist ORDER BY created_at DESC").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["last_flags"] = json.loads(d["last_flags"] or "[]")
        out.append(d)
    return out


def get_watch(watch_id: int) -> Optional[dict]:
    conn = _connect()
    row = conn.execute("SELECT * FROM watchlist WHERE id = ?", (watch_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["last_flags"] = json.loads(d["last_flags"] or "[]")
    return d


def update_watch_result(watch_id: int, flags: list, band: Optional[str]) -> None:
    conn = _connect()
    conn.execute(
        "UPDATE watchlist SET last_flags = ?, last_band = ?, last_checked_at = ? WHERE id = ?",
        (json.dumps(flags), band, time.time(), watch_id),
    )
    conn.commit()
    conn.close()


# --- adverse media reviews ----------------------------------------------

def save_adverse_media_review(name: str, query: str, classifications: list,
                               overall_decision: str, rationale: str = "",
                               screened_by: str = "", case_ref: str = "") -> int:
    """One timestamped record per save — a screener revising their decision
    creates a new row rather than overwriting the old one, so the audit
    trail shows what changed and when, not just the latest state."""
    conn = _connect()
    cur = conn.execute(
        "INSERT INTO adverse_media_reviews "
        "(name, query, classifications, overall_decision, rationale, screened_by, case_ref, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (name, query, json.dumps(classifications), overall_decision, rationale,
         screened_by, case_ref, time.time()),
    )
    conn.commit()
    review_id = cur.lastrowid
    conn.close()
    log_activity("adverse_media_reviewed", f"{name} — {overall_decision}")
    return review_id


def latest_adverse_media_review(name: str) -> Optional[dict]:
    conn = _connect()
    row = conn.execute(
        "SELECT * FROM adverse_media_reviews WHERE name = ? ORDER BY created_at DESC LIMIT 1",
        (name,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["classifications"] = json.loads(d["classifications"] or "[]")
    return d


def list_adverse_media_reviews(name: str) -> list:
    conn = _connect()
    rows = conn.execute(
        "SELECT * FROM adverse_media_reviews WHERE name = ? ORDER BY created_at DESC", (name,)
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["classifications"] = json.loads(d["classifications"] or "[]")
        out.append(d)
    return out


# --- key/value (research settings, worker heartbeat) ----------------------

def kv_get(key: str, default=None):
    conn = _connect()
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    conn.close()
    return json.loads(row["value"]) if row else default


def kv_set(key: str, value) -> None:
    conn = _connect()
    conn.execute("INSERT INTO kv (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    conn.commit()
    conn.close()


# --- research jobs ------------------------------------------------------

JOB_TIMEOUT_SECONDS = 24 * 60 * 60
_JOB_COLUMNS = ("id, case_id, subject, query, depth, status, result, error, input_name, "
                "input_mime, created_at, claimed_at, completed_at")


def _job_row(row) -> dict:
    job = dict(row)
    job["subject"] = json.loads(job["subject"] or "{}")
    job["query"] = json.loads(job["query"] or "{}")
    job["result"] = json.loads(job["result"]) if job.get("result") else None
    job["has_input"] = bool(job.get("input_name"))
    return job


def create_research_job(subject: dict, query: dict, depth: str = "standard",
                        case_id: Optional[int] = None, input_name: str = None,
                        input_mime: str = None, input_blob: bytes = None) -> int:
    conn = _connect()
    cur = conn.execute(
        "INSERT INTO research_jobs (case_id, subject, query, depth, status, input_name, "
        "input_mime, input_blob, created_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?)",
        (case_id, json.dumps(subject), json.dumps(query), depth, input_name, input_mime,
         input_blob, time.time()),
    )
    conn.commit()
    job_id = cur.lastrowid
    conn.close()
    log_activity("research_queued", f"#{job_id} {subject.get('name', '')} ({depth})")
    return job_id


def expire_research_jobs(now: Optional[float] = None) -> int:
    """Fail jobs nobody picked up within 24 hours, and jobs claimed more than
    24 hours ago that never finished, so neither sits in the queue forever."""
    cutoff = (now or time.time()) - JOB_TIMEOUT_SECONDS
    conn = _connect()
    queued = conn.execute(
        "UPDATE research_jobs SET status = 'failed', error = 'Researcher offline', "
        "completed_at = ? WHERE status = 'queued' AND created_at < ?", (time.time(), cutoff)).rowcount
    stuck = conn.execute(
        "UPDATE research_jobs SET status = 'failed', "
        "error = 'Researcher stopped before finishing', completed_at = ? "
        "WHERE status = 'researching' AND claimed_at < ?", (time.time(), cutoff)).rowcount
    conn.commit()
    conn.close()
    return queued + stuck


def list_research_jobs(status: Optional[str] = None, limit: int = 100) -> list:
    expire_research_jobs()
    conn = _connect()
    if status:
        rows = conn.execute(f"SELECT {_JOB_COLUMNS} FROM research_jobs WHERE status = ? "
                            "ORDER BY created_at ASC LIMIT ?", (status, limit)).fetchall()
    else:
        rows = conn.execute(f"SELECT {_JOB_COLUMNS} FROM research_jobs "
                            "ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [_job_row(r) for r in rows]


def get_research_job(job_id: int) -> Optional[dict]:
    expire_research_jobs()
    conn = _connect()
    row = conn.execute(f"SELECT {_JOB_COLUMNS} FROM research_jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    return _job_row(row) if row else None


def get_research_input(job_id: int) -> Optional[dict]:
    conn = _connect()
    row = conn.execute("SELECT input_name, input_mime, input_blob FROM research_jobs WHERE id = ?",
                       (job_id,)).fetchone()
    conn.close()
    if not row or not row["input_name"]:
        return None
    return {"name": row["input_name"], "mime": row["input_mime"], "data": row["input_blob"]}


def claim_research_job(job_id: int) -> bool:
    conn = _connect()
    cur = conn.execute("UPDATE research_jobs SET status = 'researching', claimed_at = ? "
                       "WHERE id = ? AND status = 'queued'", (time.time(), job_id))
    conn.commit()
    claimed = cur.rowcount > 0
    conn.close()
    if claimed:
        log_activity("research_claimed", f"#{job_id}")
    return claimed


def complete_research_job(job_id: int, result: dict) -> bool:
    conn = _connect()
    cur = conn.execute("UPDATE research_jobs SET status = 'completed', result = ?, error = NULL, "
                       "completed_at = ? WHERE id = ? AND status = 'researching'",
                       (json.dumps(result), time.time(), job_id))
    conn.commit()
    done = cur.rowcount > 0
    conn.close()
    if done:
        log_activity("research_completed", f"#{job_id}")
    return done


def fail_research_job(job_id: int, reason: str) -> bool:
    conn = _connect()
    cur = conn.execute("UPDATE research_jobs SET status = 'failed', error = ?, completed_at = ? "
                       "WHERE id = ? AND status IN ('queued', 'researching')",
                       (reason, time.time(), job_id))
    conn.commit()
    failed = cur.rowcount > 0
    conn.close()
    if failed:
        log_activity("research_failed", f"#{job_id}: {reason}")
    return failed


def retry_research_job(job_id: int) -> bool:
    conn = _connect()
    cur = conn.execute("UPDATE research_jobs SET status = 'queued', error = NULL, result = NULL, "
                       "created_at = ?, claimed_at = NULL, completed_at = NULL "
                       "WHERE id = ? AND status = 'failed'", (time.time(), job_id))
    conn.commit()
    retried = cur.rowcount > 0
    conn.close()
    if retried:
        log_activity("research_retried", f"#{job_id}")
    return retried


def save_research_review(job_id: int, item_key: str, decision: str, reviewer: str = "") -> None:
    """A new row per decision, never an overwrite: the trail shows every change."""
    conn = _connect()
    conn.execute("INSERT INTO research_reviews (job_id, item_key, decision, reviewer, decided_at) "
                 "VALUES (?, ?, ?, ?, ?)", (job_id, item_key, decision, reviewer, time.time()))
    conn.commit()
    conn.close()
    log_activity(f"research_finding_{decision}",
                 f"#{job_id} {item_key} by {reviewer or 'unnamed reviewer'}")


def research_reviews(job_id: int) -> dict:
    """Latest decision per item: {item_key: {decision, reviewer, decided_at}}."""
    conn = _connect()
    rows = conn.execute("SELECT item_key, decision, reviewer, decided_at FROM research_reviews "
                        "WHERE job_id = ? ORDER BY decided_at ASC, id ASC", (job_id,)).fetchall()
    conn.close()
    return {r["item_key"]: {"decision": r["decision"], "reviewer": r["reviewer"],
                            "decided_at": r["decided_at"]} for r in rows}


def delete_watch(watch_id: int) -> bool:
    conn = _connect()
    cur = conn.execute("DELETE FROM watchlist WHERE id = ?", (watch_id,))
    conn.commit()
    changed = cur.rowcount > 0
    conn.close()
    if changed:
        log_activity("watch_removed", f"#{watch_id}")
    return changed
