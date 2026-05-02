#!/usr/bin/env bash
# install.sh — one-shot setup for claude-monitor
# Run: bash scripts/install.sh
set -e

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BINARY_DIR="$HOME/.claude/bin"
SETTINGS="$HOME/.claude/settings.json"

echo "==> claude-monitor install"
echo "    repo: $REPO_DIR"

# ── 1. Build Rust logger ──────────────────────────────────────────────────────
echo ""
echo "[1/4] Building Rust claude-logger..."
if ! command -v cargo &>/dev/null; then
  echo "    Rust not found — installing via rustup..."
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path
  source "$HOME/.cargo/env"
fi

(cd "$REPO_DIR/claude-logger" && cargo build --release)
mkdir -p "$BINARY_DIR"
cp "$REPO_DIR/claude-logger/target/release/claude-logger" "$BINARY_DIR/claude-logger"
chmod +x "$BINARY_DIR/claude-logger"
echo "    Binary installed to $BINARY_DIR/claude-logger"

# ── 2. Install Python tracker deps ───────────────────────────────────────────
echo ""
echo "[2/4] Installing Python tracker dependencies..."
pip3 install -q -r "$REPO_DIR/tracker/requirements.txt"
echo "    Done"

# ── 3. Install dashboard deps ─────────────────────────────────────────────────
echo ""
echo "[3/4] Installing dashboard dependencies..."
pip3 install -q -r "$REPO_DIR/dashboard/requirements.txt"
echo "    Done"

# ── 4. Register Stop hooks in ~/.claude/settings.json ────────────────────────
echo ""
echo "[4/4] Registering Claude Code Stop hooks..."

HOOK_LOGGER="$BINARY_DIR/claude-logger"
HOOK_TRACKER="tmp=\$(mktemp) && cat > \$tmp && python3 $REPO_DIR/tracker/token_tracker.py \$tmp &"

python3 - <<PYEOF
import json, os, sys

path = os.path.expanduser("~/.claude/settings.json")
settings = {}
if os.path.exists(path):
    with open(path) as f:
        settings = json.load(f)

hooks = settings.setdefault("hooks", {})
stop  = hooks.setdefault("Stop", [])

logger_cmd  = "$HOOK_LOGGER"
tracker_cmd = "$HOOK_TRACKER"

existing_cmds = {h["command"] for entry in stop for h in entry.get("hooks", [])}

if logger_cmd not in existing_cmds:
    stop.append({"matcher": "", "hooks": [{"type": "command", "command": logger_cmd}]})
    print("    Added: claude-logger hook")
else:
    print("    Skipped: claude-logger hook already present")

if tracker_cmd not in existing_cmds:
    stop.append({"matcher": "", "hooks": [{"type": "command", "command": tracker_cmd}]})
    print("    Added: token_tracker hook")
else:
    print("    Skipped: token_tracker hook already present")

with open(path, "w") as f:
    json.dump(settings, f, indent=2)
PYEOF

echo ""
echo "✓ Installation complete."
echo ""
echo "  Chat history  → ~/Documents/claude-chat-history/"
echo "  Token logs    → BigQuery: job_finder.log_token_usage"
echo "  Dashboard     → streamlit run $REPO_DIR/dashboard/app.py"
echo ""
echo "  To deploy dashboard online: https://share.streamlit.io"
