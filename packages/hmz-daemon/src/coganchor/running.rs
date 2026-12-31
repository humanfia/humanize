//! A program the controller runs somewhere: what it writes, what is typed at it, how it ends.

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use futures_util::future::{BoxFuture, Shared};
use futures_util::stream::FuturesUnordered;
use futures_util::{FutureExt, StreamExt};
use serde_json::{Value, json};
use tokio::sync::{Notify, mpsc, watch};

use super::link::Told;
use super::{CHUNK, failure};
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;
use crate::session::lock;

/// How much of what a command wrote may be unread before it is held, and is let go on once half
/// of that is read.
const UNREAD: usize = 1 << 20;
/// How much one that is `whole` writes before it is held, though all of it be read: what this end
/// has not come to yet waits at the controller, which gives a session up for having too much
/// there, and none of that is left once a hold is answered.
const AT_ONCE: usize = 256 << 10;
/// How much is kept of one let go of to end, which is not held: the newest.
const ENDING: usize = 8 << 20;

/// What a program is to the controller, which names the methods it is reached by.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Of {
    Exec,
    Turn,
    Flow,
}

impl Of {
    fn key(self) -> &'static str {
        match self {
            Self::Exec => "exec",
            Self::Turn => "turn",
            Self::Flow => "flow",
        }
    }

    fn method(self, does: &str) -> String {
        match self {
            Self::Exec => format!("exec.{does}"),
            Self::Turn => format!("turns.{does}"),
            Self::Flow => format!("flows.{does}"),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stream {
    /// All a terminal writes is this one's.
    Out,
    Err,
}

/// How a program ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Exited(i32),
    Signaled(i32),
    /// A flow's worker, stopped with all it started.
    Stopped,
    /// The session went first: how it ended, or whether, is not known.
    Lost,
}

impl Status {
    /// As a shell has it: 128 + N for one ended by signal N, a stopped one by the signal that
    /// stops it, and 255 for one lost.
    pub fn code(self) -> i32 {
        match self {
            Self::Exited(code) => code,
            Self::Signaled(signal) => 128 + signal,
            Self::Stopped => 128 + libc::SIGKILL,
            Self::Lost => 255,
        }
    }

    fn of(said: &Value) -> Self {
        let number = |name: &str| said[name].as_i64().and_then(|one| one.try_into().ok());
        match (number("exit_code"), number("signal")) {
            (Some(code), _) => Self::Exited(code),
            (None, Some(signal)) => Self::Signaled(signal),
            (None, None) => Self::Lost,
        }
    }
}

/// All a program came to.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Collected {
    pub status: Status,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    /// Whether either wrote more than was kept.
    pub cut: bool,
}

/// What put a fence up around a program, or around a command it ran.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Fenced {
    pub backend: String,
    pub command: bool,
}

/// What put fences up for a program, as the machines it reached say it, for as long as this is kept.
#[derive(Clone)]
pub struct Fences(Arc<Heard>);

impl Fences {
    pub fn said(&self) -> Vec<Fenced> {
        lock(&self.0.state).fenced.clone()
    }
}

/// A program running. Dropped before it ended, it is killed with all it started. Of one that is
/// `whole`, nothing it writes is ever dropped: a slow reader has it wait, until it is let go of.
pub struct Running {
    session: Arc<dyn ControllerSession>,
    of: Of,
    id: String,
    heard: Arc<Heard>,
    typing: tokio::sync::Mutex<()>,
    /// The kill asked for last, which is under way until it is answered.
    killing: Mutex<Option<Killing>>,
}

type Killing = Shared<BoxFuture<'static, Result<(), Failure>>>;

#[derive(Default)]
struct Heard {
    state: Mutex<State>,
    /// Moves with everything heard.
    moved: watch::Sender<()>,
    /// Something was read, or it need not be held any more.
    drained: Notify,
}

#[derive(Default)]
struct State {
    unread: VecDeque<(Stream, Vec<u8>)>,
    size: usize,
    /// How much came since it was last let write.
    since: usize,
    /// How much of what it wrote was dropped unread.
    dropped: usize,
    /// Whether all it writes is kept until it is read.
    whole: bool,
    killed: bool,
    /// How many signals it was sent that end whatever does not see to them.
    ending: usize,
    /// How many wait for it to end.
    waiting: usize,
    /// How it will have ended where it was killed, or nothing says how.
    ends: Option<Status>,
    fenced: Vec<Fenced>,
    status: Option<Status>,
}

