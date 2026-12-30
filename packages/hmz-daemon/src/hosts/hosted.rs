//! One host this daemon holds, and what it is asked down its link.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use crate::wire::peer::CallError;
use crate::wire::{Call, Peer};
use serde_json::{Map, Value, json};

use super::{Key, Subscription, starting, stopping};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::lock;

/// How long a host is given to say how it stands before it is answered for.
pub(super) const ANSWERING: Duration = Duration::from_secs(5);

/// What a host that is going, or has gone, refuses what it is asked with.
pub const CLOSED: &str = "this host has closed";

/// The setting that has every finite cost cap held strictly: off only where absent or false,
/// so that one misspelt is not read as off.
const STRICT: &str = "strict_cost_caps";
/// The first protocols whose runners say what a start is called, and hold strict cost caps.
const NAMING: (u64, u64) = (4, 5);
const STRICTNESS: (u64, u64) = (4, 13);

/// One host this daemon took on, reached down its link.
pub struct Hosted {
    pub workspace: String,
    pub slot: String,
    /// What it said of itself: `pid`, `workspace`, `started`, `slot`, `kind`, `protocol`.
    pub said: Map<String, Value>,
    pub peer: Peer,
    /// Whether its runner is of an earlier release than this daemon.
    pub older: bool,
    /// The record of its runner, whose `pid` is what ends it by force.
    pub record: PathBuf,
    /// How it stood as it went, as it said last of all.
    pub(super) last: OnceLock<Value>,
    pub(super) let_go: OnceLock<()>,
    /// How many are to close it: nobody attaches to it while there is one.
    closing: AtomicUsize,
    /// Whether it was told to.
    told: AtomicBool,
    pub(super) subs: Mutex<HashMap<String, Arc<Subscription>>>,
}

impl Hosted {
    /// The host a runner said `runners.hello` for, reached down `peer`.
    pub(super) fn new(places: &Places, peer: Peer, said: &Value) -> Self {
        let text = |name: &str| said[name].as_str().unwrap_or("").to_owned();
        let (workspace, slot) = (text("workspace"), text("slot"));
        let own: Option<pep440_rs::Version> = env!("CARGO_PKG_VERSION").parse().ok();
        // Runners before 0.4.1 say no version, and one that cannot be read is no better.
        let theirs: Option<pep440_rs::Version> = text("version").parse().ok();
        let about = json!({
            "pid": said["pid"], "workspace": workspace, "started": said["started"],
            "slot": slot, "kind": "host", "protocol": said["protocol"],
        });
        Self {
            said: about.as_object().cloned().unwrap_or_default(),
            record: places.host_record(&workspace, &slot),
            older: theirs.is_none() || theirs < own,
            workspace,
            slot,
            peer,
            last: OnceLock::new(),
            let_go: OnceLock::new(),
            closing: AtomicUsize::new(0),
            told: AtomicBool::new(false),
            subs: Mutex::default(),
        }
    }

    fn keyed(&self, keys: &[&str]) -> Map<String, Value> {
        keys.iter()
            .map(|key| {
                let said = self.said.get(*key).cloned().unwrap_or(Value::Null);
                ((*key).to_owned(), said)
            })
            .collect()
    }

    /// Its entry in `hosts.list`.
    pub fn listed(&self) -> Value {
        Value::Object(self.keyed(&["pid", "workspace", "started", "slot"]))
    }

    /// Its host-process keys.
    pub fn keys(&self) -> Map<String, Value> {
        self.keyed(&["pid", "workspace", "started", "kind", "protocol"])
    }

    pub fn key(&self) -> Key {
        (self.workspace.clone(), self.slot.clone())
    }

    /// Whether it is an Ai-chan conversation's.
    pub(super) fn is_ai(&self) -> bool {
        self.slot.starts_with("ai:")
    }

