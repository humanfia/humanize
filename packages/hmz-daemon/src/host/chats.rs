//! What is asked of the chat a host holds: started, spoken to, set, moved and stopped.

use std::sync::{Arc, Weak};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::lines::NATIVE;
use super::questions::{Shaped, chosen};
use super::runs::{Driven, Starting};
use super::{Done, Host, No, State, members};
use crate::aichan::role;
use crate::chat::{self, FOLDED, Kind, RESERVED};
use crate::seam::run::{ChatChange, ChatSpec, Chatting, Person, mono};
use crate::session::lock;

/// The role the person of a chat is outside it as.
const PERSON: &str = "human";
/// How long a chat started is waited for until it has a name.
const NAMING: Duration = Duration::from_secs(30);
/// How long an environment a chat is moved to is waited for.
const MOVING: Duration = Duration::from_secs(120);

const ENDED: &str = "this chat has ended; carry it on with chat.start";
const NONE: &str = "no chat is going here";

/// The person a chat here is had with: whoever is at any frontend attached.
struct Talker {
    host: Weak<Host>,
    run: u64,
}

#[async_trait]
impl Person for Talker {
    async fn next(&self, answered: &str) -> String {
        let Some(host) = self.host.upgrade() else {
            return String::new();
        };
        let shaped = Shaped::default();
        let said = host.waits(self.run, PERSON, answered, &[], Some(true), shaped);
        said.await.unwrap_or_default()
    }

    async fn ask(&self, question: &str, options: &[String]) -> Option<String> {
        let host = self.host.upgrade()?;
        let shaped = Shaped::default();
        host.waits(self.run, PERSON, question, options, Some(false), shaped)
            .await
    }

    fn shell(&self, command: &str, out: &str, err: &str, status: i32) {
        let Some(host) = self.host.upgrade() else {
            return;
        };
        let mut state = lock(&host.state);
        if state.closed || state.current != Some(self.run) {
            return;
        }
        let seat = state.going().and_then(|run| run.seats.last());
        let key = seat.map_or(String::new(), |one| one.key.clone());
        let said = json!({
            "run": self.run, "key": key, "command": command, "out": out, "err": err,
            "status": status,
        });
        state.records("shell", said);
    }
}

impl State {
    /// The chat going here, or why there is none to say anything to.
    fn chatting(&self) -> Result<(u64, Arc<dyn Chatting>), No> {
        if self.folded {
            return Err(No::with(409, FOLDED));
        }
        let going = self.going();
        let chat = going.and_then(|run| Some((run.number, run.driven.chat()?.clone())));
        let had = self.slot.starts_with("chat:") && self.numbered > 0;
        chat.ok_or_else(|| No::with(409, if had { ENDED } else { NONE }))
    }

    /// The assistant of the chat going, as it was last carried on.
    fn assistant(&self) -> &str {
        let agents = self.going().and_then(|run| run.started.get("agents"));
        let named = agents.and_then(|one| one["assistant"].as_str());
        named.unwrap_or("")
    }

    /// Refuses what a start says to the chat going, unless it still stands by, carried on with
    /// nothing said.
    fn stands_by(&self, chat: &Arc<dyn Chatting>) -> Result<(), No> {
        let run = self.going().ok_or_else(|| No::with(409, NONE))?;
        if run.started.get("task") == Some(&json!("")) && !run.spoken && !run.ending {
            return Ok(());
        }
        let at = chat.at().unwrap_or_default();
        let name = at.file_name().unwrap_or_default().to_string_lossy();
        Err(No::with(400, format!("{name} is going on already")))
    }

    /// Ends the chat going as an empty next message does: now where it is between turns, and
    /// else after the one it is in.
    fn chat_ends(&mut self, run: u64, by: &str, client: &str) {
        if let Some(run) = self.going_mut() {
            run.ending = true;
        }
        let asked = self.questions.iter();
        let asked = asked.filter(|one| one.run == run && one.listens);
        let asked: Vec<String> = asked.map(|one| one.id.clone()).collect();
        for id in asked {
            self.answers(&id, "", by, client);
        }
        self.wakes();
    }
}

fn text<'a>(said: &'a Map<String, Value>, name: &str) -> Option<&'a str> {
    said.get(name).and_then(Value::as_str)
}

fn given(said: &Map<String, Value>, name: &str) -> Option<String> {
    text(said, name).map(str::to_owned)
}