impl Running {
    /// What a call that starts something answered, followed from here on.
    pub(super) fn started(
        session: Arc<dyn ControllerSession>,
        of: Of,
        whole: bool,
        said: &Value,
    ) -> Result<Self, Failure> {
        let id = said[of.key()]
            .as_str()
            .ok_or_else(|| failure::unreadable(&of.method("start")))?;
        let heard = Arc::new(Heard::default());
        lock(&heard.state).whole = whole;
        let told = session.follow(id);
        tokio::spawn(follows(heard.clone(), told, session.clone(), of, id.into()));
        Ok(Self {
            id: id.to_owned(),
            session,
            of,
            heard,
            typing: tokio::sync::Mutex::new(()),
            killing: Mutex::default(),
        })
    }

    /// Its handle.
    pub fn id(&self) -> &str {
        &self.id
    }

    /// As [`Self::read`], with what it wrote to the same stream after that: `most` bytes at most.
    pub async fn read_most(&self, most: usize) -> Option<(Stream, Vec<u8>)> {
        let (stream, mut data) = self.read().await?;
        let mut state = lock(&self.heard.state);
        if data.len() > most {
            let rest = data.split_off(most);
            state.size += rest.len();
            state.unread.push_front((stream, rest));
        }
        while let Some((_, more)) = state
            .unread
            .pop_front_if(|(of, more)| *of == stream && data.len() + more.len() <= most)
        {
            state.size -= more.len();
            data.extend(more);
        }
        drop(state);
        self.heard.drained.notify_one();
        Some((stream, data))
    }

    /// Lets one that is held for its reader run to its end, and keeps what it writes until then.
    /// For one all of whose processes have ended, or are being killed: what is left is little.
    pub fn lets_go(&self) {
        lock(&self.heard.state).killed = true;
        self.heard.drained.notify_one();
    }

    async fn asks(&self, does: &str, mut params: Value) -> Result<(), Failure> {
        params[self.of.key()] = self.id.as_str().into();
        self.session.call(&self.of.method(does), params).await?;
        Ok(())
    }

    /// What it wrote next, as soon as there is any; None once it has ended and all is read.
    pub async fn read(&self) -> Option<(Stream, Vec<u8>)> {
        let mut moved = self.heard.moved.subscribe();
        loop {
            {
                let mut state = lock(&self.heard.state);
                if let Some(next) = state.unread.pop_front() {
                    state.size -= next.1.len();
                    self.heard.drained.notify_one();
                    return Some(next);
                }
                if state.status.is_some() {
                    return None;
                }
            }
            let _ = moved.changed().await;
        }
    }

    /// Types at it, all of it before what another caller types after. Once it has ended, it is
    /// dropped.
    pub async fn write(&self, data: &[u8]) -> Result<(), Failure> {
        let _typing = self.typing.lock().await;
        for some in data.chunks(CHUNK) {
            let data = STANDARD.encode(some);
            self.asks("stdin", json!({ "data": data })).await?;
        }
        Ok(())
    }

    /// Ends its input.
    pub async fn finish(&self) -> Result<(), Failure> {
        let _typing = self.typing.lock().await;
        self.asks("stdin", json!({ "data": "", "eof": true })).await
    }

    /// Sends it a signal, `SIGKILL` being [`Self::kill`]. One held ends only once it is let go
    /// of: after a signal that would end it, that is while it is read, or waited for.
    pub async fn signal(&self, signal: i32) -> Result<(), Failure> {
        if signal == libc::SIGKILL {
            return self.kill().await;
        }
        let ending = usize::from(ends(signal));
        lock(&self.heard.state).ending += ending;
        self.heard.drained.notify_one();
        let said = self.asks("signal", json!({ "sig": signal })).await;
        if said.is_err() {
            lock(&self.heard.state).ending -= ending;
            self.heard.drained.notify_one();
        }
        said
    }

    /// Sends it a signal, or with `tree` all that it started as well, and nothing more: one held
    /// for its reader stays so.
    pub async fn sends(&self, signal: i32, tree: bool) -> Result<(), Failure> {
        let mut params = json!({ "sig": signal });
        if tree {
            params["tree"] = true.into();
        }
        self.asks("signal", params).await
    }

    /// Sets the window of its terminal.
    pub async fn resize(&self, rows: u16, cols: u16) -> Result<(), Failure> {
        let window = json!({ "rows": rows, "cols": cols });
        self.asks("resize", window).await
    }

    /// Kills it, with all it started, whether or not whoever asked waits for the answer. Asked
    /// again before that, it waits for the same one.
    pub async fn kill(&self) -> Result<(), Failure> {
        self.heard.kills(self.of);
        self.kills(&tokio::runtime::Handle::current()).await
    }

