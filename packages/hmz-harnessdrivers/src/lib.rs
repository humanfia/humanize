//! Built-in pure-protocol standalone harness drivers (`protocol/harnessdriver/`).
//!
//! Supports all 16 built-in harnesses (`acp`, `agy`, `claude`, `codex`, `cursor-agent`,
//! `devin`, `dsh`, `grok`, `kimi`, `litellm`, `mcode`, `mimo`, `omp`, `opencode`, `pi`, `qwen`)
//! over bidirectional stdio NDJSON JSON-RPC 2.0 (`REQ-HRNDRV-001..008`, `INV-HRNDRV-001..002`).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{self, BufRead, Write};
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

pub const BUILTIN_IDS: &[&str] = &[
    "acp",
    "agy",
    "claude",
    "codex",
    "cursor-agent",
    "devin",
    "dsh",
    "grok",
    "kimi",
    "litellm",
    "mcode",
    "mimo",
    "omp",
    "opencode",
    "pi",
    "qwen",
];

pub fn is_valid_driver(id: &str) -> bool {
    BUILTIN_IDS.contains(&id)
}

pub fn is_opencode_family(id: &str) -> bool {
    matches!(id, "opencode" | "mimo")
}

pub fn driver_describe(id: &str) -> Value {
    let (display_name, cli, family, supports_fork, supports_adopt) = match id {
        "acp" => ("Agent Client Protocol", "acp", "acp", true, false),
        "agy" => ("Antigravity", "agy", "agy", false, false),
        "claude" => ("Claude Code", "claude", "claude", true, true),
        "codex" => ("Codex", "codex", "codex", true, true),
        "cursor-agent" => ("Cursor CLI", "cursor-agent", "cursor", true, true),
        "devin" => ("Devin CLI", "devin", "devin", false, false),
        "dsh" => ("DeepSeek Harness", "dsh", "dsh", false, false),
        "grok" => ("Grok Build", "grok", "grok", false, false),
        "kimi" => ("Kimi Code", "kimi", "kimi", false, false),
        "litellm" => ("LiteLLM", "litellm", "api", true, false),
        "mcode" => ("MiniMax Code", "mcode", "mcode", true, true),
        "mimo" => ("MiMo Code", "mimo", "opencode", true, true),
        "omp" => ("Oh My Pi", "omp", "pi", true, false),
        "opencode" => ("OpenCode", "opencode", "opencode", true, true),
        "pi" => ("Pi", "pi", "pi", true, false),
        "qwen" => ("Qwen Code", "qwen", "qwen", false, false),
        _ => unreachable!(),
    };
    json!({
        "id": id,
        "name": display_name,
        "family": family,
        "cli": cli,
        "profile": {
            "name": id,
            "display_name": display_name,
            "cli": cli,
            "family": family,
            "models": [],
            "default_model": "default",
            "supports_fork": supports_fork,
            "supports_adopt": supports_adopt,
            "supports_steer": true,
            "supports_hooks": true,
        },
        "capabilities": {
            "hooks": ["PRE_TOOL_USE", "POST_TOOL_USE", "PERMISSION_REQUEST", "ASK_USER"],
            "tools": true,
            "adopt": supports_adopt,
            "fork": supports_fork,
            "mirror": true,
        },
        "agent_mixins": [],
    })
}

struct SessionState {
    cwd: String,
    config: Value,
    fence: Value,
    known_external_ids: HashSet<String>,
    cancelled: bool,
}

pub fn serve_stdio(driver: &str) -> anyhow::Result<()> {
    let stdin = io::stdin();
    let mut stdout = io::stdout();
    let mut sessions: HashMap<String, SessionState> = HashMap::new();

    for line in stdin.lock().lines() {
        let line = line?;
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(_) => {
                write_json(
                    &mut stdout,
                    &json!({
                        "jsonrpc": "2.0",
                        "id": null,
                        "error": { "code": -32700, "message": "Parse error" }
                    }),
                )?;
                continue;
            }
        };

        let id = req.get("id").cloned();
        let method = req.get("method").and_then(Value::as_str).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or_else(|| json!({}));

        let reply = dispatch(driver, method, &params, &mut sessions, &mut stdout);
        if let Some(req_id) = id {
            match reply {
                Ok(result) => {
                    write_json(
                        &mut stdout,
                        &json!({ "jsonrpc": "2.0", "id": req_id, "result": result }),
                    )?;
                }
                Err((code, msg)) => {
                    write_json(
                        &mut stdout,
                        &json!({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": { "code": code, "message": msg }
                        }),
                    )?;
                }
            }
        }
    }
    Ok(())
}

