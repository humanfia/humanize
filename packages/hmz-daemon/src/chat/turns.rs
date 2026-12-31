//! The conversation of a chat: its turns one after another, and what it goes on in where it is
//! moved, or given another model, effort or permission, between two of them.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::{Hook as HookKind, Moment, Verdict};
use crate::wire::harness::{How, Kept, Sigil};
use async_trait::async_trait;
use serde_json::{Map, json};
use tokio::sync::MutexGuard;
use tokio_util::sync::CancellationToken;

use super::changing::KEPT_NOUS;
use super::losing::{Opened, restarted, went};
use super::shifting::runs_at;
use super::talk::{Chat, State};
use super::telling::fails;
use super::titling::{self, Untitled};
use super::{ASSISTANT, Kind, canonical, preferred, remember, resolve, runs, shell};
use crate::epic::{Had, SESSIONS, read_chat, where_kept};
use crate::harness::known;
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Hook, HookTable, Opening, TurnRequest};
use crate::seam::record::Record;
use crate::seam::run::Person;
use crate::session::lock;

/// What a turn stopped by the person is answered with, the conversation going on.
const STOPPED: &str = "That turn was stopped.";
/// How long a driver is waited for to list the commands of its harness after a turn.
const LISTING: Duration = Duration::from_secs(5);

/// A conversation opened for the chat to go on in.
pub(super) struct Conversation {
    pub session: Arc<dyn AgentSession>,
    /// What the person is told of it ahead of its first answer, or "".
    pub says: String,
    /// Whether it carries the one before on.
    pub carries: bool,
}

/// Puts what the assistant asks mid-turn to the person.
struct Asks(Arc<dyn Person>);

#[async_trait]
impl Hook for Asks {
    async fn fire(&self, _: Arc<dyn AgentSession>, moment: Moment) -> Result<Verdict, Failure> {
        let Moment::AskUser { question, options } = moment else {
            return Err(Failure::new("InternalError", "nothing hangs there"));
        };
        let answer = self.0.ask(&question, &options).await;
        let answer = answer.filter(|one| !one.is_empty());
        Ok(Verdict::AskUser { answer })
    }
}

/// An answer, with what was said ahead of it about the conversation it is in.
pub(super) fn ahead(unkept: &str, answered: &str) -> String {
    match (unkept, answered) {
        ("", answered) => answered.to_owned(),
        (unkept, "") => unkept.to_owned(),
        (unkept, answered) => format!("{unkept}\n\n{answered}"),
    }
}

/// Whether a turn that no agent had failed for a conversation that cannot be carried on.
fn is_uncarried(why: &Failure) -> bool {
    why.kind == "SessionError" && !why.asked
}

/// The chat between the messages said to it, held from each to its answer.
struct Holding<'a> {
    chat: &'a Chat,
    busy: Option<MutexGuard<'a, ()>>,
}

impl Holding<'_> {
    /// Shows an answer and waits for the next message: meanwhile the chat may be moved.
    async fn next(&mut self, answered: &str) -> String {
        {
            let mut state = lock(&self.chat.state);
            (state.between, state.turning) = (true, None);
            state.turns += u64::from(std::mem::take(&mut state.took));
        }
        self.busy = None;
        let said = self.chat.person.next(answered).await;
        self.busy = Some(self.chat.busy.lock().await);
        said
    }
}

impl Chat {
    /// The conversation a chat's record says it goes on with, or why there is none.
    fn last(&self, story: &Had) -> (Option<Kept>, String) {
        let Some(last) = story.sessions.last() else {
            return (None, restarted("it was not kept as it stopped"));
        };
        if !known(&self.places, &last.backend).unwrap_or(false) {
            let why = format!("no harness here is called {}", last.backend);
            return (None, restarted(&why));
        }
        let kept = Kept {
            harness: canonical(&self.places, &last.backend),
            id: last.ident.clone(),
            at: where_kept(&story.at, last).to_string_lossy().into_owned(),
        };
        (Some(kept), String::new())
    }

