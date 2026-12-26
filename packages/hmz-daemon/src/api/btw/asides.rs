//! The asides of one workspace, and the daemon's frontends of the hosts they are asked on.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::{mpsc, watch};
use tokio::time::Instant;

use super::asking::{Asking, Sides};
use super::following::Following;
use super::link::{Linked, Reaching};
use super::past::Past;
use super::prompts::Snapshot;
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::seam::run::mono;
use crate::session::lock;

/// How long a host nothing is asked on, and no aside is open on, stays attached to.
const LINGER: Duration = Duration::from_secs(60);
const LOOKS: Duration = Duration::from_secs(1);
/// How long attaching waits for a host to have told its run so far.
const PATIENCE: Duration = Duration::from_secs(10);
/// How many questions and answers of one aside are kept.
const SAID: usize = 200;

/// One aside, by the name a client gave it.
struct Aside {
    name: String,
    to: String,
    /// The epic or chat it is about, as it was named, or "" for the one in view.
    epic: String,
    /// The slot of the host it is asked on.
    slot: String,
    /// What it is about, where no host holds that.
    past: Option<Past>,
    asking: Asking,
    said: Mutex<Exchanged>,
}

#[derive(Default)]
struct Exchanged {
    /// The question being answered.
    question: Option<String>,
    said: VecDeque<Value>,
}

/// The daemon's frontend of one slot's host, and what that host told it.
struct Front {
    attaching: Arc<tokio::sync::Mutex<()>>,
    link: Option<Arc<dyn Linked>>,
    /// How many times it was attached, which tells what one attachment is told from the next's.
    attached: u64,
    following: Following,
    /// Whether the host has told its run so far: a run starting after that is a new one.
    live: bool,
    /// Whether attaching waits for nothing more.
    settled: watch::Sender<bool>,
    used: Instant,
}

impl Front {
    fn new() -> Self {
        Self {
            attaching: Arc::default(),
            link: None,
            attached: 0,
            following: Following::default(),
            live: false,
            settled: watch::Sender::new(false),
            used: Instant::now(),
        }
    }

    fn linked(&self) -> Option<Arc<dyn Linked>> {
        self.link.clone().filter(|one| !one.is_gone())
    }
}

#[derive(Default)]
struct State {
    fronts: HashMap<String, Front>,
    /// In the order they were opened.
    asides: Vec<Arc<Aside>>,
}

impl State {
    fn front(&mut self, slot: &str) -> &mut Front {
        self.fronts
            .entry(slot.to_owned())
            .or_insert_with(Front::new)
    }
}

/// The asides of one workspace.
pub struct Asides {
    named: String,
    places: Places,
    reach: Arc<dyn Reaching>,
    state: Mutex<State>,
}

impl Asides {
    pub fn new(named: &str, places: Places, reach: Arc<dyn Reaching>) -> Arc<Self> {
        Arc::new(Self {
            named: named.to_owned(),
            places,
            reach,
            state: Mutex::default(),
        })
    }

    #[cfg(test)]
    pub fn places(&self) -> &Places {
        &self.places
    }

    /// The asides about one epic or chat, in the order they were opened.
    pub fn listed(&self, epic: &str) -> Vec<Value> {
        let state = lock(&self.state);
        let about = state.asides.iter().filter(|one| one.epic == epic);
        about
            .map(|one| {
                let said = lock(&one.said);
                json!({
                    "aside": one.name, "to": one.to,
                    "question": said.question.as_deref().unwrap_or(""), "said": said.said,
                })
            })
            .collect()
    }

    /// Closes one aside by its name, or every one.
    pub async fn leave(self: &Arc<Self>, name: Option<&str>) {
        let left: Vec<_> = {
            let mut state = lock(&self.state);
            let left = |one: &mut Arc<Aside>| name.is_none_or(|name| one.name == name);
            state.asides.extract_if(.., left).collect()
        };
        let shuts = left.iter().map(|one| self.shuts(one));
        futures_util::future::join_all(shuts).await;
    }

    async fn shuts(self: &Arc<Self>, one: &Arc<Aside>) {
        if let Some(side) = one.asking.close() {
            self.beside(one).closes(&side).await;
        }
    }

    fn beside(self: &Arc<Self>, one: &Arc<Aside>) -> Beside {
        Beside(self.clone(), one.clone())
    }

