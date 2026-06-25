import os

# ── Path resolution ───────────────────────────────────────────
# In Docker the app root is always /app.
# On bare EC2 it falls back to the old ~/compliance-tool layout.
_IN_DOCKER = os.path.isfile("/.dockerenv")

if _IN_DOCKER:
    PROJECT_ROOT    = "/app"
    CUSTODIAN_VENV  = "/app/custodian/bin/activate"
    OUTPUT_DIR      = "/app/custodian-output"
else:
    BASE_DIR        = os.path.dirname(os.path.abspath(__file__))
    PROJECT_ROOT    = os.path.dirname(BASE_DIR)
    CUSTODIAN_VENV  = os.path.expanduser("~/custodian/bin/activate")
    OUTPUT_DIR      = os.path.expanduser("~/custodian-output")

DB_PATH         = os.path.join(PROJECT_ROOT, "db", "compliance.db")
POLICY_TEMP_DIR = os.path.join(PROJECT_ROOT, "policies", "generated")

# ── Flask ─────────────────────────────────────────────────────
SECRET_KEY = os.environ.get("FLASK_SECRET", "change-me-in-production")
DEBUG      = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
PORT       = int(os.environ.get("PORT", 5000))

# ── SMTP ──────────────────────────────────────────────────────
SMTP_HOST     = os.environ.get("SMTP_HOST",     "smtp.gmail.com")
SMTP_PORT     = int(os.environ.get("SMTP_PORT", 587))
SMTP_USER     = os.environ.get("SMTP_USER",     "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
ALERT_FROM    = os.environ.get("ALERT_FROM",    SMTP_USER)
ALERT_TO      = os.environ.get("ALERT_TO",      "")

# ── AWS ───────────────────────────────────────────────────────
DEFAULT_AWS_REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
STS_SESSION_NAME   = "CloudCustodianComplianceTool"

# ── Resource types monitored by custodian ─────────────────────
AWS_RESOURCE_TYPES = [
    {"resource": "ec2",            "label": "EC2 Instance",        "filters": []},
    {"resource": "s3",             "label": "S3 Bucket",           "filters": []},
    {"resource": "rds",            "label": "RDS Instance",        "filters": []},
    {"resource": "ebs",            "label": "EBS Volume",          "filters": []},
    {"resource": "asg",            "label": "Auto Scaling Group",  "filters": []},
    {"resource": "app-elb",        "label": "ALB / Load Balancer", "filters": []},
    {"resource": "vpc",            "label": "VPC",                 "filters": [{"isDefault": False}]},
    {"resource": "dynamodb-table", "label": "DynamoDB Table",      "filters": []},
    {"resource": "eks",            "label": "EKS Cluster",         "filters": []},
    {"resource": "ecr",            "label": "ECR Repository",      "filters": []},
]
