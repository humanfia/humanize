//! One connection to the controller, and what arrives on it unasked.
//!
//! What was started is told of by a subscription's name, `sub`, which the answer to the call
//! that started it gives; the first of it may arrive before whoever called has looked.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};

use crate::wire::fault::{Fault, code};
use crate::wire::peer::{Call, Peer, PeerConfig, Serve};
use serde_json::{Map, Value, json};
use tokio::net::UnixStream;
use tokio::sync::mpsc::UnboundedSender;

use crate::seam::reach::{Answers, Asked};
use crate::session::lock;

/// What a caller is told: what happened, and with what.
pub type Told = (String, Value);

/// How many subscriptions nobody has followed yet are kept, the newest.
const EARLY: usize = 256;
/// The longest line of a flow's worker, or answered to one, in bytes.
const FLOW_LINE: usize = 65_536;

/// The parameters and answers that name something of one connection's, which is gone with it.
/// A callbacks handle is not among them, for no controller gives one another gave: its session
/// remembers those it opened. Nor is a grant, which a worker names to its own machine.
pub(super) const HANDLES: [&str; 7] = ["anchor", "exec", "flow", "home", "sub", "tunnel", "turn"];

/// A connection, which closes once it is dropped.
pub struct Link {
    pub peer: Peer,
    heard: Arc<Heard>,
}

#[derive(Default)]
struct Heard {
    /// Which of its session's connections it is.
    number: u64,
    state: Mutex<State>,
}

#[derive(Default)]
struct State {
    closed: bool,
    following: HashMap<String, UnboundedSender<Told>>,
    early: VecDeque<(String, Vec<Told>)>,
    /// The subscription of each thing started here.
    subs: HashMap<String, String>,
    answering: HashMap<String, Arc<dyn Answers>>,
}

impl Link {
    pub fn new(stream: UnixStream, number: u64) -> Self {
        let heard = Arc::new(Heard {
            number,
            state: Mutex::default(),
        });
        let (from, to) = stream.into_split();
        Self {
            peer: Peer::new(from, to, PeerConfig::SESSION, heard.clone()),
            heard,
        }
    }

    /// Which of its session's connections it is.
    pub fn number(&self) -> u64 {
        self.heard.number
    }

    /// Whether a handle, as it was handed out, is one of this connection.
    pub fn holds(&self, handle: &str) -> bool {
        spelled(handle).1 == self.heard.number
    }

    /// Spells the handles of a call as this connection gave them, or answers the first that is
    /// of one before it.
    pub fn spells(&self, params: &mut Value) -> Result<(), String> {
        for name in HANDLES {
            let Some(Value::String(said)) = params.get_mut(name) else {
                continue;
            };
            if !self.holds(said) {
                return Err(said.clone());
            }
            *said = spelled(said).0.to_owned();
        }
        Ok(())
    }

    /// Takes in what a call answered, and spells its handles as they are handed out.
    pub fn answered(&self, said: &mut Value) {
        if let Some(sub) = said["sub"].as_str().map(str::to_owned) {
            let mut state = lock(&self.heard.state);
            for name in ["exec", "flow", "tunnel", "turn"] {
                if let Some(one) = said[name].as_str() {
                    state.subs.insert(one.to_owned(), sub.clone());
                }
            }
        }
        for name in HANDLES {
            if let Some(Value::String(one)) = said.get_mut(name) {
                *one = handed(one, self.heard.number);
            }
        }
    }

    /// Tells of a subscription, or of what was started under one, from its first to its last.
    pub fn follow(&self, handle: &str, to: UnboundedSender<Told>) {
        let mut state = lock(&self.heard.state);
        let named = spelled(handle).0;
        let sub = state.subs.get(named).cloned();
        let sub = sub.unwrap_or_else(|| named.to_owned());
        let at = state.early.iter().position(|one| one.0 == sub);
        let early = at.and_then(|at| state.early.remove(at));
        for one in early.into_iter().flat_map(|one| one.1) {
            let last = is_last(&one);
            let _ = to.send(one);
            if last {
                return state.subs.retain(|_, one| *one != sub);
            }
        }
        if state.closed {
            let _ = to.send(closed());
            return;
        }
        state.following.insert(sub, to);
    }

    /// Ends what is told of a handle: nothing more of it will come.
    pub fn ends(&self, handle: &str) {
        let mut state = lock(&self.heard.state);
        let Some(sub) = state.subs.remove(spelled(handle).0) else {
            return;
        };
        state.early.retain(|one| one.0 != sub);
        if let Some(to) = state.following.remove(&sub) {
            let _ = to.send(closed());
        }
    }

    /// Answers the lines sent for a callbacks handle, unless the connection has closed.
    pub fn answers(&self, handle: &str, answering: Arc<dyn Answers>) -> bool {
        let mut state = lock(&self.heard.state);
        if !state.closed {
            state.answering.insert(handle.to_owned(), answering);
        }
        !state.closed
    }