impl Host {
    /// Does what `do` asks of the chat here, for a frontend or for the daemon.
    pub(super) async fn chats(
        self: &Arc<Self>,
        by: &str,
        client: &str,
        said: &Map<String, Value>,
    ) -> Done {
        match text(said, "do").unwrap_or("") {
            "start" => self.chat_start(by, client, said).await,
            "say" => self.chat_say(by, client, said).await,
            "commands" => self.chat_commands().await,
            "set" => self.chat_set(said).await,
            "agent" => self.chat_agent(said).await,
            "move" => self.chat_move(said).await,
            "stop" => self.chat_stop(),
            does => Err(No::new(format!("no such request: chat.{does}"))),
        }
    }

    /// Starts a chat here, or carries one on, and answers it with its slot and its name.
    async fn chat_start(
        self: &Arc<Self>,
        by: &str,
        client: &str,
        said: &Map<String, Value>,
    ) -> Done {
        let (workspace, slot) = {
            let state = lock(&self.state);
            (state.workspace.clone(), state.slot.clone())
        };
        let checked = chat::checked(&self.places, workspace.as_ref(), said)?;
        let ai = slot.starts_with("ai:");
        let number = {
            let mut state = lock(&self.state);
            if ai && (!client.is_empty() || !said.get("ai").is_some_and(Value::is_object)) {
                // Her conversation is the daemon's to start, with the reach it keeps for it.
                return Err(No::with(409, "an Ai-chan host has her own conversation"));
            }
            if state.closed {
                return Err(No::with(409, "this host has closed"));
            }
            if !ai && !slot.starts_with("chat:") {
                let slot = if slot.is_empty() {
                    "the workspace"
                } else {
                    &slot
                };
                return Err(No::with(400, format!("{slot} is not a chat slot.")));
            }
            if state.folded {
                return Err(No::with(409, FOLDED));
            }
            if state.current.is_some() || state.starting || state.numbered > 0 {
                return Err(No::with(409, format!("a chat is already going on {slot}")));
            }
            state.starting = true;
            state.numbered + 1
        };
        let starting = Starting(self, String::new());
        let role = match said.get("ai").and_then(Value::as_object).filter(|_| ai) {
            Some(reach) => {
                let scratch = text(said, "scratch").unwrap_or("");
                Some(Arc::new(role(&self.places, &slot, reach, scratch)?))
            }
            None => None,
        };
        let person = Arc::new(Talker {
            host: Arc::downgrade(self),
            run: number,
        });
        let flows = match checked.task.trim_start().starts_with('$') {
            true => self
                .flow_names()
                .await
                .into_iter()
                .map(|one| one.0)
                .collect(),
            false => Vec::new(),
        };
        let at = workspace.clone();
        let resumed = checked.resume.as_ref().and_then(|one| one.file_name());
        let resumed = resumed.map(|one| one.to_string_lossy().into_owned());
        let spec = ChatSpec {
            workspace: workspace.into(),
            agent: checked.agent.clone(),
            task: checked.task.clone(),
            resume: checked.resume,
            prefer: checked.prefer,
            permission: checked.permission,
            worktree: checked.worktree,
            env: checked.env,
            flows,
            role,
        };
        let run = self.runs.chat(spec, person).map_err(|why| {
            let mut no = No::from(why);
            no.code.get_or_insert(400);
            no
        })?;
        let started = members(json!({
            "run": number, "kind": run.kind(), "flow": "", "ref": "", "task": checked.task,
            "by": by, "client": client, "roles": ["assistant"], "names": {},
            "outworlders": [], "agents": {"assistant": checked.agent}, "envs": {},
            "params": null, "budget": null, "profile_flow": false,
            "profile_environment": false, "backup": [], "resume": resumed, "began": mono(),
            "at": super::runs::wall(),
        }));
        self.begins(starting, number, Driven::Chat(run.clone()), started)?;
        let mut answer = members(json!({"run": number, "chat": self.named(number).await?}));
        if said.get("remember") == Some(&json!(true)) {
            // Once the start is taken, so that one refused leaves the agent there was.
            let kept = chat::remember(&self.places, at.as_ref(), &checked.agent);
            if let Err(why) = kept {
                eprintln!("hmz-daemon: the agent of {at} cannot be remembered: {why}");
            }
        }
        answer.insert("slot".into(), json!(slot));
        Ok(answer)
    }

    /// A chat started, by its name once it has one; "" where it ended or was slow without. One
    /// that was refused ended before its record was made, and its start is refused with why.
    async fn named(&self, number: u64) -> Result<String, No> {
        let mut spoke = lock(&self.state).spoke.subscribe();
        let named = async {
            loop {
                if let Some(run) = lock(&self.state).held.get(&number) {
                    if let Some(at) = run.driven.running().at() {
                        let name = at.file_name().unwrap_or_default();
                        return Ok(name.to_string_lossy().into_owned());
                    }
                    if !run.going {
                        let Some(why) = run.failed.clone() else {
                            return Ok(String::new());
                        };
                        let mut no = No::from(why);
                        no.code.get_or_insert(400);
                        let last = no.why.trim().lines().last().unwrap_or("it failed");
                        no.why = last.to_owned();
                        return Err(no);
                    }
                }
                if spoke.changed().await.is_err() {
                    return Ok(String::new());
                }
            }
        };
        let named = tokio::time::timeout(NAMING, named).await;
        named.unwrap_or_else(|_| Ok(String::new()))
    }

