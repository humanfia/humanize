//! What a runner that died had others start for it on this machine, until none of it is left: each
//! is ended by who started it, as that sees that the runner is gone.

use std::collections::HashSet;
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::time::Duration;

use tokio::time::Instant;

use crate::lifecycle::logs;
use crate::trace::noted::Noted;
use crate::trace::own;
use crate::trace::processes::{Machine, Table as _, variable};

/// How long it is given to be gone.
const LEAVING: Duration = Duration::from_secs(10);
/// How long a worker is looked for that was being started as the runner died: it may only come up
/// then.
const COMING: Duration = Duration::from_secs(1);
/// How often it is looked for.
const LOOKING: Duration = Duration::from_millis(100);
/// How much earlier than it was asked for a process may seem to have started: the system says when
/// the machine did to the second.
const ROUNDED: f64 = 2.0;

/// What a flow worker, and all it starts, is told how to call back by: `<token>:<socket>`.
const CALLBACK: &str = "HMZ_FLOW_CALLBACK";
/// Where in the machine directory coganchor has the sockets of the workers, each in a directory of
/// its own.
const SOCKETS: &str = "tmp";

/// Waits until no flow worker and no CLI a dead runner had others start is there any more, for
/// [`LEAVING`] at most: those noted in the file it `held`, and a worker that was being started, of
/// which only its environment says what it is.
pub(super) async fn outlasts_none(held: &File, machine: &Path) {
    let mut noted = match Noted::read(held) {
        Ok(noted) => noted,
        Err(why) => {
            return logs(format_args!(
                "what a dead runner had started is unknown: {why}"
            ));
        }
    };
    let began = Instant::now();
    if let Some(since) = noted.starting {
        while began.elapsed() < LEAVING {
            let sockets = machine.join(SOCKETS);
            let unnoted = tokio::task::spawn_blocking(move || workers(&sockets, since)).await;
            if unnoted.unwrap_or_default().is_empty() && began.elapsed() >= COMING {
                break;
            }
            tokio::time::sleep(LOOKING).await;
        }
    }
    loop {
        let left = noted.left();
        if left == 0 {
            return;
        }
        if began.elapsed() > LEAVING {
            return logs(format_args!(
                "{left} of the flow workers and CLIs a dead runner had started are there still"
            ));
        }
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
}

/// The processes started since a time, in epoch seconds, that call back on a socket under a
/// directory: flow workers and what they started, but for those of this process, and of the flow
/// this one was started by itself.
fn workers(sockets: &Path, since: f64) -> Vec<i32> {
    let resolved = |at: PathBuf| fs::canonicalize(&at).unwrap_or(at);
    let sockets = resolved(sockets.to_owned());
    let mut table = Machine::default();
    let mut own = own::roots().started;
    own.push(std::process::id() as i32);
    let own = own.iter().filter_map(|pid| variable(*pid, CALLBACK));
    let own: HashSet<String> = own.collect();
    let is_its = |said: &str| {
        let socket = said.split_once(':').map(|one| Path::new(one.1));
        let under = socket.and_then(Path::parent).and_then(Path::parent);
        let is_there =
            |under: &Path| under.ends_with(SOCKETS) && resolved(under.to_owned()) == sockets;
        under.is_some_and(is_there) && !own.contains(said)
    };
    let mut all = table.running();
    all.retain(|one| {
        let about = table.about(one);
        about.is_some_and(|about| !about.ended && about.began >= since - ROUNDED)
            && variable(one.pid, CALLBACK).is_some_and(|said| is_its(&said))
    });
    all.iter().map(|one| one.pid).collect()
}
