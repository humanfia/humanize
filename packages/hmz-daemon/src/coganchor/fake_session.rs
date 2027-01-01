//! A session of the double's.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio::sync::mpsc;

use super::failure;
use super::fake::{Asks, Does, FakeController};
use super::fake_files::bad;
use super::link::{HANDLES, Told, closed};
use super::running::ends;
use crate::seam::Failure;
use crate::seam::reach::{Answers, ControllerSession};
use crate::session::lock;

/// A session with one.
pub struct FakeSession {
    far: Arc<FakeController>,
    state: Arc<Mutex<State>>,
}

impl FakeSession {
    pub(super) fn of(far: Arc<FakeController>) -> Self {
        Self {
            far,
            state: Arc::default(),
        }
    }

    /// Ends its connection, and all that was of it.
    pub(super) fn cut(&self) {
        let mut state = lock(&self.state);
        let state = &mut *state;
        let anchors = state.anchors.drain().map(|one| one.0);
        state.gone.extend(anchors);
        for (name, going) in state.running.drain() {
            if let Some(to) = going.to {
                let _ = to.send(closed());
            }
            state.gone.insert(name);
        }
        let homes = state.homes.drain().map(|one| one.0);
        state.gone.extend(homes);
        let mut answering = lock(&self.far.answering);
        for name in state.callbacks.drain() {
            answering.remove(&name);
            state.gone.insert(name);
        }
    }
}

#[derive(Default)]
struct State {
    closed: bool,
    /// What each anchor exports.
    anchors: HashMap<String, Vec<(String, String)>>,
    /// What each command, turn, worker or tunnel tells, and what has been told already.
    running: HashMap<String, Going>,
    /// The callbacks handles opened here, and not closed.
    callbacks: HashSet<String>,
    /// The virtual homes opened here, and not closed: where each is, and the turn started there
    /// last.
    homes: HashMap<String, (String, Option<String>)>,
    /// Every handle that went with a connection.
    gone: HashSet<String>,
}

impl State {
    /// Fails where the turn started last in a home still runs.
    fn is_free(&self, last: Option<&str>) -> Result<(), Failure> {
        let turn = last.filter(|one| self.running.get(*one).is_some_and(|one| !one.ended));
        turn.map_or(Ok(()), |turn| {
            Err(Failure {
                code: Some(409),
                ..Failure::new("EnvError", format!("The turn {turn} still runs."))
            })
        })
    }
}

/// Writes for a command one thing after the other, for as long as it is not held or ended.
async fn writing(state: Arc<Mutex<State>>, name: String, all: Vec<(u8, Vec<u8>)>, code: i32) {
    /// Does something of a command that is not held, or says that it is, or that it has ended.
    fn does(state: &Mutex<State>, name: &str, does: impl FnOnce(&mut Going)) -> Option<bool> {
        let mut state = lock(state);
        let going = state.running.get_mut(name).filter(|one| !one.ended)?;
        let free = !going.held;
        if free {
            does(going);
        }
        Some(free)
    }
    for (stream, data) in all {
        tokio::task::yield_now().await;
        loop {
            match does(&state, &name, |going| going.writes(stream, &data)) {
                Some(true) => break,
                Some(false) => tokio::time::sleep(std::time::Duration::from_millis(1)).await,
                None => return,
            }
        }
    }
    if let Some(going) = lock(&state).running.get_mut(&name) {
        going.tells("exited", json!({ "exit_code": code }));
    }
}

struct Going {
    /// The anchor it is of, or "".
    anchor: String,
    prefix: &'static str,
    to: Option<mpsc::UnboundedSender<Told>>,
    waits: Vec<Told>,
    ended: bool,
    outlives: bool,
    /// Whether it reads nothing of what it is typed.
    deaf: bool,
    /// Whether nothing of what it writes is told, nor its end, and what is not.
    held: bool,
    withheld: Vec<Told>,
}

impl Going {
    fn of(params: &Value, prefix: &'static str) -> Self {
        Self {
            anchor: text(params, "anchor").to_owned(),
            prefix,
            to: None,
            waits: Vec::new(),
            ended: false,
            outlives: false,
            deaf: false,
            held: false,
            withheld: Vec::new(),
        }
    }

    fn tells(&mut self, does: &str, said: Value) {
        if self.ended {
            return;
        }
        self.ended = does == "exited" || said["eof"] == true;
        let told = (format!("{}.{does}", self.prefix), said);
        if self.held {
            return self.withheld.push(told);
        }
        self.passes(told);
        if self.ended {
            self.to = None;
        }
    }

