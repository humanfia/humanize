//! What a run asks whoever is outside it, who may answer, and who is away.

mod fits;
#[cfg(test)]
mod tests;

use std::sync::{Arc, Weak};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::{oneshot, watch};

use super::lines::{Line, OUTWORLDER, TO_CHAT};
use super::runs::wall;
use super::{By, Done, Host, No, State, members};
use crate::seam::Failure;
use crate::seam::run::{Ask, Checks, Face, Outworlder};
use crate::session::lock;

/// A page a run has its questions answered in, by its hash.
pub(super) struct Mounted {
    html: String,
    title: String,
}

/// One question a run has stopped on.
pub(super) struct Question {
    pub id: String,
    pub run: u64,
    pub role: String,
    pub text: String,
    pub options: Vec<String>,
    /// When it was asked, in epoch seconds.
    pub at: f64,
    /// Whether it asks what to say next, which any line waiting answers, rather than something
    /// only an answer does.
    pub listens: bool,
    key: String,
    shaped: Shaped,
    settles: Option<oneshot::Sender<Option<String>>>,
    /// Closed once it waits no longer.
    waits: watch::Sender<()>,
}

/// How long a flow has to say whether an answer is one: whatever else the frontend that gave it
/// asks waits behind that.
const CHECKING: Duration = Duration::from_secs(30);

/// What a question is asked in beyond its text.
#[derive(Default)]
pub(super) struct Shaped {
    pub schema: Option<Value>,
    pub context: Vec<Value>,
    pub face: String,
    pub session: String,
    /// What says whether an answer is one, where that is not for the schema alone to say.
    pub checks: Option<Arc<dyn Checks>>,
}

impl Question {
    pub fn mode(&self) -> &'static str {
        if self.listens { "listen" } else { "ask" }
    }
}

/// What a line typed at a question answers: the option it numbers, or the line itself.
pub(super) fn chosen(options: &[String], typed: &str) -> String {
    let said = typed.trim();
    let numbers = said.bytes().all(|one| one.is_ascii_digit());
    let at = said.parse::<usize>().ok().filter(|_| numbers);
    let option = at.and_then(|at| options.get(at.checked_sub(1)?));
    match option {
        Some(option) if !options.iter().any(|one| one == said) => option.clone(),
        _ => typed.to_owned(),
    }
}

/// An answer as it is recorded: each secret of a value of a schema written `***`.
fn unsecret(text: &str, schema: Option<&Value>) -> String {
    let (Some(schema), Ok(value)) = (schema, serde_json::from_str::<Value>(text)) else {
        return text.to_owned();
    };
    let hidden = hide(value, &node_of(schema, schema, 0), schema);
    hmz_wire::pyjson::dumps(&hidden, hmz_wire::pyjson::Style::TEXT)
}

/// A schema with its reference followed and what it is where it is not null taken in.
fn node_of(node: &Value, root: &Value, depth: u32) -> Map<String, Value> {
    let Some(held) = node.as_object().filter(|_| depth < 64) else {
        return Map::new();
    };
    let named = held.get("$ref").and_then(Value::as_str);
    if let Some(name) = named.and_then(|one| one.strip_prefix("#/$defs/")) {
        return node_of(&root["$defs"][name], root, depth + 1);
    }
    let branches = held.get("anyOf").and_then(Value::as_array);
    let branch = branches.into_iter().flatten();
    let branch = branch.filter(|one| one.is_object());
    let mut held = held.clone();
    if let Some(one) = branch.into_iter().find(|one| one["type"] != "null") {
        held.extend(node_of(one, root, depth + 1));
    }
    held
}

fn is_secret(node: &Map<String, Value>) -> bool {
    let extra = node
        .get("json_schema_extra")
        .and_then(|one| one.get("hmz:widget"));
    let widget = node.get("hmz:widget").or(extra);
    widget == Some(&json!("secret")) || node.get("format") == Some(&json!("password"))
}

fn hide(said: Value, node: &Map<String, Value>, root: &Value) -> Value {
    let Value::Object(mut said) = said else {
        return said;
    };
    let properties = node.get("properties").and_then(Value::as_object);
    for (name, raw) in properties.into_iter().flatten() {
        let Some(value) = said.get_mut(name) else {
            continue;
        };
        let field = node_of(raw, root, 0);
        *value = if is_secret(&field) || raw.as_object().is_some_and(is_secret) {
            json!("***")
        } else {
            hide(value.take(), &field, root)
        };
    }
    Value::Object(said)
}

