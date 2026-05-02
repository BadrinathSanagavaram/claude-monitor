#!/usr/bin/env python3
"""
Claude Token Tracker — Stop hook
Reads the session transcript (stdin or file path arg),
estimates token usage, writes to BigQuery, emails if over threshold.
Designed to exit in < 300ms so Claude's next response never lags.
"""
import sys, os, json, uuid, smtplib, subprocess
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

# ── Load env from job-finder .env (credentials already live there) ────────────
_env_path = os.path.expanduser("~/Documents/job-finder/backend/.env")
if os.path.exists(_env_path):
    for line in open(_env_path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

# ── Config ────────────────────────────────────────────────────────────────────
THRESHOLD_WARN  = 20_000   # orange zone
THRESHOLD_ALERT = 60_000   # red zone — send email
CONTEXT_WINDOW  = 200_000  # Claude's max context

BQ_PROJECT = "job-finder-494904"
BQ_DATASET = "job_finder"
BQ_TABLE   = "log_token_usage"
GCP_KEY    = os.path.expanduser("~/Documents/job-finder/backend/service_account.json")

GMAIL_SENDER   = os.getenv("GMAIL_SENDER", "")
GMAIL_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
RECIPIENT      = os.getenv("GMAIL_SENDER", "")

CHARS_PER_TOKEN = 3.5  # Claude tokenizer approximation for English


# ── Token estimation ──────────────────────────────────────────────────────────

def estimate_tokens(char_count: int) -> int:
    return max(1, int(char_count / CHARS_PER_TOKEN))


def extract_stats(messages: list) -> dict:
    """Pull input/output char counts from the transcript messages."""
    input_chars = output_chars = msg_count = 0
    for msg in messages:
        role    = msg.get("role", "")
        content = msg.get("content", "")
        text    = ""
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text += block.get("text", "")
        if not text.strip():
            continue
        msg_count += 1
        if role == "user":
            input_chars  += len(text)
        elif role == "assistant":
            output_chars += len(text)

    inp = estimate_tokens(input_chars)  if input_chars  else 0
    out = estimate_tokens(output_chars) if output_chars else 0
    return {
        "input_tokens":  inp,
        "output_tokens": out,
        "total_tokens":  inp + out,
        "message_count": msg_count,
    }


# ── Email alert ───────────────────────────────────────────────────────────────

def _severity_color(total: int) -> str:
    if total >= THRESHOLD_ALERT: return "#dc2626"
    if total >= THRESHOLD_WARN:  return "#f59e0b"
    return "#16a34a"


def send_alert_email(session_id: str, stats: dict) -> bool:
    if not GMAIL_SENDER or not GMAIL_PASSWORD:
        return False
    total = stats["total_tokens"]
    pct   = round(total / CONTEXT_WINDOW * 100, 1)
    color = _severity_color(total)
    bar_pct = min(pct, 100)
    now_str = datetime.now(timezone.utc).strftime("%B %d, %Y · %H:%M UTC")
    short   = session_id[:8]

    html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="margin:0;padding:0;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="padding:24px 0">
<tr><td align="center">
<table width="600" cellpadding="0" cellspacing="0"
       style="background:#fff;border-radius:14px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,0.09)">

  <tr>
    <td style="background:linear-gradient(135deg,#7c3aed 0%,#4f46e5 100%);padding:30px 32px">
      <div style="font-size:11px;font-weight:600;color:#c4b5fd;letter-spacing:1.2px;text-transform:uppercase">
        ⚡ Claude Token Monitor
      </div>
      <div style="font-size:22px;font-weight:800;color:#fff;margin-top:6px">
        {'⚠️ Threshold Exceeded' if total >= THRESHOLD_ALERT else '📊 Session Summary'}
      </div>
      <div style="font-size:13px;color:#c4b5fd;margin-top:4px">{now_str}</div>
    </td>
  </tr>

  <tr>
    <td style="padding:28px 32px 0">
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td width="30%" style="padding:6px">
            <div style="background:#faf5ff;border:1px solid #e9d5ff;border-radius:10px;padding:18px;text-align:center">
              <div style="font-size:28px;font-weight:800;color:{color}">{total:,}</div>
              <div style="font-size:11px;font-weight:600;color:#6b7280;margin-top:4px;text-transform:uppercase">Total Tokens</div>
            </div>
          </td>
          <td width="35%" style="padding:6px">
            <div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;padding:18px;text-align:center">
              <div style="font-size:28px;font-weight:800;color:#2563eb">{stats['input_tokens']:,}</div>
              <div style="font-size:11px;font-weight:600;color:#6b7280;margin-top:4px;text-transform:uppercase">Input Tokens</div>
            </div>
          </td>
          <td width="35%" style="padding:6px">
            <div style="background:#f0fdf4;border:1px solid #86efac;border-radius:10px;padding:18px;text-align:center">
              <div style="font-size:28px;font-weight:800;color:#16a34a">{stats['output_tokens']:,}</div>
              <div style="font-size:11px;font-weight:600;color:#6b7280;margin-top:4px;text-transform:uppercase">Output Tokens</div>
            </div>
          </td>
        </tr>
      </table>
    </td>
  </tr>

  <tr>
    <td style="padding:20px 32px">
      <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:18px">
        <div style="display:flex;justify-content:space-between;margin-bottom:8px">
          <span style="font-size:13px;font-weight:600;color:#1e293b">Context Window Usage</span>
          <span style="font-size:13px;font-weight:700;color:{color}">{pct}%</span>
        </div>
        <div style="background:#e2e8f0;border-radius:6px;height:14px;overflow:hidden">
          <div style="width:{bar_pct}%;height:14px;background:{color};border-radius:6px;
                      transition:width 0.3s ease"></div>
        </div>
        <div style="display:flex;justify-content:space-between;margin-top:8px">
          <span style="font-size:11px;color:#94a3b8">0</span>
          <span style="font-size:11px;color:#f59e0b">⚠ 60K</span>
          <span style="font-size:11px;color:#94a3b8">200K max</span>
        </div>
      </div>
    </td>
  </tr>

  <tr>
    <td style="padding:0 32px 20px">
      <div style="background:#faf5ff;border:1px solid #ddd6fe;border-radius:10px;padding:16px">
        <div style="font-size:12px;color:#6b7280">
          📨 Messages: <b>{stats['message_count']}</b> &nbsp;·&nbsp;
          Session: <code style="background:#ede9fe;padding:2px 6px;border-radius:4px">{short}</code>
          &nbsp;·&nbsp; Threshold: <b>{THRESHOLD_ALERT:,}</b>
        </div>
      </div>
    </td>
  </tr>

  <tr>
    <td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:14px 32px;
               text-align:center;font-size:11px;color:#94a3b8">
      Claude Token Monitor · Automated alert · {datetime.now().year}
    </td>
  </tr>

</table>
</td></tr>
</table>
</body>
</html>"""

    try:
        msg            = MIMEMultipart("alternative")
        msg["Subject"] = f"{'⚠️' if total >= THRESHOLD_ALERT else '📊'} Claude: {total:,} tokens ({pct}% context)"
        msg["From"]    = GMAIL_SENDER
        msg["To"]      = RECIPIENT
        msg.attach(MIMEText(html, "html"))
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(GMAIL_SENDER, GMAIL_PASSWORD)
            smtp.sendmail(GMAIL_SENDER, RECIPIENT, msg.as_string())
        return True
    except Exception:
        return False


# ── BigQuery write ────────────────────────────────────────────────────────────

def write_to_bigquery(session_id: str, stats: dict, email_sent: bool):
    try:
        from google.cloud import bigquery
        from google.oauth2.service_account import Credentials

        creds  = Credentials.from_service_account_file(GCP_KEY)
        client = bigquery.Client(project=BQ_PROJECT, credentials=creds)
        table_ref = f"{BQ_PROJECT}.{BQ_DATASET}.{BQ_TABLE}"

        # Auto-create table if it doesn't exist
        try:
            client.get_table(table_ref)
        except Exception:
            schema = [
                bigquery.SchemaField("record_id",         "STRING"),
                bigquery.SchemaField("session_id",        "STRING"),
                bigquery.SchemaField("date",              "DATE"),
                bigquery.SchemaField("recorded_at",       "TIMESTAMP"),
                bigquery.SchemaField("input_tokens",      "INTEGER"),
                bigquery.SchemaField("output_tokens",     "INTEGER"),
                bigquery.SchemaField("total_tokens",      "INTEGER"),
                bigquery.SchemaField("message_count",     "INTEGER"),
                bigquery.SchemaField("threshold_exceeded","BOOL"),
                bigquery.SchemaField("email_sent",        "BOOL"),
            ]
            client.create_table(bigquery.Table(table_ref, schema=schema))

        now = datetime.now(timezone.utc)
        client.insert_rows_json(table_ref, [{
            "record_id":          str(uuid.uuid4()),
            "session_id":         session_id,
            "date":               now.date().isoformat(),
            "recorded_at":        now.isoformat(),
            "input_tokens":       stats["input_tokens"],
            "output_tokens":      stats["output_tokens"],
            "total_tokens":       stats["total_tokens"],
            "message_count":      stats["message_count"],
            "threshold_exceeded": stats["total_tokens"] >= THRESHOLD_ALERT,
            "email_sent":         email_sent,
        }])
    except Exception:
        pass  # never crash Claude Code


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    # Read from file path arg (passed by hook wrapper) or stdin
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        with open(sys.argv[1]) as f:
            raw = f.read()
        os.unlink(sys.argv[1])  # clean up temp file
    else:
        raw = sys.stdin.read()

    try:
        payload = json.loads(raw)
    except Exception:
        return

    session_id = payload.get("session_id", "unknown")
    transcript = payload.get("transcript", [])
    if not transcript:
        return

    stats      = extract_stats(transcript)
    total      = stats["total_tokens"]
    email_sent = False

    if total >= THRESHOLD_ALERT:
        email_sent = send_alert_email(session_id, stats)

    write_to_bigquery(session_id, stats, email_sent)


if __name__ == "__main__":
    main()