    pub fn forgets(&self, handle: &str) {
        lock(&self.heard.state).answering.remove(handle);
    }
}

impl Drop for Link {
    fn drop(&mut self) {
        self.peer.close();
    }
}

/// What whoever follows is told where the rest will not come.
pub fn closed() -> Told {
    ("closed".to_owned(), json!({}))
}

/// A handle as it is handed out: a controller started after another may give the same name
/// again, and then it says of which connection it is.
fn handed(handle: &str, number: u64) -> String {
    match number {
        0 => handle.to_owned(),
        _ => format!("{handle}~{number}"),
    }
}

/// A handle as its connection gave it, and which connection that was.
fn spelled(handle: &str) -> (&str, u64) {
    let split = handle.rsplit_once('~');
    let split = split.and_then(|(given, number)| Some((given, number.parse().ok()?)));
    split.unwrap_or((handle, 0))
}

fn is_last((method, params): &Told) -> bool {
    match method.as_str() {
        "exec.exited" | "flows.exited" | "turns.exited" => true,
        "tunnel.data" => params["eof"] == true,
        _ => false,
    }
}

impl Heard {
    fn told(&self, method: String, mut params: Map<String, Value>) {
        let Some(Value::String(sub)) = params.get("sub").cloned() else {
            return;
        };
        params.insert("sub".to_owned(), handed(&sub, self.number).into());
        let told = (method, Value::Object(params));
        let mut state = lock(&self.state);
        if !state.following.contains_key(&sub) {
            match state.early.iter_mut().find(|one| one.0 == sub) {
                Some(early) => early.1.push(told),
                None => state.early.push_back((sub, vec![told])),
            }
            if state.early.len() > EARLY {
                state.early.pop_front();
            }
            return;
        }
        let last = is_last(&told);
        // One who stopped following is still where the rest of it goes, to be dropped.
        let _ = state.following[&sub].send(told);
        if last {
            state.following.remove(&sub);
            state.subs.retain(|_, one| *one != sub);
        }
    }

    /// Answers a line sent back by a turn or a flow, in a task of its own: the reader never
    /// waits.
    fn asked(&self, call: Call) {
        let flow = call.method == "flows.callback";
        let text = |name: &str| call.params.get(name).and_then(Value::as_str).unwrap_or("");
        if flow && text("line").len() > FLOW_LINE {
            let why = format!("flows.callback payload exceeds {FLOW_LINE} bytes.");
            return call.fail(Fault::new(code::TOO_LARGE, why));
        }
        let of = text(if flow { "flow" } else { "turn" });
        let asked = Asked {
            of: handed(of, self.number),
            kind: if flow { "flow" } else { text("kind") }.to_owned(),
            line: text("line").to_owned(),
            cancelled: call.cancelled.clone(),
        };
        let answering = lock(&self.state).answering.get(text("callbacks")).cloned();
        let Some(answering) = answering else {
            let why = match flow {
                true => "There is no such flow callbacks handle here.",
                false => "There is no such callbacks handle here.",
            };
            return call.fail(Fault::new(code::NOT_FOUND, why));
        };
        tokio::spawn(async move { call.settled(answer(&*answering, asked, flow).await) });
    }
}

async fn answer(answering: &dyn Answers, asked: Asked, flow: bool) -> Result<Value, Fault> {
    let said = answering.answer(asked).await.map_err(|why| {
        let why = match flow {
            true => format!("The flow callback could not answer: {why}"),
            false => format!("The flow could not answer: {why}"),
        };
        Fault::new(500, why)
    })?;
    match said {
        Some(line) if flow && line.len() > FLOW_LINE => {
            let why = format!("flows.callback response exceeds {FLOW_LINE} bytes.");
            Err(Fault::new(code::TOO_LARGE, why))
        }
        Some(line) => Ok(json!({ "line": line })),
        None => Ok(json!({})),
    }
}

impl Serve for Heard {
    fn serve(&self, call: Call) {
        match call.method.as_str() {
            "callbacks.call" | "flows.callback" if call.id.is_some() => self.asked(call),
            _ if call.id.is_none() => {
                let mut call = call;
                let params = std::mem::take(&mut call.params);
                self.told(call.method.clone(), params);
            }
            method => {
                let why = format!("There is no method {method}.");
                call.fail(Fault::new(code::METHOD_NOT_FOUND, why));
            }
        }
    }

    fn closed(&self) {
        let mut state = lock(&self.state);
        state.closed = true;
        state.answering.clear();
        for (_, to) in state.following.drain() {
            let _ = to.send(closed());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_handle_says_which_connection_it_is_of() {
        for number in [0, 1, 27] {
            assert_eq!(spelled(&handed("exec-3", number)), ("exec-3", number));
        }
        assert_eq!(handed("exec-3", 0), "exec-3");
        assert_eq!(spelled("a~b"), ("a~b", 0));
    }
}