fn misfit(message: &str) -> No {
    misfits(vec![json!({"path": [], "message": message})])
}

/// Refuses an answer with every way it does not fit, of which there is one at least.
fn misfits(errors: Vec<Value>) -> No {
    let first = errors[0]["message"].as_str().unwrap_or("");
    No {
        why: format!("the answer does not fit: {first}"),
        code: Some(400),
        data: Some(json!({ "errors": errors })),
    }
}

impl State {
    fn name_of(&self, client: &str) -> String {
        let found = self.frontends.values().find(|one| one.client == client);
        found.map_or(client, |one| &one.name).to_owned()
    }

    fn is_mine(&self, client: &str, role: &str) -> bool {
        self.claims.get(role).is_none_or(|owner| *owner == client)
    }

    /// Whether a frontend may speak for a role: its claimant, or anybody where nobody claims it.
    pub fn may(&self, client: &str, role: &str) -> Result<(), No> {
        match self.claims.get(role).and_then(Value::as_str) {
            Some(owner) if owner != client => {
                Err(No::new(format!("{role} is {}'s", self.name_of(owner))))
            }
            _ => Ok(()),
        }
    }

    /// Whether nobody is there to answer as a role. Of a chat, that is only once it has folded.
    fn nobody(&self, role: &str) -> bool {
        if self.going().is_some_and(super::Run::is_chat) {
            return self.folded;
        }
        let of = self.away_of.get(role).and_then(Value::as_bool);
        of.unwrap_or(self.away_all)
    }

    /// Whether the run asking is still the one going, and somebody is there for it.
    fn is_live(&self, run: u64, role: &str) -> bool {
        self.current == Some(run) && !self.closed && !self.nobody(role)
    }

    fn shaped(&self, one: &Question) -> Map<String, Value> {
        let face = (!one.shaped.face.is_empty()).then(|| {
            let mounted = self.faces.get(&one.shaped.face);
            let title = mounted.map_or("", |one| &one.title);
            json!({"hash": one.shaped.face, "title": title})
        });
        members(json!({
            "schema": one.shaped.schema, "context": one.shaped.context, "face": face,
            "session": one.shaped.session,
        }))
    }

    fn about(&self, one: &Question) -> Map<String, Value> {
        let mut said = members(json!({
            "run": one.run, "question": one.id, "role": one.role, "text": one.text,
            "options": one.options, "mode": one.mode(), "key": one.key,
        }));
        said.extend(self.shaped(one));
        said
    }

    pub fn snap_claims(&mut self) {
        self.snap("claims", json!({ "claims": self.claims }));
        // And who each question waiting is for, which is what a claim changes.
        self.snap_pending();
    }

    pub fn snap_pending(&mut self) {
        // And the turn of a chat, which a question between turns is the end of.
        self.snap_run();
        let pending = self.questions.iter().map(|one| {
            let mut said = self.about(one);
            said.insert("owner".into(), json!(self.claims.get(&one.role)));
            Value::Object(said)
        });
        let pending: Vec<_> = pending.collect();
        self.snap("pending", json!({ "pending": pending }));
    }

    /// Answers everything a run listens for that a line waiting does, the oldest line first. In
    /// a chat, whose every line is said to it, any does; of a flow's roles, one said to it or
    /// at large.
    pub fn listened(&mut self) {
        while self.hears() {}
    }

    /// Answers one question with a line, and says whether one was.
    fn hears(&mut self) -> bool {
        let chat = self.going().is_some_and(super::Run::is_chat) || self.slot.starts_with("ai:");
        let listening = self.questions.iter().filter(|one| one.listens);
        let found = listening.into_iter().find_map(|asked| {
            let to = format!("{OUTWORLDER}{}", asked.role);
            let answers = |one: &Line| {
                (chat || one.to.is_empty() || one.to == to)
                    && self.is_mine(&one.client, &asked.role)
            };
            let at = self.queue.iter().position(answers)?;
            let held = self.is_held_back(Some(&self.queue[at]), answers);
            (!held).then(|| (asked.id.clone(), at))
        });
        if let Some((id, at)) = found
            && let Some(line) = self.queue.remove(at)
        {
            self.claimed_lines.insert(line.id);
            self.answers(&id, &line.text, &line.by, &line.client);
            self.snap_waiting();
            return true;
        }
        false
    }

