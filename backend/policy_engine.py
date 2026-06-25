import os, json, yaml, logging, subprocess
from datetime import datetime, timezone
from config import POLICY_TEMP_DIR, OUTPUT_DIR, CUSTODIAN_VENV, AWS_RESOURCE_TYPES, DEFAULT_AWS_REGION
import db

logger = logging.getLogger(__name__)
os.makedirs(POLICY_TEMP_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

_LABEL_MAP = {r["resource"]: r["label"] for r in AWS_RESOURCE_TYPES}


# ── Filter helpers ─────────────────────────────────────────────────────────

def _absent(key):
    lower = key.lower()
    upper = key
    if lower == upper:
        return {"and": [{f"tag:{upper}": "absent"}]}
    return {"and": [
        {f"tag:{upper}": "absent"},
        {f"tag:{lower}": "absent"},
    ]}

def _present(key):
    lower = key.lower()
    upper = key
    if lower == upper:
        return {f"tag:{upper}": "present"}
    return {"or": [
        {f"tag:{upper}": "present"},
        {f"tag:{lower}": "present"},
    ]}

def _missing_any_filter(required_tags):
    return {"or": [_absent(t["tag_key"]) for t in required_tags]}

def _exclude_aws_service_roles():
    return {
        "not": [{
            "type": "value",
            "key":  "RoleName",
            "value": "^AWSServiceRole",
            "op":   "regex",
        }]
    }


# ── Policy builders ────────────────────────────────────────────────────────

def build_detect_policy(required_tags):
    policies = []
    for rt in AWS_RESOURCE_TYPES:
        filters = list(rt.get("filters", []))
        if rt["resource"] == "iam-role":
            filters.append(_exclude_aws_service_roles())
        filters.append(_missing_any_filter(required_tags))
        policies.append({
            "name":     f"detect-missing-tags-{rt['resource'].replace('-', '')}",
            "resource": rt["resource"],
            "filters":  filters,
        })
    return policies


def build_mark_policy(required_tags):
    policies = []
    tag_keys = [t["tag_key"] for t in required_tags]
    for rt in AWS_RESOURCE_TYPES:
        res  = rt["resource"]
        safe = res.replace("-", "")
        for tk in tag_keys:
            safe_tk = tk.lower().replace(" ", "-").replace("_", "-")
            others  = [t for t in tag_keys if t != tk]
            filters = list(rt.get("filters", []))
            if res == "iam-role":
                filters.append(_exclude_aws_service_roles())
            filters.append(_absent(tk))
            if others:
                filters.append({"or": [_present(o) for o in others]})
            policies.append({
                "name":     f"mark-nc-{safe}-missing-{safe_tk}",
                "resource": res,
                "filters":  filters,
                "actions": [{"type": "tag", "tags": {
                    "compliance-status": "NON_COMPLIANT",
                    "compliance-reason": f"{tk}-tag-absent",
                }}],
            })
        if len(tag_keys) > 1:
            filters = list(rt.get("filters", []))
            if res == "iam-role":
                filters.append(_exclude_aws_service_roles())
            for tk in tag_keys:
                filters.append(_absent(tk))
            reason = "-and-".join(k.lower() for k in tag_keys) + "-tags-absent"
            policies.append({
                "name":     f"mark-nc-{safe}-missing-all",
                "resource": res,
                "filters":  filters,
                "actions": [{"type": "tag", "tags": {
                    "compliance-status": "NON_COMPLIANT",
                    "compliance-reason": reason,
                }}],
            })
        cf = list(rt.get("filters", []))
        if res == "iam-role":
            cf.append(_exclude_aws_service_roles())
        for tk in tag_keys:
            cf.append(_present(tk))
        cf.append({"tag:compliance-status": "NON_COMPLIANT"})
        policies.append({
            "name":     f"clear-compliant-{safe}",
            "resource": res,
            "filters":  cf,
            "actions": [{"type": "remove-tag",
                         "tags": ["compliance-status", "compliance-reason"]}],
        })
    return policies


def build_autotag_policy(required_tags):
    default_tags = {t["tag_key"]: t["default_value"] for t in required_tags}
    policies = []
    for rt in AWS_RESOURCE_TYPES:
        filters = list(rt.get("filters", []))
        if rt["resource"] == "iam-role":
            filters.append(_exclude_aws_service_roles())
        filters.append(_missing_any_filter(required_tags))
        policies.append({
            "name":     f"autotag-{rt['resource'].replace('-', '')}",
            "resource": rt["resource"],
            "filters":  filters,
            "actions": [{"type": "tag", "tags": default_tags}],
        })
    return policies


def build_clear_policy(required_tags):
    policies = []
    for rt in AWS_RESOURCE_TYPES:
        res  = rt["resource"]
        safe = res.replace("-", "")
        filters = list(rt.get("filters", []))
        if res == "iam-role":
            filters.append(_exclude_aws_service_roles())
        for t in required_tags:
            filters.append(_present(t["tag_key"]))
        filters.append({"tag:compliance-status": "NON_COMPLIANT"})
        policies.append({
            "name":     f"clear-compliance-tags-{safe}",
            "resource": res,
            "filters":  filters,
            "actions": [{"type": "remove-tag",
                         "tags": ["compliance-status", "compliance-reason"]}],
        })
    return policies


# ── YAML write ─────────────────────────────────────────────────────────────

def write_policy_file(policy_type, account_id, policies):
    slug = f"{account_id}_{policy_type}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    path = os.path.join(POLICY_TEMP_DIR, f"{slug}.yml")
    with open(path, "w") as f:
        yaml.dump({"policies": policies}, f,
                  default_flow_style=False, sort_keys=False, allow_unicode=True)
    return path


# ── Resource helpers ───────────────────────────────────────────────────────

def _extract_id(r):
    for k in ["InstanceId", "BucketName", "FunctionName", "DBInstanceIdentifier",
              "VolumeId", "GroupId", "VpcId", "TableName", "RoleName",
              "ClusterName", "RepositoryName", "logGroupName", "Name", "name", "id"]:
        if r.get(k):
            return str(r[k])
    arn = r.get("TopicArn") or r.get("QueueArn") or r.get("Arn") or ""
    return arn.split(":")[-1] if arn else "unknown"

def _extract_region(r):
    if isinstance(r.get("Placement"), dict):
        az = r["Placement"].get("AvailabilityZone", "")
        if az:
            return az
    for k in ("AvailabilityZone", "Region", "region"):
        if r.get(k):
            return r[k]
    for v in r.values():
        if isinstance(v, str) and v.startswith("arn:aws:"):
            parts = v.split(":")
            if len(parts) > 3 and parts[3]:
                return parts[3]
    return "—"

def _get_missing(r, required_tags):
    tags = r.get("Tags", {}) or {}
    if isinstance(tags, list):
        tags = {t["Key"]: t["Value"] for t in tags}
    existing_lower = {k.lower() for k in tags.keys()}
    return [t["tag_key"] for t in required_tags
            if t["tag_key"].lower() not in existing_lower]

def _get_owner(r):
    tags = r.get("Tags", {}) or {}
    if isinstance(tags, list):
        tags = {t["Key"]: t["Value"] for t in tags}
    for k, v in tags.items():
        if k.lower() == "owner":
            return v
    return ""

def _get_label(r):
    rtype = r.get("c7n:policy", {}).get("resource", "")
    if rtype and rtype in _LABEL_MAP:
        return _LABEL_MAP[rtype]
    if r.get("InstanceId"):           return "EC2 Instance"
    if r.get("BucketName"):           return "S3 Bucket"
    if r.get("FunctionName"):         return "Lambda Function"
    if r.get("DBInstanceIdentifier"): return "RDS Instance"
    if r.get("VolumeId"):             return "EBS Volume"
    if r.get("TableName"):            return "DynamoDB Table"
    if r.get("RoleName"):             return "IAM Role"
    if r.get("ClusterName"):          return "EKS Cluster"
    if r.get("RepositoryName"):       return "ECR Repository"
    if r.get("logGroupName"):         return "Log Group"
    if r.get("GroupId") and r.get("IpPermissions") is not None:
        return "Security Group"
    if r.get("VpcId") and r.get("CidrBlock"):
        return "VPC"
    if r.get("LoadBalancerArn"):      return "Load Balancer (ALB)"
    if r.get("AutoScalingGroupName"): return "Auto Scaling Group"
    return rtype.upper() if rtype else "AWS Resource"


# ── parse_output — recursive walk ─────────────────────────────────────────

def parse_output(out_path, required_tags):
    """
    Walk the ENTIRE output directory tree recursively.
    Finds resources.json at ANY depth.
    Works for both:
      out_path/policy_name/resources.json            (single region)
      out_path/region/policy_name/resources.json     (multi region)
    Deduplicates by resource_id.
    """
    resources = []
    seen_ids  = set()

    if not os.path.exists(out_path):
        logger.warning(f"[parse_output] Path missing: {out_path}")
        return resources

    logger.info(f"[parse_output] Walking: {out_path}")

    for root, dirs, files in os.walk(out_path):
        if "resources.json" not in files:
            continue

        rf        = os.path.join(root, "resources.json")
        file_size = os.path.getsize(rf)

        # Skip empty — custodian writes "[]" (2 bytes) when nothing found
        if file_size <= 2:
            continue

        try:
            with open(rf) as f:
                data = json.load(f)

            if not isinstance(data, list) or not data:
                continue

            logger.info(f"[parse_output] {len(data)} resources in {rf}")

            for r in data:
                res_id = _extract_id(r)
                if res_id in seen_ids:
                    continue
                seen_ids.add(res_id)
                resources.append({
                    "resource_type": _get_label(r),
                    "resource_id":   res_id,
                    "resource_name": str(r.get("Name") or r.get("name") or res_id)[:60],
                    "region":        _extract_region(r),
                    "owner":         _get_owner(r),
                    "missing_tags":  _get_missing(r, required_tags),
                    "_raw":          r,
                })

        except Exception as e:
            logger.warning(f"[parse_output] Failed reading {rf}: {e}")

    logger.info(f"[parse_output] Total unique resources: {len(resources)}")
    return resources


# ── Get regions ────────────────────────────────────────────────────────────

def get_account_regions(account):
    import accounts as accts_mod
    account_region = (account.get("region") or DEFAULT_AWS_REGION).strip()

    if account_region != "all":
        logger.info(f"[policy_engine] Single region mode: {account_region}")
        return [account_region]

    try:
        session    = accts_mod.get_boto_session(account)
        ec2_client = session.client("ec2", region_name=DEFAULT_AWS_REGION)
        regions    = [
            r["RegionName"]
            for r in ec2_client.describe_regions(
                Filters=[{"Name": "opt-in-status",
                          "Values": ["opt-in-not-required", "opted-in"]}]
            )["Regions"]
        ]
        logger.info(f"[policy_engine] All-region mode: {len(regions)} regions: {regions}")
        return regions
    except Exception as e:
        logger.warning(f"[policy_engine] Region fetch failed: {e}. Using default.")
        return [DEFAULT_AWS_REGION]


# ── Main execute ───────────────────────────────────────────────────────────

def run_policy(policy_type, account, run_id=None):
    required_tags = db.list_tag_policy()
    if not required_tags:
        return {"success": False,
                "error":   "No required tags configured. Go to Settings → Tag Policy.",
                "count":   0, "resources": []}

    builders = {
        "detect":  build_detect_policy,
        "mark":    build_mark_policy,
        "autotag": build_autotag_policy,
        "clear":   build_clear_policy,
    }
    if policy_type not in builders:
        return {"success": False, "error": f"Unknown type: {policy_type}",
                "count": 0, "resources": []}

    policies    = builders[policy_type](required_tags)
    policy_file = write_policy_file(policy_type, account["account_id"], policies)

    logger.info(f"[policy_engine] Running {policy_type} — {policy_file}")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    out_path  = os.path.join(OUTPUT_DIR, account["account_id"], timestamp, policy_type)
    os.makedirs(out_path, exist_ok=True)

    regions = get_account_regions(account)

    import accounts as accts
    env = os.environ.copy()
    try:
        env.update(accts.get_custodian_env_vars(account))
    except Exception as e:
        return {"success": False, "error": f"AWS credentials error: {e}",
                "count": 0, "resources": []}

    all_failed = []
    for region in regions:
        region_out = os.path.join(out_path, region)
        os.makedirs(region_out, exist_ok=True)

        region_env = dict(env)
        region_env["AWS_DEFAULT_REGION"] = region

        cmd = (f"source {CUSTODIAN_VENV} && "
               f"custodian run -s {region_out} --cache-period 0 "
               f"--region {region} "
               f"{policy_file}")

        logger.info(f"[policy_engine] Region {region}: {cmd}")

        try:
            result = subprocess.run(
                cmd, shell=True, executable="/bin/bash",
                timeout=120, capture_output=True, text=True, env=region_env,
            )
            logger.info(f"[policy_engine] Region {region} rc={result.returncode}")
            if result.stderr:
                logger.debug(f"[policy_engine] {region} stderr: {result.stderr[-200:]}")
            if result.returncode not in (0, 1):
                all_failed.append(f"{region}: rc={result.returncode}")
        except subprocess.TimeoutExpired:
            all_failed.append(f"{region}: timed out")
            logger.warning(f"[policy_engine] Region {region} timed out")

    logger.info(f"[policy_engine] Regions done. Failed: {all_failed or 'none'}")

    # ── Parse all output from all region subfolders ────────────────────────
    resources = parse_output(out_path, required_tags)
    logger.info(f"[policy_engine] Final resource count: {len(resources)}")

    if run_id:
        action_map = {
            "detect":  "detected",
            "mark":    "marked",
            "autotag": "auto-tagged",
            "clear":   "cleared",
        }
        action = action_map.get(policy_type, policy_type)
        dt     = {t["tag_key"]: t["default_value"] for t in required_tags}
        for r in resources:
            ta = (dt if policy_type == "autotag"
                  else {"compliance-status": "NON_COMPLIANT"} if policy_type == "mark"
                  else None)
            db.log_audit_event(
                run_id        = run_id,
                account_id    = account["account_id"],
                account_name  = account["name"],
                policy_type   = policy_type,
                resource_type = r["resource_type"],
                resource_id   = r["resource_id"],
                resource_name = r["resource_name"],
                region        = r["region"],
                iam_user      = r.get("owner", ""),
                action_taken  = action,
                missing_tags  = r["missing_tags"],
                tags_applied  = ta,
                raw_resource  = r.get("_raw"),
            )

    return {
        "success":     True,
        "count":       len(resources),
        "resources":   resources,
        "output_path": out_path,
        "error":       None,
    }