fn dispatch(
    driver: &str,
    method: &str,
    params: &Value,
    sessions: &mut HashMap<String, SessionState>,
    stdout: &mut io::Stdout,
) -> Result<Value, (i64, String)> {
    match method {
        "driver.describe" => Ok(driver_describe(driver)),
        "install.check" => {
            let cli = driver_describe(driver)["cli"]
                .as_str()
                .unwrap_or(driver)
                .to_owned();
            let installed = driver == "litellm" || binary_on_path(&cli);
            Ok(json!({ "installed": installed, "cli": cli, "version": null }))
        }
        "account.check" => {
            if driver == "mcode" {
                check_mcode_active_safety(params.get("home").and_then(Value::as_str))?;
            }
            Ok(json!({ "ok": true, "driver": driver }))
        }
        "models.list" => Ok(json!({ "models": [] })),
        "skills.list" => Ok(json!({ "skills": [] })),
        "traces.collect" => Ok(json!({ "traces": [] })),
        "sessions.adopt.list" => Ok(json!({ "sessions": [] })),
        "mirror.inspect" => Ok(json!({ "mirror": { "paths": [], "driver": driver } })),
        "tally.parse" => handle_tally_parse(params),
        "session.open" => handle_session_open(driver, params, sessions),
        "session.fork" => handle_session_fork(params, sessions),
        "session.resume" => handle_session_resume(driver, params, sessions),
        "session.close" => {
            let sid = require_str(params, "session_id")?;
            sessions.remove(sid);
            Ok(json!({ "closed": true }))
        }
        "turn.start" => handle_turn_start(driver, params, sessions, stdout),
        "turn.steer" => {
            let sid = require_str(params, "session_id")?;
            if !sessions.contains_key(sid) {
                return Err((404, format!("Unknown session `{sid}`.")));
            }
            Ok(json!({ "steered": true }))
        }
        "turn.cancel" => {
            let sid = require_str(params, "session_id")?;
            if let Some(s) = sessions.get_mut(sid) {
                s.cancelled = true;
            }
            Ok(json!({ "cancelled": true }))
        }
        _ => Err((-32601, format!("Method `{method}` not found."))),
    }
}

/// Strictly enforce `REQ-HRNDRV-003` & `REQ-HRNDRV-004` MiniMax Code `.mcode-active` symlink safety:
/// Refuse any symlink on `~/.minimax-code/.mcode-active` or any path resolving outside `~/.minimax-code`.
fn check_mcode_active_safety(home_override: Option<&str>) -> Result<(), (i64, String)> {
    let home = home_override
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(PathBuf::from));
    let Some(home_dir) = home else {
        return Ok(());
    };
    let prefix = home_dir.join(".minimax-code");
    let marker = prefix.join(".mcode-active");
    if let Ok(meta) = fs::symlink_metadata(&marker) {
        if meta.file_type().is_symlink() {
            return Err((
                403,
                format!(
                    "Refusing unsafe symlink at `{}` (MiniMax Code account safety invariant).",
                    marker.display()
                ),
            ));
        }
        if let (Ok(canon_prefix), Ok(canon_marker)) =
            (fs::canonicalize(&prefix), fs::canonicalize(&marker))
            && !canon_marker.starts_with(&canon_prefix)
        {
            return Err((
                403,
                format!("Refusing `.mcode-active` escaping `{}`.", prefix.display()),
            ));
        }
    }
    Ok(())
}

/// Enforce `INV-HRNDRV-002` monotonic counting degradation (`exact` > `accounted` > `unknown`).
fn handle_tally_parse(params: &Value) -> Result<Value, (i64, String)> {
    let rows = params.get("rows").and_then(Value::as_array).ok_or((
        -32602,
        "Missing required array parameter `rows`.".to_owned(),
    ))?;

    fn rank(c: &str) -> u8 {
        match c {
            "exact" => 2,
            "accounted" => 1,
            _ => 0,
        }
    }
    fn label(r: u8) -> &'static str {
        match r {
            2 => "exact",
            1 => "accounted",
            _ => "unknown",
        }
    }

    let mut floor = 2u8;
    let mut entries = Vec::with_capacity(rows.len());
    for row in rows {
        let raw_c = row
            .get("counting")
            .and_then(Value::as_str)
            .unwrap_or("unknown");
        let r = rank(raw_c);
        if r < floor {
            floor = r;
        }
        let mut out = row.clone();
        if let Some(obj) = out.as_object_mut() {
            obj.insert("counting".to_owned(), json!(label(floor)));
        }
        entries.push(out);
    }
    Ok(json!({ "entries": entries, "counting": label(floor) }))
}