    /// Takes an answer for a question.
    pub fn answers(&mut self, id: &str, text: &str, by: &str, client: &str) {
        let Some(at) = self.questions.iter().position(|one| one.id == id) else {
            return;
        };
        let mut asked = self.questions.remove(at);
        self.answered.insert(asked.id.clone(), by.to_owned());
        let said = json!({
            "run": asked.run, "question": asked.id, "role": asked.role, "by": by,
            "client": client, "text": unsecret(text, asked.shaped.schema.as_ref()),
        });
        self.records("answered", said);
        self.snap_pending();
        if asked.listens {
            // Whatever turn this starts is this answer's.
            self.handed = true;
        }
        if let Some(settles) = asked.settles.take() {
            let _ = settles.send((!text.is_empty()).then(|| text.to_owned()));
        }
    }

    /// Takes back every question that is `of` these, nobody being left to answer it.
    fn withdraws(&mut self, why: &str, of: impl Fn(&Question) -> bool) {
        let (gone, kept): (Vec<_>, Vec<_>) = std::mem::take(&mut self.questions)
            .into_iter()
            .partition(of);
        self.questions = kept;
        for one in gone {
            let said = json!({"run": one.run, "question": one.id, "why": why});
            self.records("withdrawn", said);
            self.snap_pending();
        }
    }

    /// Takes back every question one run is waiting on, the run being over.
    pub fn releases(&mut self, run: u64) {
        self.withdraws("over", |one| one.run == run);
    }

    /// Says who is away, and takes back every question of a role that is.
    pub fn goes_away(&mut self) {
        let said = json!({"all": self.away_all, "of": self.away_of});
        self.snap("away", said);
        let mut roles: Vec<String> = self.questions.iter().map(|one| one.role.clone()).collect();
        roles.retain(|one| self.nobody(one));
        self.withdraws("away", |one| roles.contains(&one.role));
        self.wakes();
    }

    /// The question waiting that a frontend may answer, or why there is none.
    fn answerable(&self, by: &By, id: &str) -> Result<&Question, No> {
        let Some(asked) = self.questions.iter().find(|one| one.id == id) else {
            return Err(No::new(match self.answered.get(id) {
                Some(by) => format!("already answered by {by}"),
                None => format!("no question {id} is waiting"),
            }));
        };
        self.may(&by.client, &asked.role)?;
        Ok(asked)
    }
}

const NOTHING: &str = "an answer says something";

/// What an answer is given as.
enum Given<'a> {
    Text(&'a str),
    Value(&'a Value),
}

/// What an answer comes to: text as the flow gets it, or a value to be checked.
enum Answer {
    Text(String),
    Value(Value),
}

impl<'a> Given<'a> {
    fn read(said: &'a Map<String, Value>) -> Result<Self, No> {
        let of = |name: &str| said.get(name).filter(|one| !one.is_null());
        match (of("text"), of("value")) {
            (Some(_), Some(_)) => Err(No::new("an answer is text or a value, not both")),
            (None, Some(value)) => Ok(Self::Value(value)),
            (text, None) => match text.and_then(Value::as_str) {
                Some(text) if !text.is_empty() => Ok(Self::Text(text)),
                _ => Err(No::new(NOTHING)),
            },
        }
    }

    /// What it comes to for one question, whose form says how it is read.
    fn answers(&self, asked: &Question) -> Result<Answer, No> {
        match (self, asked.shaped.schema.is_some()) {
            (Self::Text(text), false) => Ok(Answer::Text(chosen(&asked.options, text))),
            (Self::Text(text), true) => serde_json::from_str(text)
                .map(Answer::Value)
                .map_err(|_| misfit("the answer is not JSON")),
            (Self::Value(value), true) => Ok(Answer::Value((*value).clone())),
            (Self::Value(Value::String(text)), false) if text.is_empty() => Err(No::new(NOTHING)),
            (Self::Value(Value::String(text)), false) => Ok(Answer::Text(text.clone())),
            (Self::Value(_), false) => Err(misfit("text is expected")),
        }
    }
}

/// A question waited on, taken back where the wait is given up.
struct Waited<'a>(&'a Host, String);

