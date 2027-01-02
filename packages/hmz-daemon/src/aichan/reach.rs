//! What the session of one of Ai-chan's conversations may call, and what it is told of: each
//! call by the `x-hmz-reach` and `x-hmz-writes` of its method, and by what it would really do.

use std::collections::HashSet;
use std::sync::OnceLock;

use serde_json::{Map, Value, json};

use super::store::{Entry, ident, text};
use super::{READ_ONLY, kept};
use crate::api::DaemonApp;
use crate::api::workspace::{absolute, resolved};
use crate::chat::shelf::{Shelf, ran_in};
use crate::flow_ids::FlowId;
use crate::flow_names::naming::{LOCAL, is_path, split};
use crate::flow_names::refs::Ref;
use crate::hosts::Hosted;
use crate::rpc::{RpcError, catalog};
use crate::session::{Session, lock};

/// What a conversation may reach and change, as it was made.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Reach {
    pub id: u64,
    /// Of its host, which no other conversation ever has, as one may have the id of one forgotten.
    pub slot: String,
    pub scope: String,
    /// The workspace of its host: of its scope, or the directory of hers on this machine.
    pub workspace: String,
    /// Of an `epic` scope, its name.
    pub epic: String,
    pub preset: String,
}

impl Reach {
    pub fn of(one: &Entry) -> Self {
        Self {
            id: ident(one),
            slot: text(one, "slot").to_owned(),
            scope: text(one, "scope").to_owned(),
            workspace: text(one, "workspace").to_owned(),
            epic: text(one, "epic").to_owned(),
            preset: text(one, "preset").to_owned(),
        }
    }
}

type Params = Map<String, Value>;

/// One call of a session that carries a reach, held to it.
pub struct Held<'a> {
    app: &'a DaemonApp,
    session: &'a Session,
    reach: &'a Reach,
    /// The chats of every conversation of hers, read once for the call: no reach reaches them, nor
    /// any chat where what lists them cannot be read.
    hers: OnceLock<Option<HashSet<String>>>,
}

fn said<'a>(of: &'a Value, name: &str) -> &'a str {
    of[name].as_str().unwrap_or("")
}

/// The epic, or the chat, which a reach reaches alike, that a host, a notice or a run names.
fn holds(of: &Value) -> String {
    let epic = Some(said(of, "epic")).filter(|one| !one.is_empty());
    epic.unwrap_or_else(|| said(of, "chat")).to_owned()
}

/// A workspace as a call names it, whole where it can be, else as it was said.
fn whole(named: &str) -> String {
    absolute(named).map_or_else(|_| named.to_owned(), |at| resolved(&at))
}

/// Whether what a call names a flow with has this daemon import code that is not of a flowverse
/// fetched: a repository's, an id's, a path's, or a flow of the workspace itself.
fn imports(flow: &str) -> bool {
    // An id is fetched, and what it sets up is run, as it is read.
    if FlowId::read(flow).is_some() {
        return true;
    }
    // As what loads it reads it, or it could be read as another. One that is none is refused.
    let Ok(read) = Ref::read(flow) else {
        return false;
    };
    let local = |place: &str| split(place).is_ok_and(|one| one.0 == LOCAL);
    read.url.is_some() || is_path(&read.place) || local(&read.place)
}

/// Whether a call changes something beyond what its method says it does.
fn writes(method: &str, params: &Params) -> bool {
    let text = |name: &str| params.get(name).and_then(Value::as_str).unwrap_or("");
    match method {
        // A host started, or the start of an epic reserved, as `epic.start` would.
        "epic.attach" => {
            matches!(text("slot"), "chat:" | "exec:") || params.contains_key("attempt")
        }
        // A machine reached as it is described runs what it says, as an ssh option or a docker
        // image, which only a write could have saved for it to be reached by.
        "machines.check" => params.get("config").is_some_and(|one| !one.is_null()),
        "flows.get" => imports(text("name")),
        "flows.check" | "flows.params" => imports(text("flow")),
        _ => false,
    }
}

/// Whether a parameter says anything.
fn given(one: Option<&Value>) -> bool {
    match one {
        None | Some(Value::Null | Value::Bool(false)) => false,
        Some(Value::String(one)) => !one.is_empty(),
        Some(Value::Array(one)) => !one.is_empty(),
        Some(Value::Object(one)) => !one.is_empty(),
        Some(_) => true,
    }
}

/// Each method's entry in the contract.
fn declared(method: &str) -> &'static Value {
    let methods = catalog().doc["methods"].as_array();
    let mut methods = methods.into_iter().flatten();
    methods
        .find(|one| one["name"] == method)
        .unwrap_or(&Value::Null)
}