    /// Asks one question in an aside, opened on session `to` of `epic` where there is none of
    /// that name.
    pub async fn ask(
        self: &Arc<Self>,
        name: &str,
        to: &str,
        epic: &str,
        question: &str,
    ) -> RpcResult {
        let found = lock(&self.state)
            .asides
            .iter()
            .find(|one| one.name == name)
            .cloned();
        let one = match found {
            Some(one) => one,
            None if !is_session(to) => {
                let why = "A side question is asked of a session, as <agent>/<n>.";
                return Err(RpcError::bad_request(why));
            }
            None => self.opens(name, to, epic).await?,
        };
        {
            let mut said = lock(&one.said);
            if said.question.is_some() {
                let why = "btw is still answering the last question asked of it.";
                return Err(RpcError::conflict(why));
            }
            said.question = Some(question.to_owned());
        }
        let answered = match self.attached(&one.slot).await {
            Ok(_) => {
                let run = self.stands(&one);
                one.asking.ask(&self.beside(&one), question, &run).await
            }
            Err(why) => Err(why),
        };
        let answered = answered.and_then(|answer| match answer.as_str() {
            "" => Err(RpcError::new(502, "The agent returned no answer.")),
            _ => Ok(json!({
                "aside": name, "to": one.to, "question": question, "answer": answer,
            })),
        });
        lock(&self.state).front(&one.slot).used = Instant::now();
        let unsaid = {
            let mut said = lock(&one.said);
            said.question = None;
            if let Ok(answer) = &answered {
                said.said.push_back(answer.clone());
                if said.said.len() > SAID {
                    said.said.pop_front();
                }
            }
            said.said.is_empty()
        };
        if unsaid {
            // One whose first question failed holds its host for nothing.
            lock(&self.state)
                .asides
                .retain(|kept| !Arc::ptr_eq(kept, &one));
            self.shuts(&one).await;
        }
        answered
    }

    fn stands(&self, one: &Aside) -> Snapshot {
        if let Some(past) = &one.past {
            return past.snapshot().clone();
        }
        let mut state = lock(&self.state);
        state
            .front(&one.slot)
            .following
            .snapshot(&self.named, mono())
    }

    /// Opens an aside, on the host that holds its epic, or on the workspace's own for one no
    /// host holds: 404 for a session it did not open.
    async fn opens(
        self: &Arc<Self>,
        name: &str,
        to: &str,
        epic: &str,
    ) -> Result<Arc<Aside>, RpcError> {
        let held = match epic {
            "" => Some(String::new()),
            epic => self.reach.holding(&self.named, epic).await,
        };
        let mut found = None;
        if let Some(slot) = held {
            self.attached(&slot).await?;
            let known = lock(&self.state).front(&slot).following.knows(to);
            if !known && epic.is_empty() {
                return Err(RpcError::not_found(format!(
                    "{to} has no conversation to ask"
                )));
            }
            found = known.then_some(slot);
        }
        let (slot, past) = match found {
            Some(slot) => (slot, None),
            None => {
                let (places, named) = (self.places.clone(), epic.to_owned());
                let read = tokio::task::spawn_blocking(move || Past::find(&places, &named));
                let past = read
                    .await
                    .map_err(|why| RpcError::internal(why.to_string()))??;
                past.opening(to)?;
                self.attached("").await?;
                (String::new(), Some(past))
            }
        };
        let one = Arc::new(Aside {
            name: name.to_owned(),
            to: to.to_owned(),
            epic: epic.to_owned(),
            slot,
            past,
            asking: Asking::new(to),
            said: Mutex::default(),
        });
        let mut state = lock(&self.state);
        // Two asked for at once under one name are one.
        if let Some(first) = state.asides.iter().find(|had| had.name == name) {
            return Ok(first.clone());
        }
        state.asides.push(one.clone());
        Ok(one)
    }

    /// The daemon's frontend of a slot's host, attached where it is not, once that has told its
    /// run so far.
    async fn attached(self: &Arc<Self>, slot: &str) -> Result<Arc<dyn Linked>, RpcError> {
        let attaching = lock(&self.state).front(slot).attaching.clone();
        let _attaching = attaching.lock().await;
        {
            let mut state = lock(&self.state);
            let front = state.front(slot);
            front.used = Instant::now();
            if let Some(link) = front.linked() {
                return Ok(link);
            }
        }
        let (heard, hears) = mpsc::unbounded_channel();
        let link = self.reach.attach(&self.named, slot, heard).await?;
        let (attached, mut settled, before) = {
            let mut state = lock(&self.state);
            let front = state.front(slot);
            let before = front.link.take();
            let attached = front.attached + 1;
            *front = Front {
                attaching: attaching.clone(),
                link: Some(link.clone()),
                attached,
                ..Front::new()
            };
            (attached, front.settled.subscribe(), before)
        };
        if before.is_some() {
            // What the last attachment held on the host went with it, whether or not that was
            // read yet.
            self.closed(slot);
        }
        let (held, named) = (Arc::downgrade(self), slot.to_owned());
        tokio::spawn(follows(held.clone(), named.clone(), attached, hears));
        let _ = tokio::time::timeout(PATIENCE, settled.wait_for(|one| *one)).await;
        tokio::spawn(lingers(held, named, attached));
        Ok(link)
    }