    /// Takes one message the host sent up its link, for the subscription it names.
    pub fn told(&self, mut call: Call) {
        match call.method.as_str() {
            "went" => {
                let last = std::mem::take(&mut call.params);
                let _ = self.last.set(Value::Object(last));
            }
            "told" => {
                let tag = call.params.get("tag").and_then(Value::as_str);
                let sub = tag.and_then(|tag| lock(&self.subs).get(tag).cloned());
                if let (Some(sub), Some(message @ Value::Object(_))) =
                    (sub, call.params.remove("message"))
                {
                    sub.told(message);
                }
            }
            _ => {}
        }
    }

    /// Attaches one frontend for a subscription, and keeps its client id there.
    pub async fn attach(
        &self,
        sub: &Arc<Subscription>,
        replay: bool,
        since: Option<&Value>,
        user: &str,
    ) -> Result<(), RpcError> {
        if self.is_closing() {
            return Err(RpcError::conflict(CLOSED));
        }
        lock(&self.subs).insert(sub.tag.clone(), sub.clone());
        let (name, kind) = (sub.session.name(), sub.session.kind());
        let name = if name.is_empty() {
            format!("{user}@{kind}")
        } else {
            name.to_owned()
        };
        let said = json!({
            "tag": sub.tag, "name": name, "kind": kind, "replay": replay, "since": since,
        });
        match self.call("attach", said).await {
            Ok(said) => {
                sub.is_client(said["client"].as_str().unwrap_or(""));
                Ok(())
            }
            Err(why) => {
                self.forget(sub);
                Err(why)
            }
        }
    }

    /// Asks the host what one frontend asked: what it answered, or what it refused it with.
    pub async fn ask(&self, client: &str, said: Map<String, Value>) -> Result<Value, RpcError> {
        let runs = said.get("runs").and_then(Value::as_str);
        let runs = runs.is_some_and(|one| !one.is_empty());
        match said.get("do").and_then(Value::as_str) {
            Some("aside") if runs => self.starts()?,
            _ => {}
        }
        accepted(
            self.call("ask", json!({"client": client, "said": said}))
                .await?,
        )
    }

    /// Has the host start an epic, which holds what was given to what its flow declares: what came
    /// of that, where the host itself had nothing against a start.
    pub async fn begins(
        &self,
        client: &str,
        said: Map<String, Value>,
    ) -> Result<Result<Value, RpcError>, RpcError> {
        self.starts()?;
        let params = json!({"client": client, "said": said});
        let answer = match self.call("ask", params).await {
            // It may have been started.
            Err(why) if why.data.is_some() => return Ok(Err(why)),
            answer => answer?,
        };
        // Only what is wrong with the start is refused with a code.
        let is_own = answer["ok"] == json!(false) && answer.get("code").is_none();
        let answer = accepted(answer);
        if is_own { answer.map(Ok) } else { Ok(answer) }
    }

    /// Asks the chat held there what `chat.*` asks.
    pub async fn chat(&self, said: Value) -> Result<Value, RpcError> {
        if said["do"] == "start" {
            self.starts()?;
        }
        accepted(self.call("chat", json!({ "said": said })).await?)
    }

    /// Asks the host for one `hosts.env.*`, attaching nobody.
    pub async fn env(&self, said: Map<String, Value>) -> Result<Value, RpcError> {
        accepted(self.call("env", json!({ "said": said })).await?)
    }

    /// Refuses a new run on a runner of an earlier release, leaving what it runs alone.
    pub fn starts(&self) -> Result<(), RpcError> {
        if !self.older {
            return Ok(());
        }
        let mut stop = format!("hmz run quit -w {}", quoted(&self.workspace));
        if !self.slot.is_empty() {
            stop.push_str(&format!(" --slot {}", quoted(&self.slot)));
        }
        let machine = crate::places::machine_name();
        Err(RpcError::conflict(format!(
            "The host (pid {}) runs an earlier release of hmz, so once its runs end, run \
             `{stop}` on the daemon's machine ({machine}) and retry.",
            self.said["pid"]
        )))
    }

