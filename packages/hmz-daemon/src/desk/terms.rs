//! The terminals open in an environment, each shown to every frontend that looks at it.
//!
//! What one prints is sent each who looks at it, up to [`CREDIT`] bytes it has not acknowledged.
//! While none of them has room it is not read, so that a program printing faster than anybody
//! draws is held up by its own terminal. With nobody looking it is read on, the last
//! [`REPLAYED`] bytes kept for whoever comes back. What a frontend is behind by is sent it
//! before it is told of the end, but for a terminal that was closed.

use std::collections::{BTreeMap, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::sync::Notify;
use tokio::task::JoinHandle;
use tokio::time::Instant;

use super::{Answered, CLOSED, Desk, Env, PATIENCE, Tells, data, encoded, int, members, no};
use crate::seam::Failure;
use crate::seam::env::Pty;
use crate::session::lock;

/// The most of a terminal's output one message carries, in bytes.
const CHUNK: usize = 64 << 10;
/// How much of it one frontend may have unacknowledged, in bytes; and how much of what it was
/// not sent yet is kept for it, the newest kept, while another with room has it read on.
const CREDIT: usize = 1 << 20;
/// How much of it is kept for whoever comes back, in bytes.
const REPLAYED: usize = 256 << 10;
/// How long output is gathered before it is sent.
const GATHERED: Duration = Duration::from_millis(16);
/// How long a terminal nobody looks at lives on.
const IDLE: Duration = Duration::from_secs(600);
/// How long one that is killed is waited for.
pub(super) const KILLED: Duration = Duration::from_secs(15);
/// What one whose environment closed under it is said to have ended with: hung up on.
const HUNG_UP: i32 = 129;

/// Every terminal of a desk, the oldest first.
#[derive(Default)]
pub(super) struct Terms {
    counted: AtomicU64,
    held: Mutex<Vec<Arc<Term>>>,
}

struct Term {
    id: String,
    env: Arc<Env>,
    pty: Arc<dyn Pty>,
    /// Told whenever somebody may have room for more of it.
    room: Notify,
    /// Held as its output is taken and sent, so that every frontend is sent it in order.
    sending: Mutex<()>,
    /// Held as it is resized, so that it has the size it is said to have.
    sizing: tokio::sync::Mutex<()>,
    live: Mutex<Live>,
}

struct Live {
    cols: u16,
    rows: u16,
    viewers: BTreeMap<String, Viewer>,
    replay: VecDeque<u8>,
    /// Whether a flush of what was printed is on its way.
    flushing: bool,
    /// Taken off the desk: read out to its end whoever has room.
    closed: bool,
    /// What it ended with.
    status: Option<i32>,
    /// Since when nobody has looked at it.
    alone: Instant,
}

/// One frontend looking at a terminal.
#[derive(Default)]
struct Viewer {
    pending: VecDeque<u8>,
    unacked: usize,
    /// Whether it was told of the end, after which it is told nothing.
    told: bool,
}

impl Viewer {
    fn has_room(&self) -> bool {
        self.unacked + self.pending.len() < CREDIT
    }

    /// Takes what was printed. One with room is why it was read, and loses none of it, though it
    /// comes to more than there was room for; one without is behind, and keeps the newest.
    fn hears(&mut self, data: &[u8]) {
        let most = if self.has_room() { usize::MAX } else { CREDIT };
        keeps(&mut self.pending, data, most);
    }
}

fn keeps(held: &mut VecDeque<u8>, more: &[u8], most: usize) {
    held.extend(more);
    held.drain(..held.len().saturating_sub(most));
}

impl Live {
    fn has_room(&self) -> bool {
        self.closed || self.viewers.is_empty() || self.viewers.values().any(Viewer::has_room)
    }

    /// What there is to say to each who looks at it now.
    fn takes(&mut self, term: &str) -> Vec<(String, Value)> {
        let mut said = Vec::new();
        for (client, one) in &mut self.viewers {
            while !one.told && !one.pending.is_empty() && one.unacked < CREDIT {
                let most = CHUNK.min(CREDIT - one.unacked).min(one.pending.len());
                let chunk: Vec<u8> = one.pending.drain(..most).collect();
                one.unacked += chunk.len();
                let chunk = json!({"type": "term", "term": term, "data": encoded(chunk)});
                said.push((client.clone(), chunk));
            }
            let Some(status) = self.status.filter(|_| !one.told) else {
                continue;
            };
            if self.closed || one.pending.is_empty() {
                one.told = true;
                let end = json!({"type": "term_exit", "term": term, "status": status});
                said.push((client.clone(), end));
            }
        }
        said
    }
}

impl Term {
    fn flush(&self, tells: &Weak<dyn Tells>) {
        let _one = lock(&self.sending);
        let said = lock(&self.live).takes(&self.id);
        if let Some(tells) = tells.upgrade() {
            for (client, message) in said {
                tells.tells(&client, message);
            }
        }
        self.room.notify_one();
    }

    /// Reads it until it ends, for whoever looks at it.
    async fn reads(self: Arc<Self>, tells: Weak<dyn Tells>) {
        loop {
            while !lock(&self.live).has_room() {
                self.room.notified().await;
            }
            let data = self.pty.read().await;
            if data.is_empty() {
                break;
            }
            let is_first = {
                let mut live = lock(&self.live);
                keeps(&mut live.replay, &data, REPLAYED);
                for one in live.viewers.values_mut() {
                    one.hears(&data);
                }
                !std::mem::replace(&mut live.flushing, true)
            };
            if is_first {
                let (term, tells) = (self.clone(), tells.clone());
                tokio::spawn(async move {
                    tokio::time::sleep(GATHERED).await;
                    lock(&term.live).flushing = false;
                    term.flush(&tells);
                });
            }
            tokio::task::yield_now().await;
        }
        let status = self.pty.wait().await;
        lock(&self.live).status.get_or_insert(status);
        self.flush(&tells);
    }

    fn is_alive(&self) -> bool {
        lock(&self.live).status.is_none()
    }

    async fn resizes(&self, cols: u16, rows: u16) -> Result<(), Failure> {
        let resized = async {
            let _turn = self.sizing.lock().await;
            {
                let mut live = lock(&self.live);
                (live.cols, live.rows) = (cols, rows);
            }
            self.pty.resize(cols, rows).await;
            Ok(())
        };
        if self.is_alive() {
            return self.env.on(resized, PATIENCE).await;
        }
        let mut live = lock(&self.live);
        (live.cols, live.rows) = (cols, rows);
        Ok(())
    }

    fn lets_go(&self, client: &str) {
        let mut live = lock(&self.live);
        if live.viewers.remove(client).is_some() && live.viewers.is_empty() {
            live.alone = Instant::now();
        }
        self.room.notify_one();
    }

    fn closes(&self, status: Option<i32>) {
        let mut live = lock(&self.live);
        live.closed = true;
        live.status = live.status.or(status);
        self.room.notify_one();
    }
}

/// How many columns or rows a terminal is asked to have.
fn span(said: &Map<String, Value>, key: &str, usual: i64) -> Result<u16, Failure> {
    Ok(int(said, key, usual)?.clamp(1, u16::MAX.into()) as u16)
}

impl Desk {
    pub(super) async fn term_open(
        &self,
        client: &str,
        by: &str,
        said: &Map<String, Value>,
    ) -> Answered {
        let env = self.env(said)?;
        let (cols, rows) = (span(said, "cols", 80)?, span(said, "rows", 24)?);
        env.needs("shell")?;
        if let Some(again) = said.get("term").filter(|one| !one.is_null()) {
            let key = again.as_str().unwrap_or("");
            return self.reattached(client, &env, key, cols, rows).await;
        }
        // The login shell of whoever is signed in there, which the driver finds.
        let pty = env.on(env.driver.pty(None, cols, rows), PATIENCE).await?;
        let number = self.terms.counted.fetch_add(1, Ordering::Relaxed) + 1;
        let live = Live {
            cols,
            rows,
            viewers: BTreeMap::from([(client.to_owned(), Viewer::default())]),
            replay: VecDeque::new(),
            flushing: false,
            closed: false,
            status: None,
            alone: Instant::now(),
        };
        let term = Arc::new(Term {
            id: format!("t{number}"),
            env: env.clone(),
            pty,
            room: Notify::new(),
            sending: Mutex::default(),
            sizing: tokio::sync::Mutex::default(),
            live: Mutex::new(live),
        });
        lock(&self.terms.held).push(term.clone());
        self.runtime.spawn(term.clone().reads(self.tells.clone()));
        // Either may have gone while it was opened, before it was here to be taken away.
        if env.closed.is_cancelled() {
            self.hangs_up();
            return Err(no(CLOSED));
        }
        self.keeps_viewer(&term, client);
        self.used(&env, by, "opened a terminal", None);
        Ok(members(
            json!({"term": term.id, "shell": null, "replay": ""}),
        ))
    }

    /// Lets go of a frontend that detached before the terminal knew it looks at it.
    fn keeps_viewer(&self, term: &Term, client: &str) {
        let tells = self.tells.upgrade();
        if !tells.is_some_and(|one| one.is_attached(client)) {
            term.lets_go(client);
        }
    }

    async fn reattached(
        &self,
        client: &str,
        env: &Arc<Env>,
        key: &str,
        cols: u16,
        rows: u16,
    ) -> Answered {
        let found = self.term(key).ok();
        let term = found.filter(|one| Arc::ptr_eq(&one.env, env));
        let term = term.ok_or_else(|| gone(key))?;
        let (replay, had) = {
            let _one = lock(&term.sending);
            let mut live = lock(&term.live);
            live.viewers.insert(client.to_owned(), Viewer::default());
            let replay: Vec<u8> = live.replay.iter().copied().collect();
            (replay, (live.cols, live.rows))
        };
        self.keeps_viewer(&term, client);
        // Says the end, to one that comes back to what has ended.
        term.flush(&self.tells);
        if (cols, rows) != had {
            let _ = term.resizes(cols, rows).await;
        }
        Ok(members(json!({
            "term": term.id, "shell": null, "replay": encoded(replay),
        })))
    }

    fn term(&self, key: &str) -> Result<Arc<Term>, Failure> {
        let held = lock(&self.terms.held);
        let found = held.iter().find(|one| one.id == key);
        found.cloned().ok_or_else(|| gone(key))
    }

    fn term_said(&self, said: &Map<String, Value>) -> Result<Arc<Term>, Failure> {
        self.term(said.get("term").and_then(Value::as_str).unwrap_or(""))
    }

    pub(super) async fn term_input(&self, said: &Map<String, Value>) -> Answered {
        let term = self.term_said(said)?;
        let data = data(said)?;
        if term.is_alive() && !data.is_empty() {
            let typed = async {
                term.pty.write(&data).await;
                Ok(())
            };
            term.env.on(typed, PATIENCE).await?;
        }
        Ok(Map::new())
    }

    pub(super) async fn term_resize(&self, said: &Map<String, Value>) -> Answered {
        let term = self.term_said(said)?;
        let had = {
            let live = lock(&term.live);
            (live.cols.into(), live.rows.into())
        };
        let (cols, rows) = (span(said, "cols", had.0)?, span(said, "rows", had.1)?);
        term.resizes(cols, rows).await?;
        Ok(Map::new())
    }

    pub(super) fn term_ack(&self, client: &str, said: &Map<String, Value>) -> Answered {
        let term = self.term_said(said)?;
        let drawn = int(said, "bytes", 0)?.max(0) as usize;
        if let Some(one) = lock(&term.live).viewers.get_mut(client) {
            one.unacked = one.unacked.saturating_sub(drawn);
        }
        term.flush(&self.tells);
        Ok(Map::new())
    }

    pub(super) async fn term_close(&self, said: &Map<String, Value>) -> Answered {
        let term = self.term_said(said)?;
        lock(&self.terms.held).retain(|one| !Arc::ptr_eq(one, &term));
        term.closes(None);
        if term.is_alive() {
            let _ = tokio::time::timeout(KILLED, term.pty.kill()).await;
        } else {
            term.flush(&self.tells);
        }
        Ok(Map::new())
    }

    pub(super) fn term_list(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let held = lock(&self.terms.held);
        let terms = held.iter().filter_map(|one| {
            let live = lock(&one.live);
            let alive = live.status.is_none();
            let is_listed = Arc::ptr_eq(&one.env, &env) && (alive || !live.viewers.is_empty());
            is_listed.then(|| {
                json!({
                    "term": one.id, "env": env.id, "title": "shell", "cols": live.cols,
                    "rows": live.rows, "alive": alive,
                })
            })
        });
        Ok(members(json!({ "terms": terms.collect::<Vec<_>>() })))
    }

    /// Shows no more to a frontend that has gone. What it looked at lives on.
    pub fn lets_go(&self, client: &str) {
        for one in lock(&self.terms.held).iter() {
            one.lets_go(client);
        }
    }

    /// Takes away every terminal nobody has looked at for long enough, and each that ended with
    /// nobody looking.
    pub fn ticks(&self) {
        let idle: Vec<_> = lock(&self.terms.held)
            .extract_if(.., |one| {
                let live = lock(&one.live);
                let ended = live.status.is_some() || live.alone.elapsed() >= IDLE;
                live.viewers.is_empty() && ended
            })
            .collect();
        for one in idle {
            one.closes(None);
            self.runtime.spawn(async move { one.pty.kill().await });
        }
    }

    /// Kills every terminal whose environment has closed, and says so to who looks at it.
    pub(super) fn hangs_up(&self) -> Vec<JoinHandle<()>> {
        let dying: Vec<_> = lock(&self.terms.held)
            .extract_if(.., |one| one.env.closed.is_cancelled())
            .collect();
        let kills = dying.into_iter().map(|one| {
            one.closes(Some(HUNG_UP));
            one.flush(&self.tells);
            self.runtime.spawn(async move { one.pty.kill().await })
        });
        kills.collect()
    }
}

fn gone(key: &str) -> Failure {
    no(format!("There is no terminal {key}."))
}