    /// Takes one message of a host, or None once it has gone without a word, and says whether
    /// there is more to come.
    fn told(&self, slot: &str, attached: u64, message: Option<&Value>) -> bool {
        let kind = message.map_or("gone", |one| one["type"].as_str().unwrap_or(""));
        let (over, _link) = {
            let mut state = lock(&self.state);
            let front = state.front(slot);
            if front.attached != attached {
                return false;
            }
            let new = kind == "started" && front.live;
            front.live |= kind == "live";
            if matches!(kind, "live" | "gone") {
                front.settled.send_replace(true);
            }
            if let Some(message) = message {
                front.following.told(message);
            }
            let mut link = None;
            if kind == "gone" {
                // Nothing of a host that went is kept but how many times it was attached to.
                link = front.link.take();
                *front = Front {
                    attaching: front.attaching.clone(),
                    attached,
                    ..Front::new()
                };
            }
            (new || kind == "gone", link)
        };
        if over {
            self.closed(slot);
        }
        kind != "gone"
    }

    /// Lets go of the side conversations a host closed, as a new run started on it or it went:
    /// with them go the asides about the run it was going, and one about an earlier run opens
    /// another when it is asked next.
    fn closed(&self, slot: &str) {
        let mut state = lock(&self.state);
        state.asides.retain(|one| {
            if one.slot != slot {
                return true;
            }
            if one.past.is_some() {
                one.asking.forget();
            } else {
                one.asking.close();
            }
            one.past.is_some()
        });
    }
}

/// Whether a text is a session's name, `<agent>/<n>`.
fn is_session(to: &str) -> bool {
    to.split_once('/').is_some_and(|(agent, number)| {
        !agent.is_empty()
            && !agent.contains(super::prompts::is_space)
            && !number.starts_with('0')
            && !number.is_empty()
            && number.bytes().all(|one| one.is_ascii_digit())
    })
}

/// Follows what one attachment is told until it is over.
async fn follows(
    held: Weak<Asides>,
    slot: String,
    attached: u64,
    mut hears: mpsc::UnboundedReceiver<Value>,
) {
    loop {
        let message = hears.recv().await;
        let Some(held) = held.upgrade() else {
            return;
        };
        if !held.told(&slot, attached, message.as_ref()) {
            return;
        }
    }
}

/// Lets a host go once nothing has been asked on it, nor any aside open on it, for a while.
async fn lingers(held: Weak<Asides>, slot: String, attached: u64) {
    loop {
        tokio::time::sleep(LOOKS).await;
        let Some(held) = held.upgrade() else {
            return;
        };
        let mut state = lock(&held.state);
        let holds = state.asides.iter().any(|one| one.slot == slot);
        let front = state.front(&slot);
        if front.attached != attached || front.linked().is_none() {
            return;
        }
        if holds {
            front.used = Instant::now();
        }
        if front.used.elapsed() < LINGER {
            continue;
        }
        let link = front.link.take();
        drop(state);
        if let Some(link) = link {
            link.drops();
        }
        return;
    }
}

/// What opens the side conversations of one aside.
struct Beside(Arc<Asides>, Arc<Aside>);

impl Beside {
    async fn asks(&self, does: &str, mut said: Map<String, Value>) -> RpcResult {
        said.insert("do".into(), json!(does));
        let link = self.0.attached(&self.1.slot).await?;
        link.ask(said).await
    }
}

#[async_trait]
impl Sides for Beside {
    fn known(&self) -> bool {
        let Self(asides, one) = self;
        let mut state = lock(&asides.state);
        one.past.is_some() || state.front(&one.slot).following.knows(&one.to)
    }

    async fn opens(&self, fork: bool) -> Result<(String, bool), RpcError> {
        let one = &self.1;
        let mut said = match &one.past {
            Some(past) => past.opening(&one.to)?,
            None => [("key".to_owned(), json!(one.to))].into_iter().collect(),
        };
        if fork {
            said.insert("fork".into(), json!(true));
        } else {
            said.shift_remove("recall");
            said.shift_remove("kept");
        }
        let opened = self.asks("aside", said).await?;
        let side = opened["side"].as_str().unwrap_or("").to_owned();
        Ok((side, opened["forked"] == true))
    }

    async fn turn(&self, side: &str, prompt: &str) -> Result<String, RpcError> {
        let said = json!({"side": side, "prompt": prompt});
        let said = said.as_object().cloned().unwrap_or_default();
        let answered = self.asks("aside", said).await?;
        Ok(answered["answer"].as_str().unwrap_or("").to_owned())
    }

    async fn closes(&self, side: &str) {
        let link = lock(&self.0.state).front(&self.1.slot).linked();
        if let Some(link) = link {
            let said = json!({"do": "unaside", "side": side});
            let _ = link
                .ask(said.as_object().cloned().unwrap_or_default())
                .await;
        }
    }
}