    /// Refuses an epic's start to a runner that cannot carry it out as this daemon says it will:
    /// one that cannot say what the start is called, or, where these `settings` hold cost caps
    /// strictly, cannot hold them so. One of an earlier release is refused as it is asked.
    pub fn starts_epics(&self, settings: &Value) -> Result<(), RpcError> {
        if self.older {
            return Ok(());
        }
        let spoken = self.said["protocol"].as_str().unwrap_or("");
        let version = semver::Version::parse(spoken).ok();
        let version = version.map_or((0, 0), |one| (one.major, one.minor));
        let strict = !matches!(settings.get(STRICT), None | Some(Value::Bool(false)));
        let cannot = if version < NAMING {
            "say what a start is called"
        } else if version < STRICTNESS && strict {
            "hold strict cost caps"
        } else {
            return Ok(());
        };
        Err(RpcError::conflict(format!(
            "This host's runner speaks protocol {spoken}, which cannot {cannot}: stop the host, \
             and start the epic again."
        )))
    }

    /// Lets one frontend go, without waiting on the host.
    pub fn detach(self: &Arc<Self>, client: &str) {
        let (hosted, said) = (self.clone(), json!({ "client": client }));
        tokio::spawn(async move {
            let _ = tokio::time::timeout(ANSWERING, hosted.call("detach", said)).await;
        });
    }

    /// How the host stands. Of one that does not say, what is known without it, the rest null.
    pub async fn status(&self) -> Value {
        self.stands(json!({})).await
    }

    /// The same, and `at` in each question of `pending`, when it was asked, of a runner that says
    /// so. It is no part of how a host stands as a client is told.
    pub async fn waits(&self) -> Value {
        self.stands(json!({"asked": true})).await
    }

    async fn stands(&self, asked: Value) -> Value {
        let said = tokio::time::timeout(ANSWERING, self.call("status", asked)).await;
        if let Ok(Ok(said @ Value::Object(_))) = said {
            return said;
        }
        let mut said = self.keys();
        for (key, one) in [
            ("attached", json!(0)),
            ("clients", json!([])),
            ("slot", json!(self.slot)),
            ("pending", json!([])),
            ("flows", json!([])),
            ("calls", json!([])),
        ] {
            said.insert(key.to_owned(), one);
        }
        for key in [
            "state",
            "run",
            "epic_kind",
            "flow",
            "epic",
            "chat",
            "task",
            "ended",
            "budget",
            "usage",
        ] {
            said.insert(key.to_owned(), Value::Null);
        }
        Value::Object(said)
    }

    /// Lets every frontend go, and answers how many: 409 where it has gone itself.
    pub async fn detach_all(&self) -> Result<u64, RpcError> {
        let said = tokio::time::timeout(ANSWERING, self.call("detach_all", json!({}))).await;
        let said = said.map_err(|_| RpcError::internal("the host does not answer"))??;
        Ok(said["let_go"].as_u64().unwrap_or(0))
    }

    /// Has nobody attach to it any more.
    pub(super) fn closes(&self) {
        self.closing.fetch_add(1, Ordering::Relaxed);
    }

    /// Takes back one [`Hosts::closes`], where it is not to close after all.
    pub fn stays(&self) {
        self.closing.fetch_sub(1, Ordering::Relaxed);
    }

    pub(super) fn is_closing(&self) -> bool {
        self.closing.load(Ordering::Relaxed) > 0
    }

    /// Tells it to close, once.
    pub(super) fn tells_to_close(&self) {
        if !self.told.swap(true, Ordering::Relaxed) {
            let _ = self.peer.notify("close", json!({}));
        }
    }

    /// Tells it to close, and waits until it has heard.
    pub async fn hears_to_close(&self) {
        self.tells_to_close();
        // It takes what it is told in order, but takes nothing more once it cannot write: an
        // answer to this has it have taken that.
        let _ = self.call("status", json!({})).await;
        self.peer.close();
    }