impl<'a> Held<'a> {
    /// The reach the calls of a session are held to, or None for one that carries none.
    pub fn of(app: &'a DaemonApp, session: &'a Session) -> Option<Self> {
        let reach = session.reach.as_ref()?;
        Some(Self {
            app,
            session,
            reach,
            hers: OnceLock::new(),
        })
    }

    /// Refuses a call it does not reach.
    pub async fn admits(&self, method: &str, params: &Params) -> Result<(), RpcError> {
        match self.refusal(method, params).await {
            Some(why) => Err(RpcError::forbidden(why)),
            None => Ok(()),
        }
    }

    async fn refusal(&self, method: &str, params: &Params) -> Option<String> {
        let method_of = declared(method);
        let reached = &method_of["x-hmz-reach"];
        let mut scope = match said(reached, "scope") {
            "" => "never",
            scope => scope,
        };
        if method == "epic.attach" && params.get("scratch") == Some(&json!(true)) {
            scope = "daemon";
        }
        // An agent and a directory the call chooses, which its host confines by no reach.
        let chosen = ["runs", "recall", "kept", "cwd"];
        if method == "epic.aside" && chosen.iter().any(|one| given(params.get(*one))) {
            scope = "never";
        }
        if scope == "never" {
            return Some(format!("Ai-chan cannot call {method}."));
        }
        let host = self.host_named(reached, params);
        let slot = host.as_ref().map_or("", |one| &one.1);
        if slot.starts_with("ai:") {
            return Some("Ai-chan cannot reach an Ai-chan conversation.".to_owned());
        }
        let sub = !reached["sub"].is_null();
        let workspace = host.as_ref().and_then(|one| one.0.as_deref());
        if workspace.is_none() && sub && matches!(scope, "workspace" | "epic") {
            // A subscription that is not there, which the call is refused for as it is made.
            scope = "any";
        } else if workspace.is_none() && !reached["workspace"].is_null() {
            scope = "daemon";
        }
        let workspace = workspace.unwrap_or("");
        let out = self.out(scope, reached, params, workspace, slot).await;
        if let Some(out) = out {
            return Some(format!("{method} is out of Ai-chan's scope: {out}."));
        }
        let changes = method_of["x-hmz-writes"] != false || writes(method, params);
        (changes && self.reach.preset == READ_ONLY)
            .then(|| format!("Ai-chan is read-only, and {method} changes things."))
    }

    /// The workspace, where one is named, and the slot of the host a call names.
    fn host_named(&self, reached: &Value, params: &Params) -> Option<(Option<String>, String)> {
        let param = |name: &str| {
            let one = params.get(reached[name].as_str()?)?;
            one.as_str()
        };
        if reached["sub"].is_string() {
            let sub = lock(&self.session.subs).get(param("sub")?).cloned()?;
            let host = &sub.hosted;
            return Some((Some(host.workspace.clone()), host.slot.clone()));
        }
        Some((
            param("workspace").map(whole),
            param("slot").unwrap_or("").to_owned(),
        ))
    }

    /// What a call acts on that the reach does not reach, or None where it reaches it.
    async fn out(
        &self,
        scope: &str,
        reached: &Value,
        params: &Params,
        workspace: &str,
        slot: &str,
    ) -> Option<String> {
        let beyond = |reaches: bool, what: String| (!reaches).then_some(what);
        match scope {
            "daemon" => return beyond(self.reach.scope == "daemon", "the daemon".to_owned()),
            "workspace" => {
                let what = format!("the workspace {workspace}");
                return beyond(self.workspace(workspace), what);
            }
            "epic" => {}
            _ => return None,
        }
        if let (Some(epic), true) = (reached["epic"].as_str(), reached["sub"].is_null()) {
            let text = |name: &str| params.get(name).and_then(Value::as_str);
            // Or the chat a side question names in its place.
            let epic = text(epic).filter(|one| !one.is_empty());
            let epic = epic.or_else(|| text("chat")).unwrap_or("").to_owned();
            if epic.is_empty() && !workspace.is_empty() {
                let epic = self.held_by(workspace, slot).await;
                return beyond(self.epic(&epic, workspace), format!("the epic {epic}"));
            }
            // An epic named is reached by where it was run, not by the workspace named.
            let named = match workspace {
                "" => &self.reach.workspace,
                workspace => workspace,
            };
            if self.reach.scope == "workspace" && !self.workspace(named) {
                return Some(format!("the workspace {workspace}"));
            }
            return beyond(self.epic(&epic, ""), format!("the epic {epic}"));
        }
        let what = match slot {
            "" => format!("the host of {workspace}"),
            slot => format!("the host {slot} of {workspace}"),
        };
        beyond(self.host(workspace, slot, None).await, what)
    }

