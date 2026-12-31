//! A rewind that a flow of this host asks for, which no other run's turn may be open beside.

use std::sync::{Arc, Weak};
use std::time::Duration;

use serde_json::{Value, json};
use tokio::sync::watch;
use tokio::task::AbortHandle;

use super::Host;
use super::holds::{LONGEST, RENEWING};
use crate::desk::{Machine, Working, new_hold};
use crate::seam::Failure;
use crate::seam::env::Placement;
use crate::seam::run::Others;
use crate::wire::Peer;
use crate::wire::peer::CallError;

/// How long the daemon has to say who else works on a machine, one that is just coming up too.
const ASKING: Duration = Duration::from_secs(30);

/// The daemon this host is reached by, while its runner has a link to it.
pub(super) type Daemon = watch::Sender<Option<Peer>>;

/// Every turn of another run waiting to begin, until this is dropped.
struct Alone {
    host: Arc<Host>,
    hold: String,
    /// Has them wait on, once every other host has answered.
    keeps: Option<AbortHandle>,
}

impl Drop for Alone {
    fn drop(&mut self) {
        if let Some(keeps) = &self.keeps {
            keeps.abort();
        }
        self.host.unholds(&self.hold);
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let (daemon, hold) = (self.host.daemon.subscribe(), self.hold.clone());
        // Said until it is heard, for as long as any turn may wait for it.
        runtime.spawn(tokio::time::timeout(LONGEST, async move {
            let _ = says(daemon, "rewound", json!({ "hold": hold })).await;
        }));
    }
}

/// Calls the daemon there is, or the next where that one goes first: what it answers, and where
/// to hear of a daemon after it.
async fn says(
    mut daemon: watch::Receiver<Option<Peer>>,
    method: &str,
    said: Value,
) -> Result<(Value, watch::Receiver<Option<Peer>>), Failure> {
    loop {
        let peer = daemon.wait_for(Option::is_some).await;
        let peer = peer.map_err(refused)?.clone();
        let Some(peer) = peer else { continue };
        match peer.call(method, said.clone()).await {
            Ok(answer) => return Ok((answer, daemon)),
            Err(CallError::Refused(why)) => return Err(refused(why.message)),
            // It has gone, and the runner dials the next.
            Err(CallError::Unsent | CallError::Closed) => {
                daemon.changed().await.map_err(refused)?;
            }
        }
    }
}

fn refused(why: impl std::fmt::Display) -> Failure {
    let why = format!(
        "whether another epic or chat is working here is not known, so nothing is rewound: {why}"
    );
    Failure::new("RewindError", why)
}

impl Host {
    /// Says which daemon this is reached by from now on, or that it is by none.
    pub fn linked(&self, daemon: Option<Peer>) {
        self.daemon.send_replace(daemon);
    }

    /// Has the turns of every run but one wait to begin on a machine, those of every other host
    /// too; and answers which are open there.
    pub(super) async fn rewinds(
        self: &Arc<Self>,
        run: u64,
        at: &Placement,
    ) -> Result<Others, Failure> {
        let (on, hold) = (Machine::of(at), new_hold());
        let mut working = self.holds_but(&hold, Some(on.clone()), Some(run));
        let mut alone = Alone {
            host: self.clone(),
            hold,
            keeps: None,
        };
        let said = json!({"hold": alone.hold, "on": on});
        let asked = says(self.daemon.subscribe(), "rewinding", said.clone());
        let answered = tokio::time::timeout(ASKING, asked).await;
        let (mut answer, daemon) =
            answered.map_err(|_| refused("the daemon does not answer"))??;
        let elsewhere: Vec<Working> =
            serde_json::from_value(answer["working"].take()).map_err(refused)?;
        working.extend(elsewhere);
        let keeps = keeps(Arc::downgrade(self), daemon, alone.hold.clone(), said);
        alone.keeps = Some(tokio::spawn(keeps).abort_handle());
        Ok(Others {
            working,
            waits: Some(Box::new(alone)),
        })
    }
}

