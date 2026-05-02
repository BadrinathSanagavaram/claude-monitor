# claude-monitor

Three things running silently after every Claude Code response:

1. **claude-logger** — Rust binary that writes a permanent Markdown transcript of every session to `~/Documents/claude-chat-history/` and pushes to Git.
2. **token-tracker** — Python script that estimates token usage, writes to BigQuery, and emails you when you exceed 60K tokens in a session.
3. **dashboard** — Streamlit app that visualizes all of it: sessions today, context window gauge, breach history, weekly trends.

---

## Architecture

```
Claude Code (any folder)
        │
        └─ Stop hook fires after every response
                │
                ├─ claude-logger  (Rust, < 5ms)
                │       writes ~/Documents/claude-chat-history/YYYY-MM-DD_<session8>.md
                │       spawns detached git push
                │
                └─ token_tracker.py  (Python, fire-and-forget)
                        estimates tokens from transcript
                        writes row → BigQuery  log_token_usage
                        emails alert if total ≥ 60K
```

The Stop hook fires globally — it doesn't matter which folder you open Claude Code in.

---

## Folder structure

```
claude-monitor/
├── claude-logger/          # Rust — chat history writer
│   ├── src/main.rs
│   └── Cargo.toml
├── tracker/                # Python — token usage tracker
│   ├── token_tracker.py
│   ├── requirements.txt
│   └── tests/
│       └── test_token_tracker.py
├── dashboard/              # Streamlit — visualization
│   ├── app.py
│   └── requirements.txt
├── scripts/
│   └── install.sh          # one-shot setup
└── .github/workflows/
    └── ci.yml              # Python tests + Rust build on every push
```

---

## Quick start

```bash
git clone https://github.com/BadrinathSanagavaram/claude-monitor
cd claude-monitor
bash scripts/install.sh
```

The script builds the Rust binary, installs both Python requirement sets, and registers both Stop hooks in `~/.claude/settings.json`.

---

## Dashboard

Run locally:
```bash
streamlit run dashboard/app.py
```

Deploy to Streamlit Community Cloud (free):
1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io) → New app → point at `dashboard/app.py`.
3. Add `GCP_PRIVATE_KEY`, `GCP_CLIENT_EMAIL`, `GCP_PROJECT_ID` as Streamlit secrets.

---

## Token thresholds

| Level  | Tokens | Action          |
|--------|--------|-----------------|
| Warn   | 20K    | Orange in dashboard |
| Alert  | 60K    | Red + email     |
| Max    | 200K   | Claude's limit  |

---

## Environment variables

Loaded from `~/Documents/job-finder/backend/.env`:

| Variable            | Purpose                  |
|---------------------|--------------------------|
| `GMAIL_SENDER`      | From/To address for alerts |
| `GMAIL_APP_PASSWORD`| Gmail App Password (not account password) |

BigQuery uses `~/Documents/job-finder/backend/service_account.json` — the same GCP key as the job-finder pipeline.

---

## CI/CD

GitHub Actions runs on every push:
- **Python tests** — `pytest tracker/tests/` with Python 3.11
- **Rust build** — `cargo build --release` + `cargo test`

No secrets needed for CI — all external calls are mocked in tests.
