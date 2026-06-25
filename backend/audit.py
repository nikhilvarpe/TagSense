import json
import db


def get_recent_events(account_id=None, run_id=None, limit=200):
    events = db.list_audit_events(account_id=account_id, run_id=run_id, limit=limit)
    for e in events:
        for field in ("missing_tags", "tags_applied"):
            if e.get(field) and isinstance(e[field], str):
                try:
                    e[field] = json.loads(e[field])
                except Exception:
                    e[field] = []
    return events


def get_dashboard_stats(account_id=None):
    return db.get_dashboard_stats(account_id)