/// Has every turn that waits for a rewind wait on while it goes on: here, and wherever the next
/// daemon, which knows nothing of it, has them wait.
async fn keeps(
    host: Weak<Host>,
    mut daemon: watch::Receiver<Option<Peer>>,
    hold: String,
    said: Value,
) {
    let mut renewing = tokio::time::interval(RENEWING);
    loop {
        let linked = tokio::select! {
            changed = daemon.changed() => match changed {
                Ok(()) => daemon.borrow_and_update().clone(),
                Err(_) => return,
            },
            _ = renewing.tick() => {
                let Some(host) = host.upgrade() else { return };
                host.renews(&hold);
                None
            }
        };
        if let Some(peer) = linked {
            let _ = tokio::time::timeout(ASKING, peer.call("rewinding", said.clone())).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use tokio::sync::mpsc;

    use super::*;
    use crate::host::lines::doubles::{Flows, Held};
    use crate::seam::agent::AgentSession;
    use crate::seam::fake::placed;
    use crate::seam::run::Told;
    use crate::wire::{Call, PeerConfig, Serve};

    /// A daemon that is asked, and answers as the test has it.
    struct Asked(mpsc::UnboundedSender<Call>);

    impl Serve for Asked {
        fn serve(&self, call: Call) {
            let _ = self.0.send(call);
        }
    }

    /// The link to a daemon, both of its ends, and what it is asked.
    fn daemon() -> (Peer, Peer, mpsc::UnboundedReceiver<Call>) {
        let (near, far) = tokio::io::duplex(1 << 16);
        let (says, asked) = mpsc::unbounded_channel();
        let peer = |end, serve: Arc<dyn Serve>| {
            let (from, to) = tokio::io::split(end);
            Peer::new(from, to, PeerConfig::SESSION, serve)
        };
        let near = peer(near, Arc::new(crate::wire::peer::Nothing));
        (near, peer(far, Arc::new(Asked(says))), asked)
    }

    /// The next rewind it is asked of, those that are over heard on the way.
    async fn asks(asked: &mut mpsc::UnboundedReceiver<Call>) -> Call {
        loop {
            let call = asked.recv().await.unwrap();
            if call.method == "rewinding" {
                return call;
            }
            call.answer(json!({}));
        }
    }

    /// The daemon says who works on the machine beside this host, a next one where
    /// it goes meanwhile, and is told as the rewind is over; where none does, nothing is rewound.
    #[tokio::test(start_paused = true)]
    async fn the_daemon_is_asked_who_else_works_there() {
        let held = Held::new(Flows::default());
        let told = held.started(&held.client("alice")).await.told().await;
        let at = placed("/work");
        let silent = told.rewinds(&at).await.err().unwrap();
        assert_eq!(silent.kind, "RewindError");
        assert!(silent.message.ends_with("the daemon does not answer"));

        let (near, far, mut asked) = daemon();
        held.host.linked(Some(near));
        let answers = async {
            let first = asks(&mut asked).await;
            far.close();
            held.host.linked(None);
            let (near, far, mut asked) = daemon();
            held.host.linked(Some(near));
            let next = asks(&mut asked).await;
            assert_eq!(next.params, first.params);
            let working = json!([{"of": "the chat c", "role": "chat", "workdir": "/x"}]);
            next.answer(json!({ "working": working }));
            (far, first.params["hold"].clone())
        };
        let (others, (_far, hold)) = tokio::join!(told.rewinds(&at), answers);
        let others = others.unwrap();
        assert_eq!(others.working.len(), 1);
        assert_eq!(others.working[0].of, "the chat c");
        let is = |call: &Call, method: &str| {
            assert_eq!(
                (call.method.as_str(), &call.params["hold"]),
                (method, &hold)
            );
        };
        // Told of again down the next link while it goes on, and that it is over down the one after.
        held.host.linked(None);
        let (near, _far, mut again) = daemon();
        held.host.linked(Some(near));
        is(&again.recv().await.unwrap(), "rewinding");
        held.host.linked(None);
        drop(others);
        tokio::time::sleep(Duration::from_secs(60)).await;
        let (near, _far, mut asked) = daemon();
        held.host.linked(Some(near));
        let over = asked.recv().await.unwrap();
        is(&over, "rewound");
        over.answer(json!({}));

        let refuses = async {
            let call = asks(&mut asked).await;
            call.fail(crate::wire::Fault::new(
                409,
                "The host of /x does not answer.",
            ));
        };
        let (refused, ()) = tokio::join!(told.rewinds(&at), refuses);
        let why = refused.err().unwrap().message;
        assert!(
            why.ends_with("nothing is rewound: The host of /x does not answer."),
            "{why}"
        );
    }

    /// A run's own turns neither count nor wait as its flow rewinds, and those of
    /// another run of this host do both, for as long as the rewind goes on.
    #[tokio::test(start_paused = true)]
    async fn only_the_turns_of_other_runs_wait() {
        let held = Held::new(Flows::default());
        let client = held.client("alice");
        let (near, _far, mut asked) = daemon();
        held.host.linked(Some(near));
        tokio::spawn(async move {
            while let Some(call) = asked.recv().await {
                call.answer(json!({"working": []}));
            }
        });
        let first = held.started(&client).await;
        let (session, its) = (first.opens("coder").await, first.told().await);
        let session: Arc<dyn AgentSession> = session;
        let begins = async |told: &Arc<dyn Told>, session: &Arc<dyn AgentSession>| {
            let begun = told.may_begin(session, true);
            tokio::time::timeout(Duration::from_secs(1), begun)
                .await
                .is_ok()
        };
        assert!(begins(&its, &session).await);
        let at = placed("/work");
        let own = its.rewinds(&at).await.unwrap();
        assert!(own.working.is_empty());
        assert!(begins(&its, &session).await);
        drop(own);

        {
            let mut state = crate::session::lock(&held.host.state);
            state.stopping = state.current.take();
        }
        let next = held.started(&client).await;
        let (another, told) = (next.opens("coder").await, next.told().await);
        let another: Arc<dyn AgentSession> = another;
        let others = told.rewinds(&at).await.unwrap();
        assert_eq!(others.working.len(), 1);
        assert_eq!(others.working[0].of, "an epic of ralph");
        drop(others);
        let others = its.rewinds(&at).await.unwrap();
        assert!(!begins(&told, &another).await);
        tokio::time::sleep(Duration::from_secs(1000)).await;
        assert!(!begins(&told, &another).await, "it is going still");
        drop(others);
        assert!(begins(&told, &another).await);
    }
}
