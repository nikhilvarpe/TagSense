import boto3, logging
from botocore.exceptions import ClientError
from config import DEFAULT_AWS_REGION, STS_SESSION_NAME
import db

logger = logging.getLogger(__name__)


def get_boto_session(account):
    region = account.get("region") or DEFAULT_AWS_REGION
    # "all" is for custodian CLI — boto3 needs a real region for API calls
    if region == "all":
        region = DEFAULT_AWS_REGION
    role_arn = (account.get("role_arn") or "").strip()
    if not role_arn:
        return boto3.Session(region_name=region)
    sts   = boto3.client("sts", region_name=region)
    resp  = sts.assume_role(RoleArn=role_arn, RoleSessionName=STS_SESSION_NAME, DurationSeconds=3600)
    creds = resp["Credentials"]
    return boto3.Session(
        aws_access_key_id     = creds["AccessKeyId"],
        aws_secret_access_key = creds["SecretAccessKey"],
        aws_session_token     = creds["SessionToken"],
        region_name           = region,
    )


def get_boto_client(account, service):
    region = account.get("region") or DEFAULT_AWS_REGION
    if region == "all":
        region = DEFAULT_AWS_REGION
    return get_boto_session(account).client(service, region_name=region)


def validate_account(account):
    try:
        identity = get_boto_client(account, "sts").get_caller_identity()
        return {
            "valid": True,
            "caller_identity": {
                "UserId":  identity.get("UserId"),
                "Account": identity.get("Account"),
                "Arn":     identity.get("Arn"),
            },
            "error": None,
        }
    except Exception as e:
        return {"valid": False, "caller_identity": None, "error": str(e)}


def discover_iam_users(account):
    try:
        iam   = get_boto_client(account, "iam")
        pages = iam.get_paginator("list_users")
        users = []
        for page in pages.paginate():
            for u in page.get("Users", []):
                cd = u.get("CreateDate", "")
                users.append({
                    "username":     u["UserName"],
                    "arn":          u["Arn"],
                    "created_date": cd.isoformat() if hasattr(cd, "isoformat") else str(cd),
                })
        db.upsert_iam_users(account["account_id"], users)
        return users
    except ClientError as e:
        logger.error(f"IAM list_users failed for {account['account_id']}: {e}")
        return db.list_iam_users(account["account_id"])


def get_custodian_env_vars(account):
    region = account.get("region") or DEFAULT_AWS_REGION
    if region == "all":
        region = DEFAULT_AWS_REGION
    role_arn = (account.get("role_arn") or "").strip()
    if not role_arn:
        return {"AWS_DEFAULT_REGION": region}
    sts   = boto3.client("sts", region_name=region)
    resp  = sts.assume_role(RoleArn=role_arn, RoleSessionName=STS_SESSION_NAME, DurationSeconds=3600)
    creds = resp["Credentials"]
    return {
        "AWS_ACCESS_KEY_ID":     creds["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": creds["SecretAccessKey"],
        "AWS_SESSION_TOKEN":     creds["SessionToken"],
        "AWS_DEFAULT_REGION":    region,
    }