impl Drop for Waited<'_> {
    fn drop(&mut self) {
        lock(&self.0.state).withdraws("over", |one| one.id == self.1);
    }
}

impl Host {
    /// Puts one question to every frontend, and waits for its answer: None where nobody gives
    /// one, or the run or the role has gone.
    ///
    /// One that says no `listens` is answered by the next line where it has no options and no
    /// turn is open, and by an answer alone elsewhere.
    pub(super) async fn waits(
        &self,
        run: u64,
        role: &str,
        text: &str,
        options: &[String],
        listens: Option<bool>,
        shaped: Shaped,
    ) -> Option<String> {
        let (settles, answer) = oneshot::channel();
        let id = {
            let mut state = lock(&self.state);
            if !state.is_live(run, role) {
                return None;
            }
            let going = state.going()?;
            if listens == Some(true) && going.ending {
                // An empty next message was said already, which this wait is answered by.
                return None;
            }
            let working: Vec<&str> = going
                .seats
                .iter()
                .filter(|one| one.working)
                .map(|one| one.key.as_str())
                .collect();
            let listens = listens.unwrap_or(options.is_empty() && working.is_empty());
            // The conversation whose turn it stopped, where only one has a turn open to be it.
            let key = match working[..] {
                [key] => key.to_owned(),
                _ => String::new(),
            };
            state.asking += 1;
            let asked = Question {
                id: format!("q{}", state.asking),
                run,
                role: role.to_owned(),
                text: text.to_owned(),
                options: options.to_vec(),
                at: wall(),
                listens,
                key,
                shaped,
                settles: Some(settles),
                waits: watch::Sender::new(()),
            };
            let (id, said) = (asked.id.clone(), state.about(&asked));
            state.questions.push(asked);
            state.records("asked", Value::Object(said));
            state.snap_pending();
            state.listened();
            id
        };
        let _waited = Waited(self, id);
        answer.await.ok().flatten()
    }

    pub(super) async fn answer(&self, by: &By, said: &Map<String, Value>) -> Done {
        let id = said.get("question").and_then(Value::as_str).unwrap_or("");
        let (answer, schema, checks, mut waits) = {
            let state = lock(&self.state);
            if state.slot.starts_with("chat:") {
                return Err(No::new(TO_CHAT));
            }
            let given = Given::read(said)?;
            let asked = state.answerable(by, id)?;
            let shaped = &asked.shaped;
            (
                given.answers(asked)?,
                shaped.schema.clone(),
                shaped.checks.clone(),
                asked.waits.subscribe(),
            )
        };
        let answer = match answer {
            Answer::Text(text) => text,
            Answer::Value(value) => {
                // The flow's own check takes however long it does, so not under the lock.
                let wrong = match (checks, schema) {
                    (Some(checks), _) => tokio::select! {
                        biased;
                        wrong = checks.check(&value) => wrong,
                        // Answered or withdrawn: said below.
                        _ = waits.changed() => Ok(Vec::new()),
                        () = tokio::time::sleep(CHECKING) => {
                            return Err(misfit("the flow did not say in time whether it does"));
                        }
                    },
                    (None, Some(schema)) => Ok(fits::misfits(&value, &schema)),
                    (None, None) => Ok(Vec::new()),
                };
                let wrong = wrong.map_err(|why| misfit(&why.message))?;
                if !wrong.is_empty() {
                    return Err(misfits(wrong));
                }
                hmz_wire::pyjson::dumps(&value, hmz_wire::pyjson::Style::TEXT)
            }
        };
        let mut state = lock(&self.state);
        // It may have been answered by somebody else, or withdrawn, meanwhile.
        state.answerable(by, id)?;
        state.answers(id, &answer, &by.name, &by.client);
        Ok(Map::new())
    }

    pub(super) fn face(&self, said: &Map<String, Value>) -> Done {
        let hash = said.get("hash").and_then(Value::as_str).unwrap_or("");
        let state = lock(&self.state);
        match state.faces.get(hash) {
            Some(one) => Ok(members(json!({"html": one.html, "title": one.title}))),
            None => Err(No::with(404, format!("no face {hash}"))),
        }
    }