    /// The kill under way, or one begun now, in a task of its own.
    fn kills(&self, runtime: &tokio::runtime::Handle) -> Killing {
        let mut killing = lock(&self.killing);
        if let Some(one) = killing.as_ref().filter(|one| one.peek().is_none()) {
            return one.clone();
        }
        let (does, mut params) = match self.of {
            Of::Flow => ("stop", json!({})),
            Of::Turn if lock(&self.heard.state).whole => {
                ("signal", json!({ "sig": libc::SIGKILL, "tree": true }))
            }
            _ => ("signal", json!({ "sig": libc::SIGKILL })),
        };
        params[self.of.key()] = self.id.as_str().into();
        let (session, of) = (self.session.clone(), self.of);
        let kills = async move {
            match session.call(&of.method(does), params).await {
                // A worker that has ended is not there to stop.
                Err(why) if of == Of::Flow && why.code == Some(404) => Ok(()),
                said => said.map(|_| ()),
            }
        };
        let kills = kills.boxed().shared();
        runtime.spawn(kills.clone());
        *killing = Some(kills.clone());
        kills
    }

    /// How it ended, once it has, or None.
    pub fn status(&self) -> Option<Status> {
        lock(&self.heard.state).status
    }

    /// Waits for it to end. A command that writes more than is kept unread waits to be read;
    /// one that was sent a signal to end does not, and only the newest 8 MiB of what it wrote
    /// are then kept, though it sees the signal through: [`Self::dropped`] says how much was not.
    pub async fn wait(&self) -> Status {
        let mut moved = self.heard.moved.subscribe();
        if let Some(status) = self.status() {
            return status;
        }
        let _waits = Waits::of(&self.heard);
        loop {
            if let Some(status) = self.status() {
                return status;
            }
            let _ = moved.changed().await;
        }
    }

    /// How many bytes of what it wrote were dropped before anybody read them.
    pub fn dropped(&self) -> usize {
        lock(&self.heard.state).dropped
    }

    /// What its fence was put up with, as the machine it runs on has said so far.
    pub fn fenced(&self) -> Vec<Fenced> {
        self.fences().said()
    }

    /// The same to be asked later, which keeps nothing running.
    pub fn fences(&self) -> Fences {
        Fences(self.heard.clone())
    }

    /// What its machine put up around itself, once that is said: None where it ends, writes or takes
    /// longer without.
    pub async fn is_fenced(&self, within: Duration) -> Option<String> {
        let mut moved = self.heard.moved.subscribe();
        let said = async {
            loop {
                {
                    let state = lock(&self.heard.state);
                    let mut said = state.fenced.iter().filter(|one| !one.command);
                    if let Some(said) = said.next() {
                        return Some(said.backend.clone());
                    }
                    if state.status.is_some() || !state.unread.is_empty() {
                        return None;
                    }
                }
                let _ = moved.changed().await;
            }
        };
        tokio::time::timeout(within, said).await.ok().flatten()
    }

    /// Types all this and ends its input, and reads it to its end, keeping at most so much of
    /// either stream.
    pub async fn collect(&self, input: &[u8], most: usize) -> Result<Collected, Failure> {
        let types = async {
            self.write(input).await?;
            self.finish().await
        };
        let reads = async {
            let mut kept = [Vec::new(), Vec::new()];
            let mut cut = false;
            while let Some((stream, data)) = self.read().await {
                let kept = &mut kept[usize::from(stream == Stream::Err)];
                let fits = data.len().min(most - kept.len());
                kept.extend_from_slice(&data[..fits]);
                cut |= fits < data.len();
            }
            (kept, cut || self.dropped() > 0)
        };
        let (typed, ([stdout, stderr], cut)) = tokio::join!(types, reads);
        let status = self.wait().await;
        // What became of its input matters only where how it ended is not known.
        if status == Status::Lost {
            typed?;
        }
        Ok(Collected {
            status,
            stdout,
            stderr,
            cut,
        })
    }
}

impl Drop for Running {
    fn drop(&mut self) {
        if self.status().is_some() {
            return;
        }
        self.heard.kills(self.of);
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        // Gone already, or with its session.
        drop(self.kills(&runtime));
    }
}

