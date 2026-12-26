//! The daemon itself: its sockets, its record, and how long it stays.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Context, bail};
use serde::Deserialize;
use serde_json::json;
use tokio::io::AsyncReadExt;
use tokio::net::{UnixListener, UnixStream};
use tokio::signal::unix::{SignalKind, signal};
use tokio::sync::Semaphore;

use crate::api::{BEGUN, DaemonApp};
use crate::places::{FileLock, Places, atomic_write};
use crate::rpc::PROTOCOL_VERSION;
use crate::session::{Carried, Sessions};
use crate::store::secrets;

/// How many connections of untrusted carriers may be saying who they are at once, for how long
/// each may, and how long a line it says it in.
const INGRESS_PENDING: usize = 64;
const INGRESS_PATIENCE: Duration = Duration::from_secs(30);
const INGRESS_LINE: usize = 1024;

/// How long the daemon stays with nobody left, and with nobody ever come.
const LINGERING: Duration = Duration::from_secs(2);
const GRACE: Duration = Duration::from_secs(60);
const TICK: Duration = Duration::from_millis(100);
/// How long the calls still being carried out as the daemon stops are given to be given up.
const STOPPING: Duration = Duration::from_secs(5);

/// Serves this machine until it is told to stop, or, where not `kept`, until nobody is left.
/// `ready` is called once it listens and has taken on the runners left running.
pub async fn serves(kept: bool, ready: impl FnOnce()) -> anyhow::Result<()> {
    let mut terminated = signal(SignalKind::terminate())?;
    let mut interrupted = signal(SignalKind::interrupt())?;
    let _hangups = signal(SignalKind::hangup())?;

    let places = Places::resolve();
    places.ensure_dirs()?;
    let Some(_lock) = FileLock::try_exclusive(&places.daemon_lock())? else {
        let record = crate::hosts::recorded(&places.daemon_json());
        bail!("a daemon is already running (pid {})", record["pid"]);
    };
    let bound = Bound::new(&places)?;
    let app = DaemonApp::new(places.clone());
    for begins in BEGUN {
        begins(&app);
    }
    let listening = [
        tokio::spawn(accepts(app.clone(), bound.listen(&places.daemon_sock())?)),
        tokio::spawn(ingress(app.clone(), bound.listen(&places.ingress_sock())?)),
    ];
    let record = json!({
        "pid": std::process::id(), "started": secrets::utc_stamp(),
        "kind": "daemon", "protocol": PROTOCOL_VERSION,
    });
    let record = serde_json::to_vec_pretty(&record)?;
    atomic_write(&places.daemon_json(), &record, 0o600)?;

    let serving = async {
        app.hosts.adopted().await;
        ready();
        if kept {
            std::future::pending::<()>().await;
        }
        deserted(&app).await;
    };
    tokio::select! {
        () = serving => {}
        _ = terminated.recv() => {}
        _ = interrupted.recv() => {
            // Another is somebody at a terminal cutting the stopping short.
            tokio::spawn(async move {
                interrupted.recv().await;
                std::process::exit(0);
            });
        }
    }
    for one in listening {
        one.abort();
    }
    app.hosts.release_all();
    for session in app.sessions.listed() {
        session.close();
    }
    // What a call runs ends with it, and what it was making is taken away.
    let _ = tokio::time::timeout(STOPPING, app.sessions.going.ended()).await;
    Ok(())
}

/// Waits until nobody is served and no host is held, and have not been for a while.
async fn deserted(app: &DaemonApp) {
    let began = Instant::now();
    loop {
        tokio::time::sleep(TICK).await;
        if let ((Some(sessions), served), (Some(hosts), held)) =
            (app.sessions.alone(), app.hosts.alone())
        {
            let alone = sessions.min(hosts);
            if (served || held) && alone > LINGERING || began.elapsed() > GRACE && alone > GRACE {
                return;
            }
        }
    }
}

/// The files a daemon that runs has, taken away as it goes.
struct Bound(Places);

impl Bound {
    fn new(places: &Places) -> anyhow::Result<Self> {
        let bound = Self(places.clone());
        bound.clears();
        Ok(bound)
    }

    fn listen(&self, at: &Path) -> anyhow::Result<UnixListener> {
        let listener = UnixListener::bind(at).with_context(|| format!("bind {}", at.display()))?;
        fs::set_permissions(at, fs::Permissions::from_mode(0o600))?;
        Ok(listener)
    }

    fn clears(&self) {
        for one in [
            self.0.daemon_sock(),
            self.0.ingress_sock(),
            self.0.daemon_json(),
        ] {
            let _ = fs::remove_file(one);
        }
    }
}

impl Drop for Bound {
    fn drop(&mut self) {
        self.clears();
    }
}

/// Whether a connection is of this user's own process.
fn ours(stream: &UnixStream) -> bool {
    let uid = nix::unistd::geteuid().as_raw();
    stream.peer_cred().is_ok_and(|one| one.uid() == uid)
}

/// The next connection; one that fails, as for want of descriptors, is tried again in a while.
async fn accepted(listener: &UnixListener) -> UnixStream {
    loop {
        match listener.accept().await {
            Ok((stream, _)) if ours(&stream) => return stream,
            Ok(_) => {}
            Err(_) => tokio::time::sleep(TICK).await,
        }
    }
}

async fn accepts(app: Arc<DaemonApp>, listener: UnixListener) {
    loop {
        let stream = accepted(&listener).await;
        Sessions::admit(&app, stream.into_split(), Carried::local(), || true);
    }
}

async fn ingress(app: Arc<DaemonApp>, listener: UnixListener) {
    let pending = Arc::new(Semaphore::new(INGRESS_PENDING));
    loop {
        let stream = accepted(&listener).await;
        let Ok(permit) = pending.clone().try_acquire_owned() else {
            continue;
        };
        let app = app.clone();
        tokio::spawn(async move {
            downgraded(&app, stream).await;
            drop(permit);
        });
    }
}

/// What a carrier says of the client it carries, ahead of anything that client says.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Preamble {
    trusted: bool,
    device: String,
}

/// Takes on a client its carrier vouched for as the device of a secret, and nothing more
/// (REQ-DAEMON-004); the connection is dropped where it did not.
async fn downgraded(app: &Arc<DaemonApp>, mut stream: UnixStream) {
    let mut said = Vec::new();
    let reads = async {
        // A byte at a time: what follows the line is the client's.
        while said.last() != Some(&b'\n') && said.len() < INGRESS_LINE {
            said.push(stream.read_u8().await.ok()?);
        }
        serde_json::from_slice::<Preamble>(&said).ok()
    };
    let Ok(Some(preamble)) = tokio::time::timeout(INGRESS_PATIENCE, reads).await else {
        return;
    };
    let held = app.places.secrets_json();
    let device = preamble.device;
    let Some(identity) = secrets::identity(&held, &device).filter(|_| !preamble.trusted) else {
        return;
    };
    let carried = Carried {
        device: device.clone(),
        identity: identity.clone(),
        reach: None,
    };
    Sessions::admit(app, stream.into_split(), carried, || {
        secrets::identity(&held, &device).as_deref() == Some(&identity)
    });
}