    fn passes(&mut self, told: Told) {
        match &self.to {
            Some(to) => drop(to.send(told)),
            None => self.waits.push(told),
        }
    }

    fn holds(&mut self, held: bool) {
        self.held = held;
        if held {
            return;
        }
        for one in std::mem::take(&mut self.withheld) {
            self.passes(one);
        }
        if self.ended {
            self.to = None;
        }
    }

    fn writes(&mut self, stream: u8, data: &[u8]) {
        if !data.is_empty() {
            let data = STANDARD.encode(data);
            self.tells("output", json!({ "stream": stream, "data": data }));
        }
    }
}

fn text<'a>(params: &'a Value, name: &str) -> &'a str {
    params[name].as_str().unwrap_or_default()
}

fn unknown(kind: &str, name: &str) -> Failure {
    Failure {
        code: Some(404),
        ..Failure::new("EnvError", format!("There is no {kind} {name}."))
    }
}

impl FakeSession {
    /// A path of an anchor's on the machine itself.
    fn real(&self, params: &Value, path: &str) -> Result<String, Failure> {
        let anchor = text(params, "anchor");
        let state = lock(&self.state);
        let exports = state.anchors.get(anchor);
        let exports = exports.ok_or_else(|| unknown("anchor", anchor))?;
        let under = |named: &str| match named.trim_end_matches('/') {
            "" => Some(path.to_owned()),
            named if path == named => Some(String::new()),
            named => path
                .strip_prefix(named)
                .filter(|rest| rest.starts_with('/'))
                .map(str::to_owned),
        };
        let within = exports.iter().filter_map(|(named, real)| {
            let rest = under(named)?;
            Some((named.len(), format!("{}{rest}", real.trim_end_matches('/'))))
        });
        let (_, real) = within
            .max_by_key(|one| one.0)
            .ok_or_else(|| bad(libc::EACCES, path))?;
        Ok(if real.is_empty() {
            "/".to_owned()
        } else {
            real
        })
    }

    fn starts(&self, method: &str, params: &Value) -> Result<Value, Failure> {
        let (prefix, kind) = match method {
            "exec.start" => ("exec", "exec"),
            "turns.start" => ("turns", "turn"),
            _ => ("flows", "flow"),
        };
        let cwd = match prefix {
            "exec" => self.real(params, text(params, "cwd"))?,
            _ => text(params, "cwd").to_owned(),
        };
        let asks = Asks {
            method: method.to_owned(),
            argv: serde_json::from_value(params["argv"].clone()).unwrap_or_default(),
            cwd,
            env: serde_json::from_value(params["env"].clone()).unwrap_or_default(),
            tty: params["tty"] == true,
        };
        let mut going = Going::of(params, prefix);
        let mut writes = None;
        let mut late = None;
        if let Some(at) = params["home"]["at"].as_str().filter(|_| prefix == "turns") {
            self.enters(at)?;
        }
        let cog = &params["cog"];
        let is_told = !*lock(&self.far.untold);
        if prefix == "turns" && cog["native"] == true && !cog["fence"].is_null() && is_told {
            // The machine it runs on says so once it is up.
            let backend = if *lock(&self.far.unfenced) {
                "open"
            } else {
                "landlock"
            };
            going.tells("fenced", json!({ "backend": backend }));
        }
        let held = prefix == "flows";
        if held {
            going.tells("fenced", json!({ "backend": "open" }));
        }
        match (self.far.script)(&asks) {
            Does::Fails(errno) => {
                let program = asks.argv.first().map_or("", String::as_str);
                return Err(bad(errno, program));
            }
            Does::Echoes => {}
            Does::Outlives => going.outlives = true,
            Does::Writes(all, code) => {
                going.deaf = true;
                writes = Some((all, code));
            }
            Does::Late(until, code, stdout) => {
                going.deaf = true;
                late = Some((until, code, stdout));
            }
            Does::Ends(code, stdout, stderr) => {
                going.writes(1, &stdout);
                going.writes(2, &stderr);
                going.tells("exited", json!({ "exit_code": code }));
            }
        }
        let name = self.far.names(kind);
        {
            let mut state = lock(&self.state);
            state.running.insert(name.clone(), going);
            let at = params["home"]["at"].as_str();
            for (one, last) in state.homes.values_mut() {
                if at == Some(one.as_str()) {
                    *last = Some(name.clone());
                }
            }
        }
        if let Some((all, code)) = writes {
            tokio::spawn(writing(self.state.clone(), name.clone(), all, code));
        }
        if let Some((until, code, stdout)) = late {
            let (state, name) = (self.state.clone(), name.clone());
            tokio::spawn(async move {
                until.cancelled().await;
                if let Some(going) = lock(&state).running.get_mut(&name) {
                    going.writes(1, &stdout);
                    going.tells("exited", json!({ "exit_code": code }));
                }
            });
        }
        let mut said = json!({ "sub": name, "machine_id": "far", "uid": 1000 });
        said[kind] = name.into();
        if held {
            said["pid"] = 1.into();
            said["backend"] = "open".into();
        }
        let is_here =
            cog["target"].is_null() || (cog["native"] != true && cog["harness"].is_null());
        if let Some(pid) = *lock(&self.far.numbering)
            && prefix == "turns"
            && is_here
        {
            said["pid"] = pid.into();
        }
        let is_fenced = !params["fence"].is_null() || is_here && !cog["fence"].is_null();
        if prefix == "turns" && is_fenced && !*lock(&self.far.unfenced) {
            said["backend"] = "landlock".into();
        }
        Ok(said)
    }

