"""
db.py — SQLite access layer for TagSense
========================================
Connection management for Docker + SQLite
------------------------------------------
SQLite does NOT support concurrent writes from multiple threads using
the same connection object. Flask's development server is single-threaded
but Gunicorn can spawn multiple worker threads.

Strategy used here:
  • check_same_thread=False   — allows the connection to be used from any
                                thread inside a single worker process.
  • WAL journal mode           — enables one writer + many readers in parallel,
                                dramatically reducing "database is locked" errors.
  • A per-request connection   — every function opens, uses, and closes its own
                                connection so connections are never shared across
                                concurrent requests.
  • Timeout=30                 — if a write lock is held, retry for 30 s before
                                raising an error instead of failing instantly.

This is the correct pattern for a single-container SQLite workload.
If you ever need multiple container replicas, migrate to PostgreSQL.
"""

import sqlite3, os, json, logging
from datetime import datetime, timezone, timedelta
from config import DB_PATH

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


# ── Timezone helper ───────────────────────────────────────────

def to_ist(utc_str):
    """Convert a UTC datetime string (from SQLite) to IST display string."""
    if not utc_str:
        return utc_str
    try:
        dt = datetime.strptime(utc_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        return utc_str


# ── Connection factory ────────────────────────────────────────

def get_conn() -> sqlite3.Connection:
    """
    Open a new SQLite connection for the current request/thread.

    Each caller is responsible for closing the connection.
    Use as a context manager where possible:

        with get_conn() as conn:
            conn.execute(...)
        # conn is auto-committed and closed here
    """
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30,                 # wait up to 30 s on a locked write
        check_same_thread=False,    # safe when each request uses its own conn
    )
    conn.row_factory = sqlite3.Row

    # WAL mode: concurrent reads are never blocked by a write
    conn.execute("PRAGMA journal_mode=WAL")
    # Enforce FK constraints
    conn.execute("PRAGMA foreign_keys=ON")
    # Tune cache for moderate concurrency
    conn.execute("PRAGMA cache_size=-8000")   # ~8 MB page cache

    return conn


# ── Schema init ───────────────────────────────────────────────

def init_db():
    """Create all tables if they don't exist. Called once at startup."""
    conn = get_conn()
    try:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            account_id  TEXT NOT NULL UNIQUE,
            role_arn    TEXT,
            region      TEXT NOT NULL DEFAULT 'all',
            alert_email TEXT,
            enabled     INTEGER NOT NULL DEFAULT 1,
            created_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS tag_policy (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            tag_key       TEXT NOT NULL UNIQUE,
            default_value TEXT NOT NULL DEFAULT '',
            enabled       INTEGER NOT NULL DEFAULT 1,
            created_at    TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS policy_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id      TEXT NOT NULL,
            account_name    TEXT NOT NULL,
            policy_type     TEXT NOT NULL,
            resource_type   TEXT,
            user_filter     TEXT,
            status          TEXT NOT NULL,
            resources_found INTEGER NOT NULL DEFAULT 0,
            output_path     TEXT,
            error_message   TEXT,
            started_at      TEXT NOT NULL DEFAULT (datetime('now')),
            finished_at     TEXT
        );

        CREATE TABLE IF NOT EXISTS audit_events (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id        INTEGER REFERENCES policy_runs(id),
            account_id    TEXT NOT NULL,
            account_name  TEXT NOT NULL,
            policy_type   TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            resource_id   TEXT NOT NULL,
            resource_name TEXT,
            region        TEXT,
            iam_user      TEXT,
            action_taken  TEXT NOT NULL,
            missing_tags  TEXT,
            tags_applied  TEXT,
            raw_resource  TEXT,
            event_time    TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS iam_users (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id   TEXT NOT NULL,
            username     TEXT NOT NULL,
            arn          TEXT,
            created_date TEXT,
            last_synced  TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(account_id, username)
        );
        """)
        conn.commit()
        logger.info(f"[DB] Ready: {DB_PATH}")
    finally:
        conn.close()


# ── Accounts ──────────────────────────────────────────────────

def list_accounts():
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM accounts ORDER BY name").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_account(account_id):
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM accounts WHERE account_id=?", (account_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def upsert_account(name, account_id, role_arn, region, alert_email):
    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO accounts (name, account_id, role_arn, region, alert_email)
            VALUES (?,?,?,?,?)
            ON CONFLICT(account_id) DO UPDATE SET
                name=excluded.name,
                role_arn=excluded.role_arn,
                region=excluded.region,
                alert_email=excluded.alert_email
        """, (name, account_id, role_arn, region, alert_email))
        conn.commit()
    finally:
        conn.close()


def delete_account(account_id):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM accounts WHERE account_id=?", (account_id,))
        conn.commit()
    finally:
        conn.close()


def update_account_region(account_id, region):
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE accounts SET region=? WHERE account_id=?",
            (region, account_id)
        )
        conn.commit()
    finally:
        conn.close()


# ── Tag policy ────────────────────────────────────────────────

