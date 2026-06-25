import smtplib, logging
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText
from datetime             import datetime, timezone, timedelta
from config import SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_FROM, ALERT_TO

logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def _fmt(ts):
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d_%H-%M-%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        return ts or "—"


def send_compliance_alert(account, policy_type, timestamp, resources, recipient=None):
    if not resources:
        return True, None

    to_addr   = recipient or account.get("alert_email") or ALERT_TO
    acct_name = account.get("name", "Unknown")
    acct_id   = account.get("account_id", "Unknown")
    subject   = f"[TagSense Alert] {len(resources)} Non-Compliant Resource(s) — {acct_name}"

    # Plain text
    lines = [
        "=" * 65,
        "  TAGSENSE — COMPLIANCE ALERT",
        "  π by 3 · Transforming Enterprises for Future",
        "=" * 65,
        f"  Account  : {acct_name} ({acct_id})",
        f"  Policy   : {policy_type.upper()}",
        f"  Run Time : {_fmt(timestamp)}",
        f"  Resources: {len(resources)} non-compliant",
        "",
        f"  {'Type':<20} {'Resource':<35} {'Region':<16} {'Missing Tags'}",
        "  " + "-" * 80,
    ]
    for r in resources:
        missing = ", ".join(r.get("missing_tags") or []) or "—"
        lines.append(
            f"  {r.get('resource_type',''):<20}"
            f" {r.get('resource_name',''):<35}"
            f" {r.get('region',''):<16}"
            f" {missing}"
        )
    lines += [
        "",
        "=" * 65,
        "ACTION REQUIRED: Add the missing tags to the resources above.",
        "The NON_COMPLIANT flag clears automatically once tags are applied.",
        "",
        "This alert was sent by TagSense — π by 3",
    ]
    text_body = "\n".join(lines)

    # HTML rows
    rows_html = ""
    for r in resources:
        missing = ", ".join(r.get("missing_tags") or []) or "—"
        rows_html += (
            f'<tr>'
            f'<td style="padding:8px 12px;font-size:12px;font-family:monospace;'
            f'color:#B45309;border-bottom:1px solid #F0F4FA">'
            f'{r.get("resource_type","")}</td>'
            f'<td style="padding:8px 12px;font-size:12px;font-family:monospace;'
            f'border-bottom:1px solid #F0F4FA">{r.get("resource_name","")}</td>'
            f'<td style="padding:8px 12px;font-size:12px;color:#64748B;'
            f'border-bottom:1px solid #F0F4FA">{r.get("region","—")}</td>'
            f'<td style="padding:8px 12px;font-size:12px;color:#DC2626;font-weight:600;'
            f'border-bottom:1px solid #F0F4FA">{missing}</td>'
            f'</tr>'
        )

    html_body = f"""
<html><body style="font-family:'Segoe UI',sans-serif;background:#F0F4FF;padding:20px;margin:0">
<div style="max-width:700px;margin:0 auto;background:#fff;border-radius:12px;
            overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.1)">

  <!-- Header -->
  <div style="background:#0A2463;padding:24px 28px;display:flex;align-items:center;
              justify-content:space-between">
    <div>
      <div style="font-size:22px;font-weight:800;color:#FFB800;letter-spacing:-0.5px">
        ⚠️ Compliance Alert
      </div>
      <div style="font-size:12px;color:rgba(255,255,255,0.5);margin-top:4px">
        TagSense · {acct_name} ({acct_id})
      </div>
    </div>
    <div style="text-align:right">
      <div style="font-size:24px;font-weight:900;color:#FFB800;
                  font-family:'Courier New',monospace;letter-spacing:-1px">
        π<span style="font-size:13px;color:#D97706;font-family:sans-serif;
               font-weight:600;margin:0 2px">by</span>3
      </div>
      <div style="font-size:9px;color:rgba(255,255,255,0.35);margin-top:2px;
                  letter-spacing:0.03em">
        Transforming Enterprises for Future
      </div>
    </div>
  </div>

  <!-- Summary -->
  <div style="padding:18px 28px;background:#F8FAFF;border-bottom:1px solid #EEF2FF">
    <table style="width:100%;font-size:12px;border-collapse:collapse">
      <tr>
        <td style="color:#64748B;padding:4px 0;width:110px">Policy</td>
        <td style="font-weight:700;color:#0A2463">{policy_type.upper()}</td>
      </tr>
      <tr>
        <td style="color:#64748B;padding:4px 0">Run Time</td>
        <td style="font-family:monospace;color:#475569">{_fmt(timestamp)}</td>
      </tr>
      <tr>
        <td style="color:#64748B;padding:4px 0">Resources</td>
        <td>
          <span style="font-size:22px;font-weight:800;color:#EF4444;
                       font-family:monospace">{len(resources)}</span>
          <span style="font-size:12px;color:#64748B"> non-compliant</span>
        </td>
      </tr>
    </table>
  </div>

  <!-- Table -->
  <div style="padding:20px 28px">
    <div style="font-size:13px;font-weight:700;color:#0A2463;margin-bottom:12px">
      Non-Compliant Resources
    </div>
    <table style="width:100%;border-collapse:collapse;
                  border:1px solid #DCE4F5;border-radius:8px;overflow:hidden">
      <thead>
        <tr style="background:#0A2463">
          <th style="padding:9px 12px;text-align:left;font-size:10px;
              color:rgba(255,255,255,0.65);text-transform:uppercase;
              letter-spacing:0.08em">Type</th>
          <th style="padding:9px 12px;text-align:left;font-size:10px;
              color:rgba(255,255,255,0.65);text-transform:uppercase;
              letter-spacing:0.08em">Resource</th>
          <th style="padding:9px 12px;text-align:left;font-size:10px;
              color:rgba(255,255,255,0.65);text-transform:uppercase;
              letter-spacing:0.08em">Region</th>
          <th style="padding:9px 12px;text-align:left;font-size:10px;
              color:rgba(255,255,255,0.65);text-transform:uppercase;
              letter-spacing:0.08em">Missing Tags</th>
        </tr>
      </thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>

  <!-- Footer -->
  <div style="padding:16px 28px;background:#FEF2F2;border-top:1px solid #FEE2E2">
    <div style="font-size:12px;color:#DC2626;font-weight:700;margin-bottom:4px">
      ⚡ Action Required
    </div>
    <div style="font-size:12px;color:#64748B;line-height:1.6">
      Add the missing tags to the resources listed above.
      The <code style="background:#F1F5F9;padding:1px 5px;border-radius:3px;
      font-size:11px">NON_COMPLIANT</code> flag will be cleared automatically
      once all required tags are present.
    </div>
  </div>

  <!-- Brand footer -->
  <div style="padding:12px 28px;background:#F8FAFF;border-top:1px solid #EEF2FF;
              display:flex;align-items:center;justify-content:space-between">
    <div style="font-size:10px;color:#94A3B8">
      This is an automated alert from TagSense
    </div>
    <div style="font-size:16px;font-weight:900;color:#1B4FD8;
                font-family:'Courier New',monospace;letter-spacing:-0.5px">
      π<span style="font-size:9px;color:#D97706;font-family:sans-serif;
             font-weight:700;margin:0 1px">by</span>3
    </div>
  </div>

</div>
</body></html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"TagSense · π by 3 <{ALERT_FROM}>"
    msg["To"]      = to_addr
    msg.attach(MIMEText(text_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            s.ehlo()
            s.starttls()
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.sendmail(ALERT_FROM, [to_addr], msg.as_string())
        logger.info(f"Alert sent → {to_addr}")
        return True, None
    except Exception as e:
        logger.error(f"Email failed: {e}")
        return False, str(e)