    /// Fails where a turn cannot be started in the home that is there.
    fn enters(&self, at: &str) -> Result<(), Failure> {
        let state = lock(&self.state);
        let held = state.homes.values().find(|one| one.0 == at);
        let (_, last) = held.ok_or_else(|| Failure {
            code: Some(404),
            ..Failure::new("EnvError", format!("There is no home at {at}."))
        })?;
        state.is_free(last.as_deref())
    }

    /// Something done to what runs, by the last word of its method. One that has ended takes it
    /// and does nothing.
    fn does(&self, kind: &str, does: &str, params: &Value) -> Result<Value, Failure> {
        let name = text(params, kind);
        let mut state = lock(&self.state);
        let going = state.running.get_mut(name);
        let going = going.ok_or_else(|| unknown(kind, name))?;
        let data = STANDARD.decode(text(params, "data")).unwrap_or_default();
        match does {
            "stdin" if going.deaf => {}
            "stdin" => {
                going.writes(1, &data);
                if params["eof"] == true {
                    going.tells("exited", json!({ "exit_code": 0 }));
                }
            }
            "hold" => going.holds(params["held"] == true),
            "send" => {
                let eof = params["eof"] == true;
                going.tells("data", json!({ "data": text(params, "data"), "eof": eof }));
            }
            "signal" => {
                let sent = params["sig"].as_i64().unwrap_or_default() as i32;
                if ends(sent) && (sent == libc::SIGKILL || !going.outlives) {
                    going.tells("exited", json!({ "signal": sent }));
                }
            }
            "stop" => {
                // As the controller does, which knows no more of one it stopped.
                let one = state.running.remove(name).filter(|one| !one.ended);
                let mut one = one.ok_or_else(|| unknown(kind, name))?;
                one.tells("exited", json!({ "signal": libc::SIGKILL }));
            }
            _ => {}
        }
        Ok(json!({}))
    }

    fn opens(&self, params: &Value) -> Value {
        // A machine has one directory for however a path to it is spelled.
        let real = |one: &Value| crate::envs::paths::pure(text(one, "real"));
        let export = |one: &Value| (text(one, "virtual").into(), real(one));
        let exports = params["exports"].as_array().into_iter().flatten();
        let name = self.far.names("anchor");
        let mut state = lock(&self.state);
        let exports = exports.map(export).collect();
        state.anchors.insert(name.clone(), exports);
        json!({ "anchor": name, "machine_id": "far", "uid": 1000 })
    }