    /// Closes the host, which then goes: by force, where it has not within a while.
    pub fn stop(self: &Arc<Self>) {
        self.closes();
        self.tells_to_close();
        let hosted = self.clone();
        tokio::spawn(async move {
            let pid = hosted.said["pid"].as_i64().unwrap_or(0) as i32;
            let gone = || !hosted.runs();
            stopping::forces(gone, |how| starting::signal(pid, how)).await;
        });
    }

    /// Whether its runner still runs, and not another started on its record since.
    fn runs(&self) -> bool {
        starting::running(&self.record)
            && starting::recorded(&self.record)["pid"] == self.said["pid"]
    }

    pub(super) fn forget(&self, sub: &Subscription) {
        let mut subs = lock(&self.subs);
        if subs.get(&sub.tag).is_some_and(|one| one.is(sub)) {
            subs.remove(&sub.tag);
        }
    }

    async fn call(&self, method: &str, params: Value) -> Result<Value, RpcError> {
        self.peer
            .call(method, params)
            .await
            .map_err(|why| match why {
                // It never went, so it was never carried out.
                CallError::Unsent => RpcError::conflict(CLOSED),
                // It may have been carried out, which is said apart.
                CallError::Closed => RpcError::with_data(409, CLOSED, json!({"lost": true})),
                CallError::Refused(why) => RpcError::conflict(
                    why.message
                        .strip_prefix("Something went wrong here: ")
                        .unwrap_or(&why.message),
                ),
            })
    }
}

/// A word as a shell reads it back, quoted only where it has to be.
fn quoted(word: &str) -> String {
    let plain = |one: char| one.is_ascii_alphanumeric() || "@%_+=:,./-".contains(one);
    if !word.is_empty() && word.chars().all(plain) {
        return word.to_owned();
    }
    format!("'{}'", word.replace('\'', r#"'"'"'"#))
}

/// What a host answered without its `ok`; refused with the code and data it says, 409 without.
pub(super) fn accepted(answer: Value) -> Result<Value, RpcError> {
    let Value::Object(mut answer) = answer else {
        return Err(RpcError::conflict("no answer"));
    };
    if answer.shift_remove("ok") == Some(json!(true)) {
        return Ok(Value::Object(answer));
    }
    Err(RpcError {
        code: answer.get("code").and_then(Value::as_i64).unwrap_or(409),
        message: answer
            .get("why")
            .and_then(Value::as_str)
            .filter(|why| !why.is_empty())
            .unwrap_or("refused")
            .to_owned(),
        data: answer.remove("data").filter(Value::is_object),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_word_is_quoted_where_a_shell_needs_it() {
        for (word, said) in [
            ("/work/a-b_c.d", "/work/a-b_c.d"),
            ("", "''"),
            ("/my work", "'/my work'"),
            ("it's", r#"'it'"'"'s'"#),
            ("/caf\u{e9}", "'/caf\u{e9}'"),
        ] {
            assert_eq!(quoted(word), said);
        }
    }

    #[test]
    fn what_a_host_answers_is_taken_or_refused() {
        let took = accepted(json!({"ok": true, "run": 3}));
        assert_eq!(took.unwrap(), json!({"run": 3}));
        for (answer, code, why, data) in [
            (json!("nothing"), 409, "no answer", None),
            (json!({"ok": false}), 409, "refused", None),
            (json!({"ok": false, "why": "no"}), 409, "no", None),
            (
                json!({"ok": false, "why": "no", "code": 503, "data": {"unreadable": true}}),
                503,
                "no",
                Some(json!({"unreadable": true})),
            ),
        ] {
            let said = accepted(answer).unwrap_err();
            assert_eq!(
                (said.code, said.message.as_str(), said.data),
                (code, why, data)
            );
        }
    }
}