    /// Opens a conversation of `driver` where the chat works, carrying `kept` on, held to a
    /// permission.
    pub(super) async fn opens(
        &self,
        driver: &Arc<dyn AgentDriver>,
        kept: Option<Kept>,
        permission: &str,
        regain: bool,
    ) -> Result<Arc<dyn AgentSession>, Failure> {
        let gone = || Failure::new("SessionError", "This chat has ended.");
        let (local, record, told) = {
            let mut state = lock(&self.state);
            permission.clone_into(&mut state.held_to);
            let with = (&state.local, &state.record, &state.told);
            let (Some(local), Some(record), Some(told)) = with else {
                return Err(gone());
            };
            (local.clone(), record.clone(), told.clone())
        };
        let hooks = Arc::new(HookTable::default());
        if driver.capabilities().contains("ask-user-hook") {
            let asks = Arc::new(Asks(self.person.clone()));
            hooks.set(HookKind::AskUser, Some(asks));
        }
        let takes = driver.reflective();
        let role = self.spec.role.as_ref();
        let tools = role.into_iter().flat_map(|one| &one.tools);
        let tools = tools.filter(|one| takes.contains(if one.cli { "cli" } else { "mcp" }));
        let opening = Opening {
            role: ASSISTANT.to_owned(),
            placement: local.placement(),
            permission: self.grants(permission),
            skills: Vec::new(),
            hooks,
            tools: tools.cloned().collect(),
            fork_of: None,
            carry_on: kept,
            sessions: record.path().join(SESSIONS),
            memory: None,
            watch: told,
            record,
        };
        let session = if regain {
            driver.reopen(opening).await?
        } else {
            driver.open(opening).await?
        };
        let mut opened = Opened(Some(session));
        let session = opened.0.clone().expect("just opened");
        let natives = session.natives().await;
        opened.0 = None;
        let mut state = lock(&self.state);
        state.session = Some(session.clone());
        // Those another conversation of it had stand where this one cannot say.
        if let Ok(natives) = natives {
            state.natives = natives;
        }
        Ok(session)
    }

    /// Opens a conversation carrying `kept` on, or a new one that says why where that cannot be.
    pub(super) async fn carries_on(
        &self,
        kept: Option<Kept>,
        says: String,
        permission: &str,
        regain: bool,
    ) -> Result<Conversation, Failure> {
        let driver = lock(&self.state).driver.clone();
        let driver = driver.ok_or_else(|| Failure::new("SessionError", "This chat has ended."))?;
        let carries = kept.is_some();
        let (session, says, carries) = match self.opens(&driver, kept, permission, regain).await {
            Ok(session) => (session, says, carries),
            Err(why) if !carries => return Err(why),
            Err(why) => {
                let says = ahead(&says, &restarted(&why.message));
                (
                    self.opens(&driver, None, permission, false).await?,
                    says,
                    false,
                )
            }
        };
        Ok(Conversation {
            session,
            says,
            carries,
        })
    }

    /// Opens a new conversation in place of one that could not be carried on.
    pub(super) async fn goes_anew(&self) -> Result<Arc<dyn AgentSession>, Failure> {
        let permission = lock(&self.state).permission.clone();
        let opened = self
            .carries_on(None, String::new(), &permission, false)
            .await;
        Ok(opened?.session)
    }

    /// Goes on, in a conversation opened as the chat now stands, from the last its record says it
    /// had. One that has opened none yet has none to carry on, and none lost.
    pub(super) async fn goes_on(
        &self,
        record: &Arc<dyn Record>,
        says: &str,
    ) -> Result<Conversation, Failure> {
        let (kept, why) = self.kept(record);
        let permission = lock(&self.state).permission.clone();
        self.carries_on(kept, ahead(says, &why), &permission, false)
            .await
    }

    pub(super) fn kept(&self, record: &Arc<dyn Record>) -> (Option<Kept>, String) {
        let story = read_chat(record.path()).ok().flatten();
        let story = story.filter(|one| !one.sessions.is_empty());
        story.map_or((None, String::new()), |one| self.last(&one))
    }