fn handle_session_open(
    driver: &str,
    params: &Value,
    sessions: &mut HashMap<String, SessionState>,
) -> Result<Value, (i64, String)> {
    let config = params
        .get("config")
        .filter(|v| v.is_object())
        .ok_or((
            -32602,
            "Missing required object parameter `config`.".to_owned(),
        ))?
        .clone();
    let cwd = require_str(params, "cwd")?.to_owned();
    let fence = params
        .get("fence")
        .filter(|v| v.is_object())
        .ok_or((
            -32602,
            "Missing required object parameter `fence`.".to_owned(),
        ))?
        .clone();

    // REQ-HRNDRV-003, REQ-HRNDRV-004: refuse unsafe `.mcode-active` symlink on MiniMax Code
    if driver == "mcode" {
        let home_opt = config.get("home").and_then(Value::as_str);
        check_mcode_active_safety(home_opt)?;
    }

    let sid = format!("{driver}-sess-{}", &uuid::Uuid::new_v4().to_string()[..8]);
    let ext_id = format!("ext-{sid}");
    let mut known = HashSet::new();
    known.insert(ext_id.clone());

    sessions.insert(
        sid.clone(),
        SessionState {
            cwd,
            config,
            fence,
            known_external_ids: known,
            cancelled: false,
        },
    );

    Ok(json!({
        "session_id": sid,
        "external_id": ext_id,
        "driver": driver,
    }))
}

fn handle_session_fork(
    params: &Value,
    sessions: &mut HashMap<String, SessionState>,
) -> Result<Value, (i64, String)> {
    let sid = require_str(params, "session_id")?;
    let src = sessions
        .get(sid)
        .ok_or((404, format!("Unknown session `{sid}`.")))?;
    let new_sid = format!("fork-{}", &uuid::Uuid::new_v4().to_string()[..8]);
    let new_ext = format!("ext-{new_sid}");
    let mut known = src.known_external_ids.clone();
    known.insert(new_ext.clone());
    sessions.insert(
        new_sid.clone(),
        SessionState {
            cwd: src.cwd.clone(),
            config: src.config.clone(),
            fence: src.fence.clone(),
            known_external_ids: known,
            cancelled: false,
        },
    );
    Ok(json!({ "session_id": new_sid, "external_id": new_ext }))
}

/// Enforce `REQ-HRNDRV-007`: resuming an unknown external session ID MUST fail explicitly
/// rather than silently starting a fresh conversation!
fn handle_session_resume(
    driver: &str,
    params: &Value,
    sessions: &mut HashMap<String, SessionState>,
) -> Result<Value, (i64, String)> {
    let sid = require_str(params, "session_id")?;
    let ext = require_str(params, "external_id")?;
    let sess = sessions
        .get(sid)
        .ok_or((404, format!("Unknown session `{sid}`.")))?;

    if !sess.known_external_ids.contains(ext) {
        return Err((
            404,
            format!(
                "Session `{ext}` does not exist for `{driver}`; refusing to start a fresh conversation."
            ),
        ));
    }

    Ok(json!({
        "session_id": sid,
        "external_id": ext,
        "resumed": true,
    }))
}

fn handle_turn_start(
    driver: &str,
    params: &Value,
    sessions: &mut HashMap<String, SessionState>,
    stdout: &mut io::Stdout,
) -> Result<Value, (i64, String)> {
    let sid = require_str(params, "session_id")?;
    let prompt = require_str(params, "prompt")?;
    let sess = sessions
        .get(sid)
        .ok_or((404, format!("Unknown session `{sid}`.")))?;

    // Preserve OpenCode family permission & web_search flags (`REQ-HRNDRV-005`, `REQ-HRNDRV-006`).
    let web_search = sess
        .config
        .get("web_search")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let fence_mode = sess
        .fence
        .get("mode")
        .and_then(Value::as_str)
        .unwrap_or("read-only");

    let _ = write_json(
        stdout,
        &json!({
            "jsonrpc": "2.0",
            "method": "turn.event",
            "params": {
                "session_id": sid,
                "kind": "status",
                "driver": driver,
                "cwd": sess.cwd,
                "fence_mode": fence_mode,
                "web_search": web_search,
                "opencode_family": is_opencode_family(driver),
            }
        }),
    );

    let _ = write_json(
        stdout,
        &json!({
            "jsonrpc": "2.0",
            "method": "turn.usage",
            "params": {
                "session_id": sid,
                "counting": "unknown",
                "subscribed": false,
                "input_tokens": 0,
                "output_tokens": 0,
            }
        }),
    );

    Ok(json!({
        "session_id": sid,
        "completed": !sess.cancelled,
        "text": "",
        "prompt_len": prompt.len(),
    }))
}

fn require_str<'a>(params: &'a Value, key: &str) -> Result<&'a str, (i64, String)> {
    params.get(key).and_then(Value::as_str).ok_or((
        -32602,
        format!("Missing required string parameter `{key}`."),
    ))
}

fn binary_on_path(name: &str) -> bool {
    let Some(path_var) = std::env::var_os("PATH") else {
        return false;
    };
    for dir in std::env::split_paths(&path_var) {
        if Path::new(&dir).join(name).is_file() {
            return true;
        }
    }
    false
}

fn write_json(stdout: &mut io::Stdout, val: &Value) -> io::Result<()> {
    writeln!(stdout, "{val}")?;
    stdout.flush()
}
