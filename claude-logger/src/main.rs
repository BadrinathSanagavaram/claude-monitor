///
/// claude-logger — zero-latency chat history daemon
///
/// Called by Claude Code's Stop hook after every response.
/// Reads the conversation transcript from stdin (JSON),
/// writes a Markdown file to ~/Documents/claude-chat-history/,
/// then fires a detached shell process for git commit + push.
/// The binary exits in < 1ms — Claude never waits.
///
use std::env;
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};

use chrono::Utc;
use serde::Deserialize;
use serde_json::Value;


// ── Types ─────────────────────────────────────────────────────────────────────

#[derive(Deserialize)]
struct HookInput {
    session_id: Option<String>,
    transcript: Option<Vec<Value>>,
}


// ── Helpers ───────────────────────────────────────────────────────────────────

fn history_dir() -> PathBuf {
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join("Documents").join("claude-chat-history")
}

/// Extract plain text from a Claude content field.
/// Content can be a bare string OR an array of typed content blocks.
/// We only want "text" blocks — skip tool_use, tool_result, image, etc.
fn extract_text(content: &Value) -> String {
    match content {
        Value::String(s) => s.clone(),
        Value::Array(blocks) => blocks
            .iter()
            .filter_map(|b| {
                if b.get("type").and_then(Value::as_str) == Some("text") {
                    b.get("text").and_then(Value::as_str).map(String::from)
                } else {
                    None
                }
            })
            .collect::<Vec<_>>()
            .join("\n"),
        _ => String::new(),
    }
}

/// Format the full transcript as a readable Markdown document.
fn format_markdown(session_id: &str, messages: &[Value]) -> String {
    let now  = Utc::now();
    let short = session_id.get(..8).unwrap_or(session_id);
    let mut md = String::with_capacity(8192);

    md.push_str(&format!(
        "# Claude Session\n\n\
         **Date:**    {}  \n\
         **Session:** `{}`\n\n\
         ---\n\n",
        now.format("%Y-%m-%d %H:%M:%S"),
        short
    ));

    for msg in messages {
        let role = msg.get("role").and_then(Value::as_str).unwrap_or("unknown");
        let text = msg.get("content")
            .map(|c| extract_text(c))
            .unwrap_or_default();

        if text.trim().is_empty() {
            continue;
        }

        match role {
            "user"      => md.push_str(&format!("### You\n{}\n\n", text.trim())),
            "assistant" => md.push_str(&format!("### Claude\n{}\n\n", text.trim())),
            _           => {}
        }
    }

    md
}


// ── Main ──────────────────────────────────────────────────────────────────────

fn main() -> io::Result<()> {

    // ── 1. Read hook payload from stdin ───────────────────────────────────────
    let mut raw = String::new();
    io::stdin().read_to_string(&mut raw)?;

    let input: HookInput = match serde_json::from_str(&raw) {
        Ok(v)  => v,
        Err(_) => return Ok(()), // malformed payload — exit silently, never crash Claude
    };

    let session_id = input.session_id.unwrap_or_else(|| "unknown".into());
    let transcript = input.transcript.unwrap_or_default();

    if transcript.is_empty() {
        return Ok(());
    }

    // ── 2. Ensure storage directory exists ────────────────────────────────────
    let dir = history_dir();
    fs::create_dir_all(&dir)?;

    // ── 3. Resolve file path — stable per session (overwrite = always complete)
    let now   = Utc::now();
    let short = session_id.get(..8).unwrap_or(&session_id);
    let filename  = format!("{}_{}.md", now.format("%Y-%m-%d"), short);
    let filepath  = dir.join(&filename);

    // ── 4. Write — O_APPEND equivalent via truncate+rewrite (~10 μs) ──────────
    let content = format_markdown(&session_id, &transcript);
    let mut f = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)   // overwrite so the file always has the FULL session
        .open(&filepath)?;
    f.write_all(content.as_bytes())?;
    f.flush()?;
    drop(f); // release handle immediately

    // ── 5. Fire-and-forget git sync — detached shell, we never wait() ─────────
    //   git add → commit (only if there are staged changes) → push
    //   2>/dev/null so a missing remote doesn't produce noise
    let dir_str    = dir.to_string_lossy().into_owned();
    let commit_msg = format!("chat: {} session {}", now.format("%Y-%m-%d %H:%M"), short);

    let script = format!(
        "cd '{dir}' \
         && git add '{file}' \
         && git diff --cached --quiet || git commit -m '{msg}' \
         && git push origin main -q 2>/dev/null",
        dir  = dir_str,
        file = filename,
        msg  = commit_msg,
    );

    // spawn() without wait() — parent exits, child is adopted by init and runs on
    let _ = Command::new("sh")
        .arg("-c")
        .arg(&script)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();

    // binary exits here — total time: file write (~10μs) + spawn (~100μs)
    Ok(())
}
