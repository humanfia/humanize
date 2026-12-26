//! One epic subscription: a frontend this daemon attached to a host for one session.

use std::sync::{Arc, Mutex, MutexGuard, OnceLock};
use std::time::Duration;

use serde_json::{Value, json};

use super::figures::Figures;
use super::{Hosted, Hosts};
use crate::rpc::RpcError;
use crate::seam::run::mono;
use crate::session::{Session, lock};

/// How often the figures of an epic are sent, at most.
const FIGURING: Duration = Duration::from_secs(1);
/// Why an epic-scoped Ai-chan's subscription ends once another epic starts on its host.
const OUT_OF_SCOPE: &str = "out of Ai-chan's scope";

type Ending = Box<dyn FnOnce() + Send>;

/// One frontend attached for one session. What its host tells it waits until the client has
/// been answered with its `sub`, so that it never hears of one before it knows it.
pub struct Subscription {
    pub session: Arc<Session>,
    /// Its name in that session.
    pub sub: String,
    pub hosted: Arc<Hosted>,
    /// What the host's link names it by.
    pub tag: String,
    client: OnceLock<String>,
    /// The start its starter attached with and reserved, until its `epic.start` asks it.
    pub attempt: Mutex<String>,
    state: Mutex<State>,
}

#[derive(Default)]
struct State {
    open: bool,
    gone: bool,
    held: Vec<Value>,
    ending: Vec<Ending>,
    /// Those of the epic told here, where its client asked for them.
    figures: Option<Figures>,
}

impl Subscription {
    /// One of a session's, not attached yet, `figured` where its client asked for figures.
    pub fn new(
        hosts: &Hosts,
        session: Arc<Session>,
        hosted: Arc<Hosted>,
        figured: bool,
    ) -> Arc<Self> {
        let sub = session.numbered();
        let made = Arc::new(Self {
            tag: format!("{:x}/{sub}", Arc::as_ptr(&session) as usize),
            hosted,
            sub: sub.clone(),
            client: OnceLock::new(),
            attempt: Mutex::default(),
            state: Mutex::new(State {
                figures: figured.then(|| hosts.figures()),
                ..State::default()
            }),
            session,
        });
        lock(&made.session.subs).insert(sub, made.clone());
        made
    }

    pub fn is(&self, other: &Self) -> bool {
        std::ptr::eq(self, other)
    }

    pub fn is_gone(&self) -> bool {
        lock(&self.state).gone
    }

    /// Its client id, or "" until the host gave one.
    pub fn client(&self) -> &str {
        self.client.get().map_or("", String::as_str)
    }

    pub(super) fn is_client(self: &Arc<Self>, client: &str) {
        let _ = self.client.set(client.to_owned());
        // Ended as it attached, so that nothing has let the host's frontend go yet.
        if self.is_gone() {
            self.hosted.detach(client);
        }
    }

    /// Sends what the host told it so far, now that its client knows its `sub`.
    pub fn opened(self: &Arc<Self>) {
        let mut state = lock(&self.state);
        state.open = true;
        let held = std::mem::take(&mut state.held);
        if state.gone {
            // Ended meanwhile, which is the last of what is told.
            for message in held {
                self.tells(message);
            }
            drop(state);
            return self.unlisted();
        }
        for message in held {
            self.sends(&mut state, message);
        }
        let figured = state.figures.is_some() && !state.gone;
        self.settles(state);
        if figured {
            tokio::spawn(self.clone().figures());
        }
    }

    /// Sends the figures of the epic as they change, for as long as this is open.
    async fn figures(self: Arc<Self>) {
        let mut last = None;
        loop {
            {
                let mut state = lock(&self.state);
                if state.gone {
                    return;
                }
                let said = state.figures.as_mut().and_then(|one| one.said(mono()));
                if let Some(said) = said.filter(|one| last.as_ref() != Some(one)) {
                    last = Some(said.clone());
                    self.sends(&mut state, said);
                }
            }
            tokio::time::sleep(FIGURING).await;
        }
    }

    /// Whether a message says another epic than the one it is held to has started.
    fn strays(&self, message: &Value) -> bool {
        let reach = self.session.reach.as_ref();
        let epic = message["epic"].as_str().unwrap_or("");
        message["type"] == "run"
            && !epic.is_empty()
            && reach.is_some_and(|one| one.scope == "epic" && one.epic.as_deref() != Some(epic))
    }

    /// Takes one message the host told this frontend.
    pub fn told(&self, message: Value) {
        let mut state = lock(&self.state);
        if state.gone {
            return;
        }
        if state.open && self.strays(&message) {
            drop(state);
            return self.end(OUT_OF_SCOPE);
        }
        if let Some(figures) = &mut state.figures {
            figures.follows(&message, mono());
        }
        if state.open {
            self.sends(&mut state, message);
        } else {
            state.gone = message["type"] == "gone";
            state.held.push(message);
            if state.gone {
                self.lets_go(state);
            }
            return;
        }
        self.settles(state);
    }

    /// Ends it, telling the session why once that knows its `sub`, and lets the host's frontend
    /// go.
    pub fn end(&self, why: &str) {
        self.ends(why, true);
    }

    pub(super) fn ends(&self, why: &str, detaching: bool) {
        let mut state = lock(&self.state);
        if state.gone {
            return;
        }
        let gone = json!({"type": "gone", "why": why});
        if state.open {
            self.sends(&mut state, gone);
            self.settles(state);
        } else {
            state.held.push(gone);
            state.gone = true;
            self.lets_go(state);
        }
        if detaching && !self.client().is_empty() {
            self.hosted.detach(self.client());
        }
    }

    /// Ends it silently, its session gone or never answered with its `sub`, and lets the host's
    /// frontend go.
    pub fn dropped(&self) {
        let mut state = lock(&self.state);
        state.held.clear();
        if std::mem::replace(&mut state.gone, true) {
            drop(state);
            return self.unlisted();
        }
        self.settles(state);
        if !self.client().is_empty() {
            self.hosted.detach(self.client());
        }
    }

    /// Does `then` while it is held open, and has `ending` told once it ends: 409 where it has.
    pub(super) fn holding(
        &self,
        then: impl FnOnce() -> Result<(), RpcError>,
        ending: Ending,
    ) -> Result<(), RpcError> {
        let mut state = lock(&self.state);
        if state.gone {
            return Err(RpcError::conflict("This frontend has gone."));
        }
        then()?;
        state.ending.push(ending);
        Ok(())
    }

    /// Sends one message, in the order told; `gone` is the last.
    fn sends(&self, state: &mut State, message: Value) {
        if state.gone {
            return;
        }
        state.gone = message["type"] == "gone";
        self.tells(message);
    }

    fn tells(&self, message: Value) {
        let said = json!({"sub": self.sub, "message": message});
        self.session.tell("epic.event", said);
    }

    /// Takes it off its session and its host, where it has just ended.
    fn settles(&self, state: MutexGuard<'_, State>) {
        if state.gone {
            self.lets_go(state);
            self.unlisted();
        }
    }

    /// Takes it off its session.
    fn unlisted(&self) {
        let mut subs = lock(&self.session.subs);
        if subs.get(&self.sub).is_some_and(|one| one.is(self)) {
            subs.remove(&self.sub);
        }
    }

    /// Takes one that has just ended off its host, and says so to who waits for that.
    fn lets_go(&self, mut state: MutexGuard<'_, State>) {
        state.figures = None;
        let ending = std::mem::take(&mut state.ending);
        drop(state);
        self.hosted.forget(self);
        for one in ending {
            one();
        }
    }
}
