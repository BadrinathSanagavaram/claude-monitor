"""Unit tests for token_tracker.py — no external calls needed."""
import sys, os, json
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from token_tracker import estimate_tokens, extract_stats, THRESHOLD_ALERT, CONTEXT_WINDOW


# ── estimate_tokens ───────────────────────────────────────────────────────────

def test_estimate_tokens_basic():
    # 350 chars ≈ 100 tokens at 3.5 chars/token
    assert estimate_tokens(350) == 100

def test_estimate_tokens_zero():
    assert estimate_tokens(0) == 1   # min is 1

def test_estimate_tokens_large():
    result = estimate_tokens(700_000)
    assert result == 200_000   # 700K chars / 3.5


# ── extract_stats ─────────────────────────────────────────────────────────────

def _make_messages(pairs: list[tuple[str, str]]) -> list:
    return [{"role": r, "content": c} for r, c in pairs]


def test_extract_stats_basic():
    msgs = _make_messages([
        ("user",      "a" * 350),   # 100 tokens
        ("assistant", "b" * 700),   # 200 tokens
    ])
    s = extract_stats(msgs)
    assert s["input_tokens"]  == 100
    assert s["output_tokens"] == 200
    assert s["total_tokens"]  == 300
    assert s["message_count"] == 2


def test_extract_stats_empty():
    s = extract_stats([])
    assert s["total_tokens"]  == 0
    assert s["message_count"] == 0


def test_extract_stats_skips_empty_content():
    msgs = _make_messages([
        ("user",      "hello"),
        ("assistant", ""),         # empty — should not count
    ])
    s = extract_stats(msgs)
    assert s["message_count"] == 1


def test_extract_stats_content_block_format():
    """Content as array of typed blocks (Claude Code format)."""
    msgs = [{
        "role": "assistant",
        "content": [
            {"type": "text",     "text": "a" * 350},
            {"type": "tool_use", "id":   "ignored"},    # non-text block skipped
        ]
    }]
    s = extract_stats(msgs)
    assert s["output_tokens"] == 100
    assert s["input_tokens"]  == 0  # no user messages


def test_extract_stats_multiple_turns():
    msgs = _make_messages([
        ("user",      "a" * 350),
        ("assistant", "b" * 350),
        ("user",      "c" * 350),
        ("assistant", "d" * 350),
    ])
    s = extract_stats(msgs)
    assert s["input_tokens"]  == 200   # 2 × 100
    assert s["output_tokens"] == 200
    assert s["message_count"] == 4


# ── Threshold constants sanity ────────────────────────────────────────────────

def test_alert_threshold_below_context_window():
    assert THRESHOLD_ALERT < CONTEXT_WINDOW

def test_context_window_is_200k():
    assert CONTEXT_WINDOW == 200_000


# ── send_alert_email (mocked SMTP) ───────────────────────────────────────────

def test_send_alert_email_returns_false_without_credentials():
    import token_tracker as tt
    orig_sender = tt.GMAIL_SENDER
    tt.GMAIL_SENDER = ""
    try:
        result = tt.send_alert_email("abc12345", {
            "input_tokens": 30000, "output_tokens": 40000,
            "total_tokens": 70000, "message_count": 10,
        })
        assert result is False
    finally:
        tt.GMAIL_SENDER = orig_sender


def test_send_alert_email_smtp_failure_returns_false():
    import token_tracker as tt
    with patch("smtplib.SMTP_SSL", side_effect=Exception("refused")), \
         patch.object(tt, "GMAIL_SENDER",   "test@gmail.com"), \
         patch.object(tt, "GMAIL_PASSWORD", "pass"):
        result = tt.send_alert_email("abc12345", {
            "input_tokens": 30000, "output_tokens": 40000,
            "total_tokens": 70000, "message_count": 10,
        })
    assert result is False


def test_send_alert_email_success():
    import token_tracker as tt
    mock_smtp = MagicMock()
    mock_smtp.__enter__ = lambda s: mock_smtp
    mock_smtp.__exit__  = MagicMock(return_value=False)
    with patch("smtplib.SMTP_SSL", return_value=mock_smtp), \
         patch.object(tt, "GMAIL_SENDER",   "test@gmail.com"), \
         patch.object(tt, "GMAIL_PASSWORD", "pass"),   \
         patch.object(tt, "RECIPIENT",      "test@gmail.com"):
        result = tt.send_alert_email("abc12345", {
            "input_tokens": 30000, "output_tokens": 40000,
            "total_tokens": 70000, "message_count": 10,
        })
    assert result is True


# ── write_to_bigquery (mocked BQ) ────────────────────────────────────────────

def test_write_to_bigquery_never_raises():
    """BigQuery write must never crash the hook — even on total failure."""
    import token_tracker as tt
    with patch("google.cloud.bigquery.Client", side_effect=Exception("no creds")):
        try:
            tt.write_to_bigquery("session123", {
                "input_tokens": 100, "output_tokens": 200,
                "total_tokens": 300, "message_count": 4,
            }, email_sent=False)
        except Exception as e:
            assert False, f"write_to_bigquery raised unexpectedly: {e}"


# ── main() end-to-end (no BQ/email) ──────────────────────────────────────────

def test_main_handles_malformed_json(capsys):
    import token_tracker as tt
    with patch("sys.stdin") as mock_stdin, \
         patch.object(tt, "write_to_bigquery"), \
         patch.object(tt, "send_alert_email"):
        mock_stdin.read.return_value = "not-json"
        tt.main()   # must not raise


def test_main_handles_empty_transcript(capsys):
    import token_tracker as tt
    payload = json.dumps({"session_id": "abc", "transcript": []})
    with patch("sys.stdin") as mock_stdin, \
         patch.object(tt, "write_to_bigquery") as mock_bq:
        mock_stdin.read.return_value = payload
        tt.main()
        mock_bq.assert_not_called()   # nothing to write