    /// Says one line to the chat: the next message, an answer, or the end of it.
    async fn chat_say(self: &Arc<Self>, by: &str, client: &str, said: &Map<String, Value>) -> Done {
        let Some(typed) = text(said, "text") else {
            return Err(No::with(400, "a line is text"));
        };
        let mut line = typed.trim();
        let first = said.get("first").and_then(Value::as_object);
        let (number, chat, standing) = {
            let mut state = lock(&self.state);
            let (number, chat) = state.chatting()?;
            let run = state.going().ok_or_else(|| No::with(409, NONE))?;
            // Whether it stands by, carried on with nothing said: what is said now carries it
            // on.
            let standing = run.started.get("task") == Some(&json!("")) && !run.spoken;
            if let Some(first) = first {
                // The message that carries on a chat standing by, handed here by `chat.start`:
                // once, and as that start set it.
                state.stands_by(&chat)?;
                if text(first, "agent") != Some(state.assistant()) {
                    // Another agent's to go on with: this host ends as it was, for a new one.
                    line = "";
                }
            }
            if line.is_empty() {
                state.chat_ends(number, by, client);
                return Ok(match first {
                    None => Map::new(),
                    Some(_) => members(json!({"ended": true})),
                });
            }
            (number, chat, standing)
        };
        let (natives, listed) = match line.starts_with(['/', '$', '!', '@']) {
            true => chat.natives(),
            false => (Vec::new(), true),
        };
        let (flows, prefer) = if line.starts_with('$') {
            (self.flow_names().await, self.prefer(&chat).0)
        } else {
            (Vec::new(), "native".to_owned())
        };
        let flows: Vec<&str> = flows.iter().map(|one| one.0.as_str()).collect();
        let read = chat::resolve(line, &natives, &flows, &prefer, listed);
        // Named as typed: the sigil and the name, or the line where it is one of `!` or `@`.
        let named = match line.starts_with(['!', '@']) {
            true => line,
            false => line.split_whitespace().next().unwrap_or(""),
        };
        match &read.kind {
            Kind::Reserved => {
                let why = format!("{named} is served by the frontend, not said to the chat");
                return Err(No::with(400, why));
            }
            Kind::Flow => {
                let why = format!("{named} names a flow, which the frontend starts");
                return Err(No::with(400, why));
            }
            Kind::Refused(why) => {
                let why = format!("{named} cannot be said here: {why}");
                return Err(No::with(400, why));
            }
            Kind::Native(_) | Kind::Prose => {}
        }
        let given = first.and_then(|one| given(one, "permission"));
        if standing && let Some(held) = given.clone().or_else(|| chat.permission()) {
            // What carries it on is decided first, under the permission it is carried on with
            // and where it works now: one nothing could hold leaves it standing by as it was.
            chat.admits(&held).await.map_err(|why| {
                let mut no = No::from(why);
                no.code = Some(400);
                no
            })?;
        }
        if let Some(first) = first {
            let change = ChatChange {
                permission: given,
                prefer: text(first, "prefer").map(str::to_owned),
                agent: None,
            };
            if change != ChatChange::default() {
                chat.change(change).await?;
            }
        }
        {
            let mut state = lock(&self.state);
            if state.current != Some(number) {
                return Err(No::with(409, ENDED));
            }
            // What the assistant asked mid-turn is answered by the next thing said.
            let mut asked = state.questions.iter();
            let asked = asked.find(|one| one.run == number && !one.listens);
            if let Some(asked) = asked {
                let (id, answer) = (asked.id.clone(), chosen(&asked.options, typed));
                state.answers(&id, &answer, by, client);
                return Ok(Map::new());
            }
            if let Some(run) = state.going_mut() {
                run.spoken = true;
            }
            // A native line is a turn of its own, and never words put into the turn open.
            let to = match read.kind {
                Kind::Native(_) => NATIVE,
                _ => "",
            };
            state.queues(typed, by, client, to);
        }
        self.hands_over();
        Ok(Map::new())
    }

