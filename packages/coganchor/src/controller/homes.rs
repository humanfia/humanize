//! Home handles: `homes.open`, `homes.close`, and the virtual homes that turns of one session
//! have at the directories they answer, one turn after another.
//!
//! A home is built and taken away by the cog of this machine its turns run on; the controller
//! makes the directory it is in, holds it for as long as the handle is open, and sees that one
//! turn at a time has it, each held to the fence the first was.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::sync::watch;

use super::nodes;
use super::server::{Fault, Params, Session, blocking, locked};
use crate::cog::homes::{Homing, Virtual, opened};
use crate::fence::{Fence, Sandbox, seat};

/// How long the cog that had a home, and whose channel has ended, is given to take it away.
const LEAVING: Duration = Duration::from_secs(5);

/// One open handle.
pub struct Kept {
    /// The directory `homes.open` answered.
    at: PathBuf,
    /// Holds it, until the handle is closed.
    homing: Mutex<Option<Homing>>,
    /// The turn that has the home now.
    turn: watch::Sender<Option<String>>,
    had: Mutex<Option<Had>>,
}

/// What the first turn at a home had.
struct Had {
    fence: Fenced,
    /// The channel of the cog the home is on, which takes it away as that ends.
    cog: nodes::Held,
}

/// What a turn is held to on this machine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Fenced(Option<Fence>, Sandbox);

/// The home a turn has at a handle's directory, the turn's alone until this is dropped.
pub struct Claim {
    kept: Arc<Kept>,
    fence: Fenced,
}

impl Drop for Claim {
    fn drop(&mut self) {
        self.kept.turn.send_replace(None);
    }
}

impl Claim {
    /// The turn is asked of the cog `cog` reaches: whatever comes of that, the home is on that
    /// cog, by the fence the turn is held to.
    pub fn asked(&self, cog: &nodes::Held) {
        locked(&self.kept.had).get_or_insert_with(|| Had {
            fence: self.fence.clone(),
            cog: cog.again(),
        });
    }
}

/// `homes.open {}` -> `{home, at}`.
pub async fn open(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[])?;
    let (homing, at) = blocking(|| opened().map_err(Fault::internal)).await?;
    let home = session.controller.next("home");
    let said = json!({"home": home, "at": crate::proto::json::from_os(at.as_os_str())});
    let kept = Kept {
        at,
        homing: Mutex::new(Some(homing)),
        turn: watch::channel(None).0,
        had: Mutex::new(None),
    };
    locked(&session.homes).insert(home, Arc::new(kept));
    if session.is_closed() {
        close_all(session);
    }
    Ok(said)
}

/// `homes.close {home}` -> `{}`.
pub async fn close(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["home"])?;
    let home = p.text("home")?;
    let kept = {
        let mut homes = locked(&session.homes);
        let missing = || Fault::missing(format!("There is no home {home}."));
        // A turn takes a home with the table of them held.
        if let Some(turn) = homes.get(&home).ok_or_else(missing)?.turn.borrow().as_ref() {
            return Err(running(turn));
        }
        homes.remove(&home).ok_or_else(missing)?
    };
    // Carried out to its end, whatever becomes of the call.
    let session = Arc::clone(session);
    let ending = tokio::spawn(async move {
        let ended = kept.end().await;
        if ended.is_err() {
            // Still the caller's, to be closed again.
            locked(&session.homes).insert(home, kept);
            if session.is_closed() {
                close_all(&session);
            }
        }
        ended
    });
    ending.await.map_err(Fault::internal)??;
    Ok(Value::Object(Map::new()))
}

fn running(turn: &str) -> Fault {
    Fault::new(409, format!("The turn {turn} still runs."))
}

/// Closes every home of a session that has closed, each once the turn that has it is over.
pub fn close_all(session: &Session) {
    let homes: Vec<_> = locked(&session.homes)
        .drain()
        .map(|(_, kept)| kept)
        .collect();
    for kept in homes {
        session.controller.leaving(async move {
            let _ = kept.turn.subscribe().wait_for(Option::is_none).await;
            if let Err(fault) = kept.end().await {
                tracing::warn!("cannot close {}: {}", kept.at.display(), fault.message);
                // The cog may still write it back; once nothing holds it, it is swept away.
                if let Some(homing) = locked(&kept.homing).take() {
                    homing.left();
                }
            }
        });
    }
}

