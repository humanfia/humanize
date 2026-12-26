//! A runner a test plays itself, down the link `runners.hello` states.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Value, json};

use super::IsolatedEnv;

pub const PROTOCOL: &str = "4.16.0";

/// A runner a test plays: what it answers of each call, by the method.
#[derive(Clone)]
pub struct Played {
    /// What was asked of it, in order.
    pub asked: Arc<Mutex<Vec<(String, Value)>>>,
    writer: Arc<Mutex<UnixStream>>,
}

pub type Answers = Box<dyn Fn(&Played, &str, &Value) -> Option<Value> + Send>;

impl Played {
    /// Dials and says both hellos: the daemon's refusal of the second, where it refuses it.
    pub fn dials(
        env: &IsolatedEnv,
        kind: &str,
        hello: Value,
        answers: Answers,
    ) -> Result<Self, Value> {
        let stream = UnixStream::connect(env.sock()).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(20)))
            .unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let played = Self {
            asked: Arc::default(),
            writer: Arc::new(Mutex::new(stream)),
        };
        let client = json!({"protocol": PROTOCOL, "client": {"name": "played", "kind": kind}});
        for (id, method, params) in [(1, "session.hello", client), (2, "runners.hello", hello)] {
            played.writes(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
            let mut line = String::new();
            reader.read_line(&mut line).unwrap();
            let said: Value = serde_json::from_str(&line).unwrap();
            if said.get("error").is_some() {
                return Err(said);
            }
        }
        // It plays on however long nothing is asked of it.
        reader.get_ref().set_read_timeout(None).unwrap();
        let playing = played.clone();
        std::thread::spawn(move || {
            for line in reader.lines() {
                let Ok(line) = line else { return };
                let said: Value = serde_json::from_str(&line).unwrap();
                let Some(method) = said["method"].as_str() else {
                    continue;
                };
                let known = (method.to_owned(), said["params"].clone());
                playing.asked.lock().unwrap().push(known);
                if let Some(result) = answers(&playing, method, &said["params"])
                    && let Some(id) = said.get("id")
                {
                    playing.writes(&json!({"jsonrpc": "2.0", "id": id, "result": result}));
                }
            }
        });
        Ok(played)
    }

    pub fn writes(&self, said: &Value) {
        let mut writer = self.writer.lock().unwrap();
        let _ = writer.write_all(format!("{said}\n").as_bytes());
    }

    pub fn tells(&self, tag: &Value, message: Value) {
        let params = json!({"tag": tag, "message": message});
        self.writes(&json!({"jsonrpc": "2.0", "method": "told", "params": params}));
    }

    pub fn hangs_up(&self) {
        let _ = self
            .writer
            .lock()
            .unwrap()
            .shutdown(std::net::Shutdown::Both);
    }

    pub fn was_asked(&self, method: &str) -> Option<Value> {
        let asked = self.asked.lock().unwrap();
        let found = asked.iter().find(|one| one.0 == method);
        found.map(|one| one.1.clone())
    }

    /// What it was asked by a method each time, in order.
    pub fn every(&self, method: &str) -> Vec<Value> {
        let asked = self.asked.lock().unwrap();
        let every = asked.iter().filter(|one| one.0 == method);
        every.map(|one| one.1.clone()).collect()
    }
}

/// What a runner of the workspace says of itself.
pub fn hello(env: &IsolatedEnv, slot: &str, more: Value) -> Value {
    let workspace = env.workspace.canonicalize().unwrap();
    let mut said = json!({
        "workspace": workspace, "slot": slot, "pid": std::process::id(),
        "started": "2026-01-02T03:04:05Z", "protocol": PROTOCOL, "version": "9999.0.0",
    });
    for (key, one) in more.as_object().unwrap() {
        said[key] = one.clone();
    }
    said
}

/// How a runner with nothing going answers, but for what `status` adds.
pub fn idle(status: Value) -> Answers {
    Box::new(move |played, method, params| {
        Some(match method {
            "attach" => {
                played.tells(
                    &params["tag"],
                    json!({"type": "live", "seq": 0, "elided": 0}),
                );
                json!({"client": "c1"})
            }
            "status" => {
                let mut said = json!({
                    "attached": 0, "clients": [], "slot": "", "state": "idle", "run": 0,
                    "epic_kind": "", "flow": "", "epic": "", "chat": "", "starting": [],
                    "task": "", "pending": [], "ended": null, "budget": null, "usage": null,
                    "flows": [], "calls": [],
                });
                for (key, one) in status.as_object().unwrap() {
                    said[key] = one.clone();
                }
                said
            }
            "detach_all" => json!({"let_go": 3}),
            "ask" => json!({"ok": true, "run": 1, "attempt": "played-start"}),
            _ => json!({}),
        })
    })
}