    fn carries(&self, method: &str, params: &Value) -> Result<Value, Failure> {
        if let Some(does) = method.strip_prefix("fs.") {
            let mut named = params.clone();
            for name in ["path", "src", "dst"] {
                if let Some(path) = params[name].as_str() {
                    named[name] = self.real(params, path)?.into();
                }
            }
            return lock(&self.far.files).does(does, &named);
        }
        match method {
            "targets.check" => Ok(json!({
                "hostname": "far", "platform": "linux", "pid": 1, "machine_id": "far",
                "uid": 1000, "exports": params["exports"], "fence": { "fs": true, "net": true },
            })),
            "fence.able" => Ok(json!({ "fs": true, "net": true })),
            "anchors.open" => Ok(self.opens(params)),
            "anchors.close" => {
                let anchor = text(params, "anchor");
                let mut state = lock(&self.state);
                let held = state.anchors.remove(anchor);
                held.ok_or_else(|| unknown("anchor", anchor))?;
                for going in state.running.values_mut() {
                    if going.anchor == anchor {
                        going.tells("exited", json!({ "signal": libc::SIGKILL }));
                    }
                }
                Ok(json!({}))
            }
            "exec.start" | "turns.start" | "flows.start" => self.starts(method, params),
            "tunnel.open" => {
                let anchor = text(params, "anchor");
                if !lock(&self.state).anchors.contains_key(anchor) {
                    return Err(unknown("anchor", anchor));
                }
                let name = self.far.names("tunnel");
                let going = Going::of(params, "tunnel");
                lock(&self.state).running.insert(name.clone(), going);
                Ok(json!({ "tunnel": name, "sub": name }))
            }
            "callbacks.open" => Ok(json!({ "callbacks": self.far.names("callbacks") })),
            "callbacks.close" => {
                let handle = text(params, "callbacks");
                if !lock(&self.state).callbacks.remove(handle) {
                    return Err(unknown("callbacks", handle));
                }
                lock(&self.far.answering).remove(handle);
                Ok(json!({}))
            }
            "homes.open" => {
                let (home, at) = (self.far.names("home"), self.far.names("/homes/hmz"));
                let mut state = lock(&self.state);
                state.homes.insert(home.clone(), (at.clone(), None));
                Ok(json!({ "home": home, "at": at }))
            }
            "homes.close" => {
                let home = text(params, "home");
                let mut state = lock(&self.state);
                let held = state.homes.get(home).ok_or_else(|| unknown("home", home))?;
                state.is_free(held.1.as_deref())?;
                state.homes.remove(home);
                Ok(json!({}))
            }
            "sessions.migrate" => Ok(json!({ "files": 0 })),
            "flows.grant_scope" => Ok(json!({
                "grant": self.far.names("grant"), "edge": "edge", "scope": "scope",
                "authority": "authority",
            })),
            _ => match method.split_once('.') {
                Some(("exec", does)) => self.does("exec", does, params),
                Some(("turns", does)) => self.does("turn", does, params),
                Some(("flows", does)) => self.does("flow", does, params),
                Some(("tunnel", does)) => self.does("tunnel", does, params),
                _ => Err(failure::unreadable(method)),
            },
        }
    }
}

#[async_trait]
impl ControllerSession for FakeSession {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        tokio::task::yield_now().await;
        if lock(&self.state).closed {
            return Err(failure::lost("The session with the controller ended."));
        }
        for name in HANDLES.iter().chain(["callbacks"].iter()) {
            let named = text(&params, name);
            if lock(&self.state).gone.contains(named) {
                let why = format!("{named} ended with the session with the controller it was of.");
                return Err(failure::lost(why));
            }
        }
        lock(&self.far.calls).push((method.to_owned(), params.clone()));
        let failing = lock(&self.far.failing)
            .get_mut(method)
            .map(VecDeque::pop_front);
        if let Some(why) = failing.flatten() {
            return Err(why);
        }
        let said = lock(&self.far.saying).get(method).cloned();
        let answer = said.map_or_else(|| self.carries(method, &params), Ok);
        let kept = lock(&self.far.keeping).get(method).cloned();
        if let Some(kept) = kept {
            kept.acquire().await.expect("never closed").forget();
        }
        answer
    }

    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<Told> {
        let (to, told) = mpsc::unbounded_channel();
        let mut state = lock(&self.state);
        let gone = state.closed || state.gone.contains(id);
        let mut waits = Vec::new();
        if let Some(going) = state.running.get_mut(id) {
            waits = std::mem::take(&mut going.waits);
            going.to = (!going.ended && !gone).then(|| to.clone());
        }
        for one in waits {
            let _ = to.send(one);
        }
        if gone {
            let _ = to.send(closed());
        }
        told
    }

    async fn answers(&self, answering: Arc<dyn Answers>) -> Result<String, Failure> {
        let said = self.call("callbacks.open", json!({})).await?;
        let handle = text(&said, "callbacks").to_owned();
        lock(&self.state).callbacks.insert(handle.clone());
        lock(&self.far.answering).insert(handle.clone(), answering);
        Ok(handle)
    }

    fn close(&self) {
        lock(&self.state).closed = true;
        self.cut();
    }
}