    /// Takes one turn, with no limit on what it spends. One that finds its conversation lost is
    /// left open, for [`Chat::renews`] to end, and so is one that finds that it `carries` on none.
    pub(super) async fn turn(
        &self,
        session: &Arc<dyn AgentSession>,
        prompt: &str,
        (native, carries): (bool, bool),
    ) -> Result<String, Failure> {
        let stops = CancellationToken::new();
        {
            let mut state = lock(&self.state);
            // One that landed as the last turn ended stopped nothing, and stops nothing now.
            state.interrupted = false;
            state.turning = Some(stops.clone());
            state.between = false;
            state.took = true;
        }
        let request = TurnRequest {
            prompt: prompt.to_owned(),
            native,
            ..TurnRequest::default()
        };
        let mut taken = session.turn(request, self.spending.clone());
        let answered = tokio::select! {
            // First, so that the session has the turn by when it is told to stop it.
            biased;
            answered = &mut taken => answered,
            () = stops.cancelled() => {
                session.interrupt();
                taken.await
            }
        };
        // Till then the turn is still open: to be stopped, and not to be moved or deleted under.
        self.person.landed().await;
        let renews = |why: &Failure| why.lost.is_some() || carries && is_uncarried(why);
        if answered.as_ref().is_err_and(renews) {
            // It is still open while another conversation is had, for the person to stop.
            return answered.map(|one| one.text());
        }
        // There is none left to stop, but it is over only as it is said what it came to, which
        // whoever waits for it goes by.
        lock(&self.state).turning = None;
        // The answer waits on no driver that says nothing of its commands, or that went as it was
        // asked: those had stand.
        if let Ok(Ok(natives)) = tokio::time::timeout(LISTING, session.natives()).await {
            lock(&self.state).natives = natives;
        }
        answered.map(|one| one.text())
    }

    /// Says that a turn after the first failed: what the person is answered.
    fn untaken(&self, session: &Arc<dyn AgentSession>, why: &str) -> String {
        let told = lock(&self.state).told.clone();
        if let Some(told) = told {
            fails(&told, session, why);
        }
        format!("That turn could not be taken: {why}")
    }

    /// Writes the assistant down again where a `/model` or `/effort` changed it, as the chat's
    /// from then on and as the workspace's next chat's.
    async fn changed(&self, session: &Arc<dyn AgentSession>) {
        let (model, effort) = runs_at(session);
        let now = {
            let mut state = lock(&self.state);
            if runs(&state.runs) == (&model, &effort) {
                return;
            }
            let mut now = state.runs.clone();
            (now.model, now.effort) = (model, effort);
            state.runs = now.clone();
            state.agent = now.clone();
            let mut said = Map::new();
            said.insert("agents".into(), json!([now.to_json()]));
            self.sets(state, said);
            now
        };
        let kept = remember(&self.places, &self.spec.workspace, &now.spec()).await;
        // The turn it was changed in has ended: no call is left to refuse.
        if let Err(why) = kept {
            let at = self.spec.workspace.display();
            logs(format_args!(
                "the agent of {at} cannot be remembered: {why}"
            ));
        }
    }

    /// Has a new chat's title asked for beside it, which no turn of it waits on.
    fn titles(&self, record: &Arc<dyn Record>, task: &str) {
        let new = self.spec.resume.is_none() && self.spec.role.is_none();
        if !new || task.trim().is_empty() || !titling::wanted(&self.places) {
            return;
        }
        let state = lock(&self.state);
        let Some(local) = &state.local else { return };
        let untitled = Untitled {
            places: self.places.clone(),
            parts: self.parts.clone(),
            at: record.path().to_owned(),
            task: task.to_owned(),
            agent: state.runs.clone(),
            placement: local.placement(),
        };
        tokio::spawn(untitled.gives());
    }