/// Takes in all that is said of a program to its end, holding a command whose output waits.
async fn follows(
    heard: Arc<Heard>,
    mut told: mpsc::UnboundedReceiver<Told>,
    session: Arc<dyn ControllerSession>,
    of: Of,
    id: String,
) {
    let mut held = false;
    // The holds and the ends of them not answered yet, and whether a hold is among them.
    let (mut asked, mut holding) = (FuturesUnordered::new(), false);
    loop {
        tokio::select! {
            biased;
            // Each is sent as it is first looked at here, so in this order.
            Some::<bool>(answered) = asked.next(), if !asked.is_empty() => holding &= !answered,
            one = told.recv() => {
                if heard.hears(one) {
                    return;
                }
            }
            () = heard.drained.notified() => {}
        }
        // Nothing it wrote follows the answer to a hold.
        let more = holding || !told.is_empty();
        let holds = heard.holds(of, held, more);
        if holds != held {
            held = holds;
            holding = held;
            lock(&heard.state).since = 0;
            let mut params = json!({ "held": held });
            params[of.key()] = id.as_str().into();
            let session = session.clone();
            asked.push(async move {
                // One that fails has ended, or its session has, which is told of next.
                let _ = session.call(&of.method("hold"), params).await;
                held
            });
        }
    }
}

/// Whether a signal ends whatever does not see to it, rather than stopping it or nothing.
pub(super) fn ends(signal: i32) -> bool {
    let not = [
        0,
        libc::SIGCHLD,
        libc::SIGCONT,
        libc::SIGSTOP,
        libc::SIGTSTP,
        libc::SIGTTIN,
        libc::SIGTTOU,
        libc::SIGURG,
        libc::SIGWINCH,
    ];
    !not.contains(&signal)
}

/// Somebody who waits for a program to end, until dropped.
struct Waits<'a>(&'a Heard);

impl<'a> Waits<'a> {
    fn of(heard: &'a Heard) -> Self {
        let mut state = lock(&heard.state);
        state.waiting += 1;
        state.bounds();
        drop(state);
        heard.drained.notify_one();
        Self(heard)
    }
}

impl Drop for Waits<'_> {
    fn drop(&mut self) {
        lock(&self.0.state).waiting -= 1;
        self.0.drained.notify_one();
    }
}

impl Heard {
    /// Takes in one thing said, and answers whether it was the last.
    fn hears(&self, one: Option<Told>) -> bool {
        let (method, said) = one.unwrap_or_else(super::link::closed);
        let mut state = lock(&self.state);
        match method.rsplit('.').next() {
            Some("output") => {
                let data = STANDARD.decode(said["data"].as_str().unwrap_or_default());
                let stream = match said["stream"].as_i64() {
                    Some(2) => Stream::Err,
                    _ => Stream::Out,
                };
                let data = data.unwrap_or_default();
                if !data.is_empty() {
                    state.size += data.len();
                    state.since += data.len();
                    state.unread.push_back((stream, data));
                    state.bounds();
                }
            }
            Some("fenced") => state.fenced.push(Fenced {
                backend: said["backend"].as_str().unwrap_or_default().to_owned(),
                command: said["command"] == true,
            }),
            Some("exited") => {
                let status = Status::of(&said);
                let stopped = state
                    .ends
                    .filter(|_| status == Status::Signaled(libc::SIGKILL));
                state.status = Some(stopped.unwrap_or(status));
            }
            Some("closed") => state.status = Some(state.ends.unwrap_or(Status::Lost)),
            _ => {}
        }
        let ended = state.status.is_some();
        drop(state);
        self.moved.send_replace(());
        ended
    }

    /// Whether it is to be held from now on, `more` being whether something it wrote has come that
    /// was not taken in.
    fn holds(&self, of: Of, held: bool, more: bool) -> bool {
        let state = lock(&self.state);
        if state.let_go() || !(of == Of::Exec || state.whole) {
            return false;
        }
        match held {
            true => state.size > UNREAD / 2 || (state.whole && more),
            false => state.size > UNREAD || (state.whole && state.since > AT_ONCE),
        }
    }

    fn kills(&self, of: Of) {
        let mut state = lock(&self.state);
        state.killed = true;
        state.ends = (of == Of::Flow).then_some(Status::Stopped);
        state.bounds();
        drop(state);
        self.drained.notify_one();
    }
}

impl State {
    /// Whether it is let run to its end whatever it wrote.
    fn let_go(&self) -> bool {
        self.killed || (!self.whole && self.ending > 0 && self.waiting > 0)
    }

    /// Drops the oldest of what one let go of wrote.
    fn bounds(&mut self) {
        while !self.whole && self.let_go() && self.size > ENDING {
            let Some((_, data)) = self.unread.pop_front() else {
                return;
            };
            self.size -= data.len();
            self.dropped += data.len();
        }
    }
}