def list_tag_policy():
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM tag_policy WHERE enabled=1 ORDER BY tag_key"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def upsert_tag(tag_key, default_value):
    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO tag_policy (tag_key, default_value) VALUES (?,?)
            ON CONFLICT(tag_key) DO UPDATE SET
                default_value=excluded.default_value, enabled=1
        """, (tag_key, default_value))
        conn.commit()
    finally:
        conn.close()


def delete_tag(tag_key):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM tag_policy WHERE tag_key=?", (tag_key,))
        conn.commit()
    finally:
        conn.close()


# ── Policy runs ───────────────────────────────────────────────

def create_run(account_id, account_name, policy_type, resource_type, user_filter):
    conn = get_conn()
    try:
        cur = conn.execute("""
            INSERT INTO policy_runs
                (account_id, account_name, policy_type, resource_type, user_filter, status)
            VALUES (?,?,?,?,?,'running')
        """, (account_id, account_name, policy_type, resource_type, user_filter))
        run_id = cur.lastrowid
        conn.commit()
        return run_id
    finally:
        conn.close()


def finish_run(run_id, status, resources_found=0, output_path=None, error_message=None):
    conn = get_conn()
    try:
        conn.execute("""
            UPDATE policy_runs
            SET status=?, resources_found=?, output_path=?,
                error_message=?, finished_at=datetime('now')
            WHERE id=?
        """, (status, resources_found, output_path, error_message, run_id))
        conn.commit()
    finally:
        conn.close()


def list_runs(account_id=None, limit=100):
    conn = get_conn()
    try:
        if account_id:
            rows = conn.execute(
                "SELECT * FROM policy_runs WHERE account_id=? "
                "ORDER BY started_at DESC LIMIT ?",
                (account_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM policy_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── Audit events ──────────────────────────────────────────────

def log_audit_event(run_id, account_id, account_name, policy_type,
                    resource_type, resource_id, resource_name, region,
                    iam_user, action_taken, missing_tags, tags_applied, raw_resource):
    conn = get_conn()
    try:
        conn.execute("""
            INSERT INTO audit_events
                (run_id, account_id, account_name, policy_type, resource_type,
                 resource_id, resource_name, region, iam_user, action_taken,
                 missing_tags, tags_applied, raw_resource)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            run_id, account_id, account_name, policy_type, resource_type,
            resource_id, resource_name, region, iam_user, action_taken,
            json.dumps(missing_tags)   if missing_tags   else None,
            json.dumps(tags_applied)   if tags_applied   else None,
            json.dumps(raw_resource)[:4000] if raw_resource else None,
        ))
        conn.commit()
    finally:
        conn.close()


def list_audit_events(account_id=None, run_id=None, limit=500):
    conn = get_conn()
    try:
        if run_id:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE run_id=? "
                "ORDER BY event_time DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        elif account_id:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE account_id=? "
                "ORDER BY event_time DESC LIMIT ?",
                (account_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY event_time DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── IAM users ─────────────────────────────────────────────────

def upsert_iam_users(account_id, users):
    conn = get_conn()
    try:
        now = datetime.now(timezone.utc).isoformat()
        for u in users:
            conn.execute("""
                INSERT INTO iam_users (account_id, username, arn, created_date, last_synced)
                VALUES (?,?,?,?,?)
                ON CONFLICT(account_id, username) DO UPDATE SET
                    arn=excluded.arn, last_synced=excluded.last_synced
            """, (account_id, u["username"], u.get("arn"), u.get("created_date"), now))
        conn.commit()
    finally:
        conn.close()


def list_iam_users(account_id):
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM iam_users WHERE account_id=? ORDER BY username",
            (account_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ── Dashboard stats ───────────────────────────────────────────

def get_dashboard_stats(account_id=None):
    conn = get_conn()
    try:
        where  = "WHERE account_id=?" if account_id else ""
        params = (account_id,)        if account_id else ()

        s = conn.execute(f"""
            SELECT
                COUNT(*) as total_events,
                SUM(CASE WHEN action_taken='detected'   THEN 1 ELSE 0 END) as detected,
                SUM(CASE WHEN action_taken='marked'      THEN 1 ELSE 0 END) as marked,
                SUM(CASE WHEN action_taken='auto-tagged' THEN 1 ELSE 0 END) as auto_tagged,
                SUM(CASE WHEN action_taken='cleared'     THEN 1 ELSE 0 END) as cleared
            FROM audit_events {where}
        """, params).fetchone()

        r = conn.execute(f"""
            SELECT
                COUNT(*) as total_runs,
                SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) as successful,
                SUM(CASE WHEN status='error'   THEN 1 ELSE 0 END) as errors
            FROM policy_runs {where}
        """, params).fetchone()

        return {
            "total_events":    s["total_events"]  or 0,
            "detected":        s["detected"]      or 0,
            "marked":          s["marked"]        or 0,
            "auto_tagged":     s["auto_tagged"]   or 0,
            "cleared":         s["cleared"]       or 0,
            "total_runs":      r["total_runs"]    or 0,
            "successful_runs": r["successful"]    or 0,
            "error_runs":      r["errors"]        or 0,
        }
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