    /// What a line of the chat here can start with, and what its `$` names prefer.
    async fn chat_commands(&self) -> Done {
        let (_, chat) = lock(&self.state).chatting()?;
        let (natives, listed) = chat.natives();
        let mut entries: Vec<Value> = natives
            .iter()
            .map(|one| {
                json!({
                    "sigil": one.sigil, "name": one.name, "about": one.about, "how": one.how,
                    "source": "native",
                })
            })
            .collect();
        let entry = |sigil: &str, name: &str, about: &str, source: &str| json!({"sigil": sigil, "name": name, "about": about, "how": "", "source": source});
        entries.extend(RESERVED.iter().map(|name| entry("/", name, "", "hmz")));
        let flows = self.flow_names().await;
        entries.extend(flows.iter().map(|one| entry("$", &one.0, &one.1, "flow")));
        let (prefer, from) = self.prefer(&chat);
        Ok(members(json!({
            "entries": entries, "prefer": prefer, "prefer_from": from,
            "permission": chat.permission(), "listed": listed,
        })))
    }

    /// Sets the chat's own preference, its permission, or both, recorded in the chat.
    async fn chat_set(&self, said: &Map<String, Value>) -> Done {
        chat::set_refused(said)?;
        let (_, chat) = lock(&self.state).chatting()?;
        let change = ChatChange {
            permission: given(said, "permission"),
            prefer: given(said, "prefer"),
            agent: None,
        };
        if change.permission.is_some() && chat.permission().is_none() {
            let why = "an Ai-chan conversation keeps its permission";
            return Err(No::with(409, why));
        }
        chat.change(change).await?;
        Ok(Map::new())
    }

    /// Carries the chat on with another model or effort, ahead of its next turn.
    async fn chat_agent(&self, said: &Map<String, Value>) -> Done {
        let (number, chat) = lock(&self.state).chatting()?;
        let change = ChatChange {
            agent: Some(given(said, "agent").unwrap_or_default()),
            ..ChatChange::default()
        };
        chat.change(change).await?;
        let mut state = lock(&self.state);
        if let Some(run) = state.held.get_mut(&number) {
            // What a message that carries it on is told against.
            let agents = json!({"assistant": chat.agent()});
            run.started.insert("agents".into(), agents);
        }
        Ok(Map::new())
    }

    /// Moves the chat to another environment, between turns.
    async fn chat_move(self: &Arc<Self>, said: &Map<String, Value>) -> Done {
        let env =
            chat::env_spec(&self.places, said.get("env")).map_err(|why| No::with(400, why))?;
        let first = said.get("first").and_then(Value::as_object);
        let (chat, assistant) = {
            let state = lock(&self.state);
            let chat = state.chatting()?.1;
            if first.is_some() {
                state.stands_by(&chat)?;
            }
            (chat, state.assistant().to_owned())
        };
        if chat.permission().is_none() {
            let why = "an Ai-chan conversation works where it was made";
            return Err(No::with(409, why));
        }
        if !chat.between() {
            let why = "a turn is open; move the chat once it is done";
            return Err(No::with(409, why));
        }
        // A chat carried on here is moved before what it is carried on with is set: by another
        // agent, another host carries it on, and opens the environment itself.
        if first.is_some_and(|one| text(one, "agent") != Some(&assistant)) {
            return Ok(members(json!({ "env": env })));
        }
        let permission = first.and_then(|one| text(one, "permission"));
        let moving = tokio::time::timeout(MOVING, chat.relocate(&env, permission));
        let moved = moving.await.map_err(|_| {
            let why = format!("{env} did not answer, so the chat stays where it was");
            No::with(409, why)
        })?;
        let at = moved.map_err(|why| match why.code {
            Some(_) => why.into(),
            None => No::with(409, format!("The chat stays where it was: {why}")),
        })?;
        // Its panes are of where it works now.
        self.lists_envs();
        Ok(members(json!({ "env": at })))
    }

    /// Stops the chat's open turn, leaving it between turns.
    pub(super) fn chat_stop(&self) -> Done {
        let (chat, ai) = {
            let state = lock(&self.state);
            (state.chatting()?.1, state.slot.starts_with("ai:"))
        };
        if chat.interrupt() {
            return Ok(Map::new());
        }
        Err(No::with(
            409,
            match ai {
                true => "Ai-chan is not answering, so there is nothing to stop",
                false => "no turn is open, so there is nothing to stop",
            },
        ))
    }

    /// The flows on offer in this workspace, each with what it is about.
    async fn flow_names(&self) -> Vec<(String, String)> {
        let workspace = lock(&self.state).workspace.clone();
        self.runs.flows(workspace.as_ref()).await
    }

    /// What `$<name>` means in a chat where it is both, and whether the chat or the settings say.
    fn prefer(&self, chat: &Arc<dyn Chatting>) -> (String, &'static str) {
        match chat.prefer() {
            Some(own) => (own, "chat"),
            None => (chat::preferred(&self.places), "settings"),
        }
    }
}

#[cfg(test)]
mod tests;