impl Kept {
    /// Has the home written back and taken away, and then the directory it was in, which stays
    /// where that fails.
    async fn end(&self) -> Result<(), Fault> {
        let cog = locked(&self.had).as_ref().map(|had| had.cog.again());
        if let Some(cog) = cog {
            self.closed_by(&cog).await?;
        }
        let homing = locked(&self.homing).take();
        blocking(move || {
            drop(homing);
            Ok(())
        })
        .await
    }

    /// Whether nothing is where the home was.
    fn is_gone(&self) -> bool {
        let there = self.at.symlink_metadata();
        there.is_err_and(|why| why.kind() == std::io::ErrorKind::NotFound)
    }

    /// Has the cog take the home away: one whose channel has ended does that by itself.
    async fn closed_by(&self, cog: &nodes::Held) -> Result<(), Fault> {
        if !cog.node().is_ended() {
            let at = crate::proto::json::from_os(self.at.as_os_str());
            match cog.call("home.close", json!({"at": at})).await {
                Ok(_) => return Ok(()),
                Err(_) if self.is_gone() => return Ok(()),
                Err(fault) if !cog.node().is_ended() => return Err(fault),
                Err(_) => {}
            }
        }
        let gone = async {
            while !self.is_gone() {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        };
        tokio::time::timeout(LEAVING, gone).await.map_err(|_| {
            Fault::internal(format!(
                "The cog that had the home at {} has ended, and has not written it back.",
                self.at.display()
            ))
        })
    }
}

/// What `options` say for `key`, as the cog will be told it: nothing where they say nothing, however
/// they do -- `null`, `false`, an empty text or an empty list.
pub fn said(options: &Map<String, Value>, key: &str) -> Option<String> {
    let one = options
        .get_key_value(key)
        .map(|(key, value)| (key.clone(), value.clone()));
    let written = crate::cog::options::written("", "", &one.into_iter().collect(), &[]).ok()?;
    let word = written.words.last()?;
    let said = word
        .strip_prefix("--")?
        .strip_prefix(key)?
        .strip_prefix('=')?;
    (!said.is_empty()).then(|| said.to_owned())
}

/// The home a turn says, read as the cog will read it.
pub fn read(home: &str) -> Result<Virtual, Fault> {
    Virtual::loads(home).map_err(Fault::refused)
}

/// What the cog will hold a program to by the options `options`, the program started with `env`
/// and in `cwd` as `asked` says them.
pub fn fenced(options: &Map<String, Value>, asked: &Map<String, Value>) -> Result<Fenced, Fault> {
    let fence = match said(options, "fence") {
        None => None,
        Some(said) => {
            let env = asked.get("env").and_then(Value::as_object).map(|env| {
                env.iter()
                    .filter_map(|(name, value)| {
                        let to_os = crate::proto::json::to_os;
                        Some((to_os(name), to_os(value.as_str()?)))
                    })
                    .collect()
            });
            let cwd = asked.get("cwd").and_then(Value::as_str).map(PathBuf::from);
            let _held = seat::hold(env, cwd);
            let fence = Fence::loads(&said).map_err(Fault::refused)?;
            Some(fence).filter(|fence| !fence.open())
        }
    };
    Ok(Fenced(
        fence,
        Sandbox::of(said(options, "sandbox").as_deref()),
    ))
}

/// Takes the home at `at` for `turn`, which is held to `fence`.
pub fn claimed(session: &Session, at: &str, turn: &str, fence: Fenced) -> Result<Claim, Fault> {
    let homes = locked(&session.homes);
    let kept = homes
        .values()
        .find(|kept| kept.at.as_os_str() == crate::proto::json::to_os(at).as_os_str())
        .ok_or_else(|| Fault::missing(format!("There is no home at {at}.")))?;
    if let Some(turn) = kept.turn.borrow().as_ref() {
        return Err(running(turn));
    }
    if let Some(had) = locked(&kept.had).as_ref() {
        if had.fence != fence {
            return Err(Fault::new(
                409,
                format!("The home at {at} was built for a turn held to another fence."),
            ));
        }
        if had.cog.node().is_ended() {
            return Err(Fault::unreachable(format!(
                "The cog that had the home at {at} has ended."
            )));
        }
    }
    kept.turn.send_replace(Some(turn.to_owned()));
    Ok(Claim {
        kept: Arc::clone(kept),
        fence,
    })
}