    pub(super) fn claim(&self, by: &By, said: &Map<String, Value>) -> Done {
        let role = said.get("role").and_then(Value::as_str).unwrap_or("");
        if role.is_empty() {
            return Err(No::new("a role to claim is named"));
        }
        let mut state = lock(&self.state);
        if said.get("take") != Some(&json!(true)) {
            state.may(&by.client, role)?;
        }
        state.claims.insert(role.to_owned(), json!(by.client));
        state.snap_claims();
        state.listened();
        Ok(Map::new())
    }

    pub(super) fn release(&self, by: &By, said: &Map<String, Value>) -> Done {
        let role = said.get("role").and_then(Value::as_str).unwrap_or("");
        let mut state = lock(&self.state);
        if state.claims.get(role) != Some(&json!(by.client)) {
            let role = if role.is_empty() { "that" } else { role };
            return Err(No::new(format!("{role} is not yours to release")));
        }
        state.claims.shift_remove(role);
        state.snap_claims();
        state.listened();
        Ok(Map::new())
    }

    pub(super) fn afk(&self, by: &By, said: &Map<String, Value>) -> Done {
        let Some(on) = said.get("on").and_then(Value::as_bool) else {
            return Err(No::new("afk is on or off"));
        };
        let role = said.get("role").and_then(Value::as_str).unwrap_or("");
        let mut state = lock(&self.state);
        if role.is_empty() {
            // Every role this frontend may speak for: those somebody else holds stay as they
            // were.
            let mut of = Map::new();
            for (claimed, owner) in &state.claims {
                if *owner != by.client {
                    let was = state.away_of.get(claimed).cloned();
                    of.insert(claimed.clone(), was.unwrap_or(json!(state.away_all)));
                }
            }
            state.away_of = of;
            state.away_all = on;
        } else {
            state.may(&by.client, role)?;
            state.away_of.insert(role.to_owned(), json!(on));
        }
        state.goes_away();
        Ok(Map::new())
    }
}

/// Whoever is at any frontend attached, to the flow they are outside of.
pub(super) struct Outside {
    pub host: Weak<Host>,
    pub run: u64,
}

fn away() -> Failure {
    Failure::new("OutworlderAway", "nobody is there to answer")
}

impl Outside {
    async fn asks(
        &self,
        ask: Ask,
        role: &str,
        checks: Option<Arc<dyn Checks>>,
    ) -> Result<Value, Failure> {
        let host = self.host.upgrade().ok_or_else(away)?;
        let valued = ask.schema.is_some();
        let shaped = Shaped {
            schema: ask.schema,
            context: ask.context,
            face: ask.face,
            session: ask.session,
            checks,
        };
        let listens = valued.then_some(false);
        let said = host.waits(self.run, role, &ask.prompt, &[], listens, shaped);
        let said = said.await.ok_or_else(away)?;
        if !valued {
            return Ok(Value::String(said));
        }
        serde_json::from_str(&said).map_err(|why| Failure::new("InternalError", why.to_string()))
    }
}

#[async_trait]
impl Outworlder for Outside {
    fn away_for(&self, role: &str) -> bool {
        let host = self.host.upgrade();
        host.is_none_or(|host| {
            let state = lock(&host.state);
            let of = state.away_of.get(role).and_then(Value::as_bool);
            of.unwrap_or(state.away_all)
        })
    }

    async fn run(&self, ask: Ask, role: &str) -> Result<Value, Failure> {
        self.asks(ask, role, None).await
    }

    async fn checked(
        &self,
        ask: Ask,
        role: &str,
        checks: Arc<dyn Checks>,
    ) -> Result<Value, Failure> {
        self.asks(ask, role, Some(checks)).await
    }

    fn show(&self, context: Vec<Value>, session: &str, role: &str) {
        let Some(host) = self.host.upgrade() else {
            return;
        };
        let mut state = lock(&host.state);
        if state.is_live(self.run, role) {
            let said = json!({
                "run": self.run, "role": role, "session": session, "context": context,
            });
            state.records("shown", said);
        }
    }

    fn mount(&self, face: Face) {
        if let Some(host) = self.host.upgrade() {
            let mounted = Mounted {
                html: face.html,
                title: face.title,
            };
            lock(&host.state).faces.insert(face.hash, mounted);
        }
    }
}
