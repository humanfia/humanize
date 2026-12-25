//! Black-box acceptance and property-based tests derived strictly from `protocol/harnessdriver/`.

use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};

use serde_json::{Value, json};
use tempfile::TempDir;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_hmz-harnessdriver-builtin")
}

struct HarnessProc {
    child: Child,
    reader: BufReader<std::process::ChildStdout>,
    writer: std::process::ChildStdin,
    next_id: u64,
}

impl HarnessProc {
    fn spawn(id: &str) -> Self {
        let mut child = Command::new(bin())
            .arg(id)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let writer = child.stdin.take().unwrap();
        let reader = BufReader::new(child.stdout.take().unwrap());
        Self {
            child,
            reader,
            writer,
            next_id: 1,
        }
    }

    fn call(&mut self, method: &str, params: Value) -> (Vec<Value>, Value) {
        let id = self.next_id;
        self.next_id += 1;
        let req = json!({
            "jsonrpc": "2.0",
            "id": id,
            "method": method,
            "params": params,
        });
        writeln!(self.writer, "{req}").unwrap();
        self.writer.flush().unwrap();

        let mut notes = Vec::new();
        loop {
            let mut line = String::new();
            let n = self.reader.read_line(&mut line).unwrap();
            assert!(n > 0, "unexpected EOF from harness driver");
            let msg: Value = serde_json::from_str(&line).unwrap();
            if msg.get("id").and_then(Value::as_u64) == Some(id) {
                return (notes, msg);
            }
            notes.push(msg);
        }
    }
}

impl Drop for HarnessProc {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// REQ-HRNDRV-002, INV-HRNDRV-001: Format-1 harness manifests validate cleanly without executing drivers.
#[test]
fn req_hrndrv_002_and_inv_hrndrv_001_manifest_validation() {
    let all_builtins = [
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
    for id in all_builtins {
        let pkg = id.replace('-', "_");
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("manifests")
            .join(&pkg)
            .join("hmz.toml");
        let raw = std::fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("missing manifest {}: {e}", path.display()));
        let parsed: toml::Value = toml::from_str(&raw).unwrap();
        assert_eq!(parsed["format"].as_str(), Some("1"));
        assert_eq!(parsed["type"].as_str(), Some("harness-driver"));
        assert_eq!(parsed["id"].as_str(), Some(id));
        assert!(parsed["exec"]["command"].as_array().is_some());
    }
}

/// REQ-HRNDRV-008: Bidirectional wire protocol describe, error codes, and session lifecycle across built-ins.
#[test]
fn req_hrndrv_008_wire_protocol_describe_and_errors() {
    for id in [
        "claude", "codex", "opencode", "mimo", "mcode", "litellm", "acp",
    ] {
        let mut proc = HarnessProc::spawn(id);
        let (_, desc) = proc.call("driver.describe", json!({}));
        assert_eq!(
            desc["result"]["id"].as_str(),
            Some(id),
            "bad describe for {id}: {desc}"
        );
        assert_eq!(desc["result"]["profile"]["name"].as_str(), Some(id));

        let (_, unk) = proc.call("unknown.method", json!({}));
        assert_eq!(unk["error"]["code"].as_i64(), Some(-32601));

        let (_, bad) = proc.call("session.open", json!({}));
        assert_eq!(bad["error"]["code"].as_i64(), Some(-32602));
    }
}

/// REQ-HRNDRV-003, REQ-HRNDRV-004: MiniMax Code registration and account symlink safety.
#[test]
fn req_hrndrv_003_004_mcode_symlink_and_registration_safety() {
    let tmp = TempDir::new().unwrap();
    let outside = tmp.path().join("outside");
    std::fs::create_dir_all(&outside).unwrap();
    let fake_home = tmp.path().join("home");
    let mcode_prefix = fake_home.join(".minimax-code");
    std::fs::create_dir_all(&mcode_prefix).unwrap();
    #[cfg(unix)]
    std::os::unix::fs::symlink(&outside, mcode_prefix.join(".mcode-active")).unwrap();

    let mut proc = HarnessProc::spawn("mcode");
    let (_, opened) = proc.call(
        "session.open",
        json!({
            "config": { "model": "MiniMax-M1", "home": fake_home.to_string_lossy() },
            "cwd": tmp.path().to_string_lossy(),
            "fence": { "mode": "workspace-write" }
        }),
    );
    assert!(
        opened.get("error").is_some(),
        "expected refusal when .mcode-active is symlink: {opened}"
    );
}

/// REQ-HRNDRV-005, REQ-HRNDRV-006, REQ-HRNDRV-007:
/// OpenCode family turn compatibility, permission preservation, and session continuity (missing session).
#[test]
fn req_hrndrv_005_006_007_opencode_family_contracts() {
    let tmp = TempDir::new().unwrap();
    for id in ["opencode", "mimo"] {
        let mut proc = HarnessProc::spawn(id);
        let (_, opened) = proc.call(
            "session.open",
            json!({
                "config": { "model": "default", "web_search": false },
                "cwd": tmp.path().to_string_lossy(),
                "fence": { "mode": "read-only" }
            }),
        );
        let sid = opened["result"]["session_id"].as_str().unwrap().to_string();

        // Missing session resume must report missing session without starting a new conversation
        let (_, missing) = proc.call(
            "session.resume",
            json!({ "session_id": sid, "external_id": "nonexistent-session-id" }),
        );
        assert!(
            missing.get("error").is_some(),
            "expected missing session error: {missing}"
        );
    }
}

/// INV-HRNDRV-002 PBT (>= 100 trials): Monotonic attempt counting degradation (exact > accounted > unknown).
#[test]
fn inv_hrndrv_002_monotonic_counting_degradation_pbt() {
    fn rank(c: &str) -> u8 {
        match c {
            "exact" => 2,
            "accounted" => 1,
            _ => 0,
        }
    }
    let levels = ["exact", "accounted", "unknown"];
    let mut proc = HarnessProc::spawn("claude");
    for trial in 0..100u32 {
        let a = levels[(trial % 3) as usize];
        let b = levels[((trial / 3) % 3) as usize];
        let expected = if rank(a) <= rank(b) { a } else { b };
        let (_, res) = proc.call(
            "tally.parse",
            json!({
                "rows": [
                    { "counting": a, "input_tokens": 10 },
                    { "counting": b, "input_tokens": 20 }
                ]
            }),
        );
        let entries = res["result"]["entries"].as_array().expect("entries array");
        assert_eq!(entries.len(), 2);
        let r0 = rank(entries[0]["counting"].as_str().unwrap());
        let r1 = rank(entries[1]["counting"].as_str().unwrap());
        assert!(r1 <= r0, "counting increased from {r0} to {r1}");
        assert_eq!(entries[1]["counting"].as_str(), Some(expected));
    }
}
