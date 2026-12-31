//! This machine's `coganchor controller`, by which every other machine is reached.
//!
//! One controller runs for a user on a machine, apart from the daemon and its runners, and serves
//! `protocol/coganchor/openrpc.json` on `<machine>/coganchor.sock`. Whichever process needs it
//! first starts it; nothing here ever stops it.
//!
//! # Reaching a machine
//!
//! A [`CogAnchorClient`] opens sessions to it. A session carries any number of calls at once, and
//! what it started ends with it: [`CogAnchorClient::shared`] is the one this process keeps, and
//! [`Controller::open`] one of the caller's own. One whose connection goes is connected again by
//! its next call; a call it went under fails with [`failure::is_gone`] and is never made again
//! here, and every handle it held is refused from then on, so what they stood for is opened anew.
//!
//! ```text
//! let session = app.coganchor.shared();
//! let anchor = Anchor::open(&session, "ssh://box", &[("/", "/")], None).await?;
//! let bytes = anchor.read("/etc/hostname").await?;
//! let ran = anchor.start(Start::new(["make"], "/src")).await?.collect(b"", 1 << 20).await?;
//! ```
//!
//! - An environment opens an [`anchor::Anchor`] at its target and works through it: files, and
//!   commands as [`running::Running`]. An export of a workspace alone keeps file calls beneath it.
//! - A terminal is an [`anchor::Start`] with `tty` set, read, typed at and resized through the
//!   [`running::Running`] it answers. What it writes unread is bounded: past a mebibyte the
//!   command is held until half of that is read.
//! - A flow on another machine is a [`flows::Worker`], started with a callbacks handle of
//!   [`ControllerSession::answers`], through which alone it calls back.
//! - A connection from another machine is an [`tunnel::Tunnel`].
//!
//! Everything started is ended by dropping it. A call dropped before its answer is given up; one
//! that opens or starts something is carried to its end all the same, and what it made then ended.
//!
//! Turns of agents, with their crossings and the tailing of their logs, are the harness drivers'
//! to take: a driver's process has a session of its own to the same controller.
//!
//! `fake::FakeController` is a double of all this, with the feature `fakes`.

pub mod anchor;
pub mod failure;
#[cfg(any(test, feature = "fakes"))]
pub mod fake;
#[cfg(any(test, feature = "fakes"))]
mod fake_files;
#[cfg(any(test, feature = "fakes"))]
mod fake_session;
#[cfg(test)]
mod fake_tests;
pub mod fence;
pub mod flows;
pub mod homes;
mod link;
pub mod program;
pub mod running;
mod session;
mod starting;
pub mod target;
pub mod tunnel;
pub mod turns;

use std::future::Future;
use std::sync::{Arc, OnceLock};

use async_trait::async_trait;

use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};

/// The protocol spoken to it: the least that has all that is needed here, so that a controller
/// an older Humanize left running is used.
pub const PROTOCOL: &str = "2.5.0";
/// The one that has `homes.*`, `turns.hold` and `tree` of `turns.signal`, which the programs of a
/// harness driver need.
const KEEPING: &str = "2.7.0";

/// The most bytes of a file, or of what is typed at a command, one call carries.
pub const CHUNK: usize = 1 << 20;

/// What a process is to the controller.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Daemon,
    /// A runner of flows and chats.
    Worker,
}

impl Kind {
    fn as_str(self) -> &'static str {
        match self {
            Self::Daemon => "daemon",
            Self::Worker => "worker",
        }
    }
}

/// Opens sessions to the controller of this machine.
pub struct CogAnchorClient {
    places: Places,
    kind: Kind,
    protocol: &'static str,
    shared: OnceLock<Arc<dyn ControllerSession>>,
}

impl CogAnchorClient {
    /// The daemon's own.
    pub fn new(places: Places) -> Self {
        Self::of(places, Kind::Daemon)
    }

    pub fn of(places: Places, kind: Kind) -> Self {
        Self {
            places,
            kind,
            protocol: PROTOCOL,
            shared: OnceLock::new(),
        }
    }

    /// As it is, but that a controller is refused that does not hold what a turn writes, kill it
    /// with all it started and keep a virtual home between two of them.
    pub fn keeping(self) -> Self {
        Self {
            protocol: KEEPING,
            ..self
        }
    }

    /// The one session this process keeps, connected by the first call made of it.
    pub fn shared(&self) -> Arc<dyn ControllerSession> {
        let made = || -> Arc<dyn ControllerSession> { self.session() };
        self.shared.get_or_init(made).clone()
    }

    fn session(&self) -> Arc<session::Session> {
        Arc::new(session::Session::new(
            self.places.clone(),
            self.kind,
            self.protocol,
        ))
    }
}

#[async_trait]
impl Controller for CogAnchorClient {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        let session = self.session();
        session.connects().await?;
        Ok(session)
    }
}

/// Carries something to its end whether or not whoever asked still waits, so that what it made
/// is always held by somebody, and ended by being dropped.
async fn carried<T: Send + 'static>(
    does: impl Future<Output = Result<T, Failure>> + Send + 'static,
) -> Result<T, Failure> {
    match tokio::spawn(does).await {
        Ok(said) => said,
        Err(why) => Err(Failure::unanswered(&why)),
    }
}
