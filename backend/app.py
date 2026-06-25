import os, sys, logging
from datetime import datetime, timezone
from flask import Flask, render_template, jsonify, request, abort
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.exceptions import NotFound
from werkzeug.serving import run_simple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import SECRET_KEY, DEBUG, PORT
import db, accounts as accts, policy_engine as pe, audit, notifications as notif

app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(__file__), "..", "frontend", "templates"),
    static_folder=os.path.join(os.path.dirname(__file__), "..", "frontend", "static"),
)
app.secret_key = SECRET_KEY
logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger(__name__)
db.init_db()


def ok(data=None, **kw):
    p = {"status": "ok"}
    if data is not None:
        p["data"] = data
    p.update(kw)
    return jsonify(p)

def err(msg, code=400):
    return jsonify({"status": "error", "message": msg}), code

def _get_account(account_id):
    a = db.get_account(account_id)
    if not a:
        abort(404, description=f"Account {account_id} not found")
    return a


@app.route("/")
def index():
    return render_template("index.html",
        accounts   = db.list_accounts(),
        tag_policy = db.list_tag_policy(),
        stats      = audit.get_dashboard_stats(),
        runs       = db.list_runs(limit=20),
    )


# ── Accounts ───────────────────────────────────────────────────────────────

@app.route("/api/accounts", methods=["GET"])
def list_accounts():
    return ok(db.list_accounts())

@app.route("/api/accounts", methods=["POST"])
def add_account():
    b    = request.get_json(force=True) or {}
    name = (b.get("name") or "").strip()
    aid  = (b.get("account_id") or "").strip()
    if not name:
        return err("Account name is required.")
    if not aid or not aid.isdigit() or len(aid) != 12:
        return err("Account ID must be exactly 12 digits.")
    role_arn    = (b.get("role_arn") or "").strip()
    account_type = (b.get("account_type") or "same").strip()
    if account_type == "different" and not role_arn:
        return err("Cross-Account Role ARN is required for a different account.")
    db.upsert_account(
        name, aid,
        role_arn,
        (b.get("region")      or "all").strip(),
        (b.get("alert_email") or "").strip(),
    )
    return ok({"account_id": aid})

@app.route("/api/accounts/<account_id>", methods=["DELETE"])
def remove_account(account_id):
    _get_account(account_id)
    db.delete_account(account_id)
    return ok({"message": "Account removed."})

@app.route("/api/accounts/<account_id>", methods=["PATCH"])
def update_account(account_id):
    _get_account(account_id)
    b      = request.get_json(force=True) or {}
    region = (b.get("region") or "").strip()
    if not region:
        return err("region is required.")
    db.update_account_region(account_id, region)
    return ok({"message": "Region updated."})

@app.route("/api/accounts/<account_id>/validate", methods=["POST"])
def validate_account(account_id):
    return ok(accts.validate_account(_get_account(account_id)))


# ── Tag policy ─────────────────────────────────────────────────────────────

@app.route("/api/tag-policy", methods=["GET"])
def list_tags():
    return ok(db.list_tag_policy())

@app.route("/api/tag-policy", methods=["POST"])
def save_tag():
    b   = request.get_json(force=True) or {}
    key = (b.get("tag_key") or "").strip()
    if not key:
        return err("tag_key is required.")
    db.upsert_tag(key, (b.get("default_value") or "").strip())
    return ok({"message": f"Tag '{key}' saved."})

@app.route("/api/tag-policy/<tag_key>", methods=["DELETE"])
def del_tag(tag_key):
    db.delete_tag(tag_key)
    return ok({"message": f"Tag '{tag_key}' removed."})


# ── Run policies ───────────────────────────────────────────────────────────

@app.route("/api/run", methods=["POST"])
def run_policy():
    b     = request.get_json(force=True) or {}
    aid   = (b.get("account_id")  or "").strip()
    ptype = (b.get("policy_type") or "").strip()
    send  = b.get("send_email", False)

    if not aid:
        return err("account_id is required.")
    if ptype not in ("detect", "mark", "autotag", "clear"):
        return err("policy_type must be: detect | mark | autotag | clear")

    account = _get_account(aid)
    if not db.list_tag_policy():
        return err("No required tags configured. Go to Settings → Tag Policy first.")

    run_id = db.create_run(aid, account["name"], ptype, "all", "all")
    result = pe.run_policy(ptype, account, run_id)

    if not result["success"]:
        db.finish_run(run_id, "error", error_message=result.get("error"))
        return err(result.get("error", "Policy execution failed."))

    db.finish_run(run_id, "success", result["count"], result.get("output_path"))

    email_sent, email_err = False, None
    if send or (ptype == "detect" and result["count"] > 0):
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
        email_sent, email_err = notif.send_compliance_alert(
            account, ptype, ts, result["resources"])

    return ok({
        "run_id":      run_id,
        "count":       result["count"],
        "resources":   result["resources"],
        "email_sent":  email_sent,
        "email_error": email_err,
    })


# ── Audit & runs ───────────────────────────────────────────────────────────

@app.route("/api/audit", methods=["GET"])
def get_audit():
    return ok(audit.get_recent_events(
        account_id = request.args.get("account_id"),
        run_id     = request.args.get("run_id", type=int),
        limit      = request.args.get("limit", 200, type=int),
    ))

@app.route("/api/audit/stats", methods=["GET"])
def get_stats():
    return ok(audit.get_dashboard_stats(request.args.get("account_id")))

@app.route("/api/runs", methods=["GET"])
def get_runs():
    return ok(db.list_runs(
        account_id = request.args.get("account_id"),
        limit      = request.args.get("limit", 100, type=int),
    ))


# ── Manual alert ───────────────────────────────────────────────────────────

@app.route("/api/send-alert", methods=["POST"])
def send_alert():
    b   = request.get_json(force=True) or {}
    aid = b.get("account_id")
    if not aid:
        return err("account_id is required.")
    account   = _get_account(aid)
    events    = audit.get_recent_events(account_id=aid, limit=500)
    resources = [
        {"resource_type": e["resource_type"],
         "resource_name": e["resource_name"] or e["resource_id"],
         "region":        e["region"],
         "missing_tags":  e["missing_tags"] or []}
        for e in events if e["action_taken"] in ("detected", "marked")
    ]
    if not resources:
        return ok({"sent": False, "message": "No non-compliant resources to report."})
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    success, error = notif.send_compliance_alert(
        account, "manual", ts, resources, b.get("recipient"))
    if success:
        return ok({"sent": True, "count": len(resources)})
    return err(f"Email failed: {error}")


@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200


@app.errorhandler(404)
def not_found(e):
    return jsonify({"status": "error", "message": str(e)}), 404

@app.errorhandler(500)
def server_error(e):
    return jsonify({"status": "error", "message": "Internal server error"}), 500


application = DispatcherMiddleware(NotFound(), {"/tagsense": app})

if __name__ == "__main__":
    run_simple("0.0.0.0", PORT, application, use_reloader=DEBUG, use_debugger=DEBUG)