    /// Has every turn of the chat, from its first message to the empty one, going on from what it
    /// was `before`.
    pub(super) async fn talks(
        &self,
        mut message: String,
        before: Option<Had>,
        busy: MutexGuard<'_, ()>,
    ) -> Result<(), Failure> {
        let mut holding = Holding {
            chat: self,
            busy: Some(busy),
        };
        let record = lock(&self.state).record.clone();
        let record = record.ok_or_else(|| Failure::new("InternalError", "nothing is kept"))?;
        let role = self.spec.role.as_ref();
        let (kept, why) = before
            .as_ref()
            .map_or_else(Default::default, |one| self.last(one));
        // The turn of the first message is open already: stopped by now, no agent is given it, and
        // the next that is said begins the conversation, with the agent the chat has by then. That one
        // is no longer the first, whose failure is the chat's.
        let mut again = false;
        let opened = loop {
            let permission = lock(&self.state).permission.clone();
            let opens = async {
                if again {
                    self.drives_wanted().await?;
                }
                // Only the original local chat owns this session. Moves, changes of
                // agent or permission and copies from other records still need a fork.
                let regain = role.is_none()
                    && before.as_ref().is_some_and(|had| {
                        let state = lock(&self.state);
                        had.env.is_empty()
                            && state.env.is_empty()
                            && super::keeping::recorded(had) == permission
                            && had.agents.last() == Some(&state.agent)
                            && kept.as_ref().is_some_and(|one| {
                                record.path().join(SESSIONS).join(&one.harness)
                                    == std::path::Path::new(&one.at)
                            })
                    });
                self.carries_on(kept.clone(), why.clone(), &permission, regain)
                    .await
            };
            let (opened, says) = match self.unless_stopped(opens).await {
                (Some(Err(why)), false) if again => {
                    (None, format!("That turn could not be taken: {why}"))
                }
                (Some(opened), false) => break opened?,
                // It may have been stopped just as it was open.
                (opened, _) => (opened.and_then(Result::ok), STOPPED.to_owned()),
            };
            again = true;
            message = holding.next(&says).await;
            if message.is_empty() {
                return Ok(());
            }
            let mut state = lock(&self.state);
            if let Some(opened) = state.moved.take().or(opened) {
                break opened;
            }
            state.begins();
        };
        let Conversation {
            mut session,
            says: mut unkept,
            carries: mut carrying,
        } = opened;
        self.titles(&record, &message);
        // Whether the first turn of a chat that is new is yet to be taken: one that was stopped was.
        let mut opening = before.is_none() && !again;
        // The `!` commands run since the last turn, carried into the next.
        let mut ran = Vec::<String>::new();
        let mut briefed = role.is_none() || carrying;
        if message.is_empty() {
            message = holding.next(&std::mem::take(&mut unkept)).await;
        }
        while !message.is_empty() {
            let moved = lock(&self.state).moved.take();
            if let Some(moved) = moved {
                unkept = ahead(&unkept, &moved.says);
                briefed = role.is_none() || moved.carries;
                (session, carrying) = (moved.session, moved.carries);
            } else if lock(&self.state).session.is_none() {
                // A move closed it, and could open none where the chat is.
                match self.goes_on(&record, &unkept).await {
                    Ok(opened) => {
                        (session, unkept, carrying) = (opened.session, opened.says, opened.carries);
                    }
                    Err(why) => {
                        let why = format!("That turn could not be taken: {why}");
                        message = holding.next(&why).await;
                        continue;
                    }
                }
            }
            if self.lags() && self.shifts(&session).await {
                // Stopped before the turn it was said for was taken, which then is not.
                let stopped = ahead(&std::mem::take(&mut unkept), STOPPED);
                message = holding.next(&stopped).await;
                continue;
            }
            for permits in [false, true] {
                let state = |of: &State| of.permission != of.held_to;
                let opened = if permits && state(&lock(&self.state)) {
                    self.permitted(&record, &session, &unkept).await?
                } else if !permits && self.lags() {
                    self.driven(&record, &session, &unkept).await?
                } else {
                    continue;
                };
                (session, unkept, carrying) = (opened.session, opened.says, opened.carries);
            }
            let line = message.trim().to_owned();
            let (natives, listed) = {
                let state = lock(&self.state);
                (state.natives.clone(), state.taken)
            };
            let own = lock(&self.state).prefer.clone();
            let prefer = own.unwrap_or_else(|| preferred(&self.places));
            let flows: Vec<&str> = self.spec.flows.iter().map(String::as_str).collect();
            let read = resolve(&line, &natives, &flows, &prefer, listed);
            let sets = matches!(line.split_whitespace().next(), Some("/model" | "/effort"));
            let native = match read.kind {
                Kind::Refused(why) => {
                    let why = ahead(&std::mem::take(&mut unkept), &why);
                    message = holding.next(&why).await;
                    continue;
                }
                // Hers while the conversation lasts.
                Kind::Native(_) if sets && role.is_some() => {
                    let why = ahead(&std::mem::take(&mut unkept), KEPT_NOUS);
                    message = holding.next(&why).await;
                    continue;
                }
                Kind::Native(entry) if entry.sigil == Sigil::Bang && entry.how == How::Emulate => {
                    let local = lock(&self.state).local.clone();
                    if let Some(local) = local {
                        let (done, anew) = self.shells(&read.rest, &session, &local).await;
                        if let Some((anew, says)) = anew {
                            unkept = ahead(&unkept, &says);
                            self.closes(&std::mem::replace(&mut session, anew)).await;
                            (briefed, carrying) = (role.is_none(), false);
                        }
                        let (out, err) = (&done.stdout, &done.stderr);
                        self.person.shell(&read.rest, out, err, done.status);
                        ran.push(shell::block(&read.rest, &done));
                    }
                    message = holding.next("").await;
                    continue;
                }
                Kind::Native(_) => true,
                Kind::Reserved | Kind::Flow | Kind::Prose => false,
            };
            // A `/` or `$` line is the harness's own command only where it starts the turn, so
            // what `!` ran waits for the turn after it.
            let carries = !ran.is_empty() && !(native && line.starts_with(['/', '$']));
            let mut prompt = line.clone();
            if carries {
                prompt = format!("{}\n{line}", ran.join("\n"));
            }
            let briefing = role.filter(|_| !briefed && !native);
            if let Some(role) = briefing {
                prompt = format!("{}\n\n{prompt}", role.briefing);
            }
            let sets = native && sets;
            let taken = self.turn(&session, &prompt, (native, carrying)).await;
            if let Some(lost) = taken.as_ref().err().and_then(|why| why.lost.as_ref())
                && !opening
            {
                let (anew, stopped) = self.renews().await;
                let none = anew.as_ref().and_then(|one| one.as_ref().err());
                let failed = went(lost, none);
                let answered = if stopped || anew.is_none() {
                    Some(STOPPED.to_owned())
                } else {
                    // An agent that was given it may have acted on it, and is not again.
                    let ends = lost.asked || none.is_some();
                    ends.then(|| self.untaken(&session, &failed))
                };
                if let Some(Ok(anew)) = anew {
                    unkept = ahead(&unkept, &restarted(&lost.why));
                    self.closes(&std::mem::replace(&mut session, anew)).await;
                    briefed = role.is_none();
                }
                carrying = false;
                match answered {
                    Some(answered) => {
                        let answered = ahead(&std::mem::take(&mut unkept), &answered);
                        message = holding.next(&answered).await;
                    }
                    None => self.person.again(),
                }
                continue;
            }
            // One that an agent had, and that failed, says nothing of whether the conversation it was
            // to go on with can be carried on: the next that is said finds that out.
            let untold = carrying && taken.as_ref().is_err_and(|why| why.asked);
            let answered = match taken {
                Ok(answered) => {
                    if sets {
                        self.changed(&session).await;
                    } else {
                        // Not by one of those, which a harness lists nothing for.
                        lock(&self.state).taken = true;
                    }
                    briefed |= briefing.is_some();
                    if carries {
                        ran.clear();
                    }
                    answered
                }
                Err(_) if std::mem::take(&mut lock(&self.state).interrupted) => STOPPED.to_owned(),
                Err(why) if opening => {
                    let went = why
                        .lost
                        .as_ref()
                        .and_then(|lost| lost.went.as_deref().cloned());
                    return Err(went.unwrap_or(why));
                }
                Err(why) if carrying && is_uncarried(&why) => {
                    // Only one that cannot be carried on is put down for a new one: a turn that
                    // failed otherwise, or that an agent had, is said instead.
                    let (anew, stopped) = self.renews().await;
                    match anew {
                        Some(Ok(anew)) => {
                            unkept = restarted(&why.message);
                            self.closes(&std::mem::replace(&mut session, anew)).await;
                            (briefed, carrying) = (role.is_none(), false);
                        }
                        Some(Err(none)) if !stopped => return Err(none),
                        // The next that is said finds it so again.
                        _ => {}
                    }
                    if stopped {
                        let stopped = ahead(&std::mem::take(&mut unkept), STOPPED);
                        message = holding.next(&stopped).await;
                    }
                    continue;
                }
                Err(why) => self.untaken(&session, &why.message),
            };
            (opening, carrying) = (false, untold);
            let answered = ahead(&std::mem::take(&mut unkept), &answered);
            message = holding.next(&answered).await;
        }
        Ok(())
    }
}