    /// The epic or the chat a host holds, or "".
    async fn held_by(&self, workspace: &str, slot: &str) -> String {
        match self.app.hosts.get(workspace, slot) {
            Some(host) => holds(&Hosted::status(&host).await),
            None => String::new(),
        }
    }

    fn workspace(&self, workspace: &str) -> bool {
        match self.reach.scope.as_str() {
            "daemon" => true,
            "workspace" => workspace == self.reach.workspace,
            _ => false,
        }
    }

    /// Whether it reaches an epic or a chat, by its name and, where known, its workspace.
    pub fn epic(&self, name: &str, workspace: &str) -> bool {
        let hers = || Some(kept(self.app).records().ok()?.into_iter().collect());
        let hers = self.hers.get_or_init(hers).as_ref();
        if name.is_empty() || hers.is_none_or(|hers| hers.contains(name)) {
            return false;
        }
        match self.reach.scope.as_str() {
            "daemon" => true,
            "epic" => name == self.reach.epic,
            _ => {
                let ran = match workspace {
                    "" => ran_in(&self.app.part::<Shelf>(), name),
                    workspace => whole(workspace),
                };
                ran == self.reach.workspace
            }
        }
    }

    /// Whether it reaches a host; `epic` the one it holds, where that is known.
    async fn host(&self, workspace: &str, slot: &str, epic: Option<String>) -> bool {
        if slot.starts_with("ai:") {
            return false;
        }
        if self.reach.scope != "epic" {
            return self.workspace(workspace);
        }
        let epic = match epic {
            Some(epic) => epic,
            None => self.held_by(workspace, slot).await,
        };
        !epic.is_empty() && epic == self.reach.epic
    }

    /// Whether it may be told of a notice, or of a host or a run going, by the host it names.
    pub async fn notice(&self, one: &Value) -> bool {
        let epic = Some(holds(one));
        self.host(said(one, "workspace"), said(one, "slot"), epic)
            .await
    }

    /// An answer with every entry it does not reach left out.
    pub async fn answered(&self, method: &str, mut answer: Value) -> Value {
        let list = match method {
            "hosts.list" => "held",
            "hosts.running" => "running",
            "workspaces.list" => "workspaces",
            "notices.list" => "notices",
            _ => return answer,
        };
        let Some(entries) = answer.get_mut(list).and_then(Value::as_array_mut) else {
            return answer;
        };
        let mut reached = Vec::new();
        for one in std::mem::take(entries) {
            let reaches = match list {
                "held" => {
                    let (workspace, slot) = (said(&one, "workspace"), said(&one, "slot"));
                    self.host(workspace, slot, None).await
                }
                "workspaces" => self.workspace(said(&one, "path")),
                _ => self.notice(&one).await,
            };
            if reaches {
                reached.push(one);
            }
        }
        *entries = reached;
        answer
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_flow_named_by_where_it_is_has_code_imported() {
        for flow in [
            "./x",
            " ./x:main",
            "/a/b",
            "~/x",
            ".",
            "git+https://example.com/x",
            "@local/x:key",
            "~",
            "\u{1c}/a/b",
            "\u{1f}@local/x",
            "\u{1d}git+https://example.com/x",
            "github.com/someone/flows/goal@main",
            "git.example/team/flows//goal:main",
            "git.example:99999/a/b",
        ] {
            assert!(imports(flow), "{flow}");
        }
        for flow in [
            "goal",
            "goal:main",
            "@theirs/x",
            "@user/x",
            "",
            ":main",
            "a#b",
            "@localx/y",
        ] {
            assert!(!imports(flow), "{flow}");
        }
    }

    #[test]
    fn what_a_call_would_do_is_what_it_writes() {
        let of = |said: Value| said.as_object().cloned().unwrap();
        assert!(writes("epic.attach", &of(json!({"slot": "exec:"}))));
        assert!(writes("epic.attach", &of(json!({"attempt": ""}))));
        assert!(!writes("epic.attach", &of(json!({"slot": "exec:0a"}))));
        assert!(writes("machines.check", &of(json!({"config": {}}))));
        assert!(!writes("machines.check", &of(json!({"config": null}))));
        assert!(writes("flows.get", &of(json!({"name": "./x"}))));
        assert!(!writes("flows.params", &of(json!({"flow": "goal"}))));
        assert!(!given(Some(&json!([]))) && !given(None) && given(Some(&json!(["x"]))));
    }
}
