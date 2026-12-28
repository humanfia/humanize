//! `ingress.sock`: the clients of untrusted carriers, each served as the device of a held secret
//! (REQ-DAEMON-004, REQ-DAEMON-023).

use std::sync::Arc;
use std::time::Duration;

use serde_json::Value;
use time::OffsetDateTime;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite};
use tokio::net::UnixListener;
use tokio::sync::Semaphore;

use crate::api::DaemonApp;
use crate::lifecycle::Log;
use crate::server::{TICK, Whose, is_ours, whose};
use crate::session::{Carried, Sessions};
use crate::store::secrets::{Secrets, is_name};

/// How many connections may await admission at once, for how long each may, and how long a line
/// it says who it is in.
const PENDING: usize = 64;
const PATIENCE: Duration = Duration::from_secs(30);
const LONGEST: usize = 1024;

/// Why one is refused that ended before it said who it is.
const ENDED: &str = "it ended before its downgrade preamble";

/// Takes the connections to `ingress.sock`, each let in on a task of its own.
pub async fn takes(app: Arc<DaemonApp>, listener: UnixListener) {
    let log = app.part::<Log>();
    let pending = Arc::new(Semaphore::new(PENDING));
    loop {
        let stream = match listener.accept().await {
            Ok((stream, _)) => stream,
            Err(why) => {
                log.says(format!("ingress.sock could not take a connection: {why}"));
                tokio::time::sleep(TICK).await;
                continue;
            }
        };
        if !is_ours(&stream, &log) {
            if whose(&stream) == Whose::Gone {
                log.refuses(format!("{ENDED} (ingress.sock)"));
            }
            continue;
        }
        let Ok(place) = pending.clone().try_acquire_owned() else {
            log.refuses(format!("{PENDING} clients are awaiting admission already"));
            continue;
        };
        let (app, log) = (app.clone(), log.clone());
        tokio::spawn(async move {
            let mut pipe = Some(stream.into_split());
            if let Some(why) = refused(&app, &mut pipe).await {
                // Before it is closed, so that the refusals are logged in the order seen.
                log.refuses(why);
            }
            drop(pipe);
            drop(place);
        });
    }
}

/// Admits a client, or says why it is refused: None too where the daemon stops, which is nothing
/// the client did.
async fn refused<R, W>(app: &Arc<DaemonApp>, pipe: &mut Option<(R, W)>) -> Option<String>
where
    R: AsyncRead + Send + Unpin + 'static,
    W: AsyncWrite + Send + Unpin + 'static,
{
    let why = admitted(app, pipe).await.err()?;
    (!app.sessions.is_closed()).then_some(why)
}

/// Takes a client on as the device its carrier vouched for, and its pipe with it, or says why
/// not.
async fn admitted<R, W>(app: &Arc<DaemonApp>, pipe: &mut Option<(R, W)>) -> Result<(), String>
where
    R: AsyncRead + Send + Unpin + 'static,
    W: AsyncWrite + Send + Unpin + 'static,
{
    let Some((from, _)) = pipe else {
        return Ok(());
    };
    let device = tokio::time::timeout(PATIENCE, preamble(from))
        .await
        .map_err(|_| format!("not admitted within {} seconds", PATIENCE.as_secs()))?
        .map_err(|why| format!("{why} (ingress.sock)"))?;
    let secrets = app.part::<Secrets>();
    let asks = {
        let (secrets, device) = (secrets.clone(), device.clone());
        move || secrets.identity(&device)
    };
    let unknown = || format!("unknown or revoked secret {device} (ingress.sock)");
    let found = tokio::task::spawn_blocking(asks.clone()).await;
    let identity = found.ok().flatten().ok_or_else(unknown)?;
    let carried = Carried {
        device: device.clone(),
        identity: identity.clone(),
        reach: None,
    };
    let Some(taken) = pipe.take() else {
        return Ok(());
    };
    // Looked at again once the session is held: a secret changed before that is seen here, and
    // one changed after it finds the session to close, which refuses it where it is not served
    // yet. That it is used, which one that is gone never is, and that it was admitted are written
    // down off the threads that serve, and before it is served: what is left for after that is
    // never done where the daemon stops.
    let admits = {
        let app = app.clone();
        let says = format!("{device} was admitted over ingress.sock");
        move || {
            Sessions::admit(&app, taken, carried, || {
                secrets.used(&identity, OffsetDateTime::now_utc());
                let holds = asks().as_ref() == Some(&identity);
                if holds {
                    app.part::<Log>().says(says);
                }
                holds
            })
            .is_some()
        }
    };
    let held = tokio::task::spawn_blocking(admits).await;
    held.unwrap_or(false).then_some(()).ok_or_else(unknown)
}

/// The device a connector names in the line it writes first, which is that line alone: compact
/// JSON of `trusted`, false, and `device`, a secret's name, each once.
async fn preamble(from: &mut (impl AsyncRead + Unpin)) -> Result<String, &'static str> {
    const NONE: &str = "its first line is not a downgrade preamble";
    let mut line = Vec::new();
    // A byte at a time: what follows the line is the client's.
    loop {
        match from.read_u8().await {
            Err(_) => return Err(ENDED),
            Ok(b'\n') => break,
            Ok(_) if line.len() + 2 > LONGEST => {
                return Err("its first line is longer than a downgrade preamble");
            }
            Ok(one) => line.push(one),
        }
    }
    let said: Value = serde_json::from_slice(&line).map_err(|_| NONE)?;
    let device = said["device"].as_str().filter(|one| is_name(one));
    let members = said.as_object().map_or(0, serde_json::Map::len);
    match device {
        // Written back as it came, it names no member twice and none in another way.
        Some(device)
            if members == 2 && said["trusted"] == false && said.to_string().as_bytes() == line =>
        {
            Ok(device.to_owned())
        }
        _ => Err(NONE),
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;
    use tokio::io::AsyncWriteExt;

    use super::*;
    use crate::places::Places;

    const PHONE: &str = "{\"trusted\":false,\"device\":\"phone\"}\n";

    fn daemon() -> (Arc<DaemonApp>, tempfile::TempDir) {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        app.part::<Secrets>().generate("phone").unwrap();
        (app, root)
    }

    /// What a client of a device writes first.
    fn greeting(device: &str) -> String {
        let line = PHONE.replace("phone", device);
        let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
        let hello = json!({"jsonrpc": "2.0", "id": 1, "method": "session.hello", "params": hello});
        format!("{line}{hello}\n")
    }

    /// asyncapi.yaml, server `ingress`: 30 seconds are given to the whole of the preamble,
    /// however slowly it goes on coming.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_004_a_preamble_too_slow_is_refused() {
        let (app, _root) = daemon();
        for (every, admits) in [(100, true), (1000, false)] {
            let (mut ours, theirs) = tokio::io::duplex(1024);
            let writes = tokio::spawn(async move {
                for one in PHONE.bytes() {
                    tokio::time::sleep(Duration::from_millis(every)).await;
                    if ours.write_u8(one).await.is_err() {
                        return;
                    }
                }
                std::future::pending::<()>().await;
            });
            let said = admitted(&app, &mut Some(tokio::io::split(theirs))).await;
            let late = Err("not admitted within 30 seconds".to_owned());
            assert_eq!(said, if admits { Ok(()) } else { late });
            writes.abort();
        }
    }

    /// REQ-DAEMON-015, REQ-DAEMON-023: a client that comes as the daemon stops is let go of, and
    /// not said to have a secret that is unknown.
    #[tokio::test]
    async fn req_daemon_015_a_client_that_comes_as_the_daemon_stops_is_not_refused() {
        let (app, _root) = daemon();
        for (stops, device, said) in [
            (false, "tablet", Some("unknown or revoked secret tablet")),
            (true, "tablet", None),
            (true, "phone", None),
        ] {
            if stops {
                app.sessions.closes();
            }
            let (mut ours, theirs) = tokio::io::duplex(1024);
            ours.write_all(greeting(device).as_bytes()).await.unwrap();
            let why = refused(&app, &mut Some(tokio::io::split(theirs))).await;
            let whole = said.map(|said| format!("{said} (ingress.sock)"));
            assert_eq!(why, whole, "{device}, as it stops: {stops}");
            let mut answered = String::new();
            let reads = ours.read_to_string(&mut answered);
            let closed = tokio::time::timeout(Duration::from_secs(5), reads).await;
            assert!(closed.is_ok(), "{device} is still connected");
            assert_eq!(answered, "");
        }
        let listed = app.part::<Secrets>().listed().unwrap();
        assert!(
            listed[0]["used"].is_null(),
            "no session was admitted: {listed}"
        );
    }

    /// Has nobody write the secrets until told to go on.
    async fn stalled(
        app: &DaemonApp,
    ) -> (std::sync::mpsc::Sender<()>, std::thread::JoinHandle<()>) {
        let secrets = app.part::<Secrets>();
        let (stalls, stalled) = tokio::sync::oneshot::channel();
        let (frees, freed) = std::sync::mpsc::channel::<()>();
        let stalling = std::thread::spawn(move || {
            secrets.stalled(|| {
                stalls.send(()).unwrap();
                let _ = freed.recv();
            });
        });
        stalled.await.unwrap();
        (frees, stalling)
    }

    /// openrpc.json `secrets.list`: a session is answered only once its secret is written down as
    /// used.
    #[tokio::test]
    async fn req_daemon_004_a_secret_is_used_before_its_session_is_served() {
        let (app, _root) = daemon();
        let secrets = app.part::<Secrets>();
        let (frees, stalling) = stalled(&app).await;
        let (mut ours, theirs) = tokio::io::duplex(1 << 16);
        ours.write_all(greeting("phone").as_bytes()).await.unwrap();
        let admits = {
            let app = app.clone();
            tokio::spawn(async move {
                let mut pipe = Some(tokio::io::split(theirs));
                admitted(&app, &mut pipe).await
            })
        };
        let early = tokio::time::timeout(Duration::from_millis(500), ours.read_u8()).await;
        assert!(early.is_err(), "answered before the secret was used");
        frees.send(()).unwrap();
        assert_eq!(ours.read_u8().await.unwrap(), b'{');
        let listed = secrets.listed().unwrap();
        assert!(listed[0]["used"].is_string(), "{listed}");
        admits.await.unwrap().unwrap();
        stalling.join().unwrap();
    }

    /// What a log wrote.
    #[derive(Clone, Default)]
    struct Written(Arc<std::sync::Mutex<Vec<u8>>>);

    impl std::io::Write for Written {
        fn write(&mut self, some: &[u8]) -> std::io::Result<usize> {
            self.0.lock().unwrap().extend(some);
            Ok(some.len())
        }

        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    /// asyncapi.yaml, server `ingress`: an admission is logged. It is by the time the session is
    /// served, as whatever is left to do once that is may never be done where the daemon stops.
    #[tokio::test(flavor = "multi_thread")]
    async fn req_daemon_004_an_admission_is_logged_before_its_session_is_served() {
        let (app, _root) = daemon();
        let written = Written::default();
        app.keeps(Log::to(written.clone()));
        let (frees, stalling) = stalled(&app).await;
        let (mut ours, theirs) = tokio::io::duplex(1 << 16);
        ours.write_all(greeting("phone").as_bytes()).await.unwrap();
        let mut pipe = Some(tokio::io::split(theirs));
        let mut admits = std::pin::pin!(admitted(&app, &mut pipe));
        while app.sessions.listed().is_empty() {
            let turn = tokio::time::timeout(Duration::from_millis(1), &mut admits).await;
            assert!(turn.is_err(), "let in before the secret was used");
        }
        // From here on it is given no turn.
        frees.send(()).unwrap();
        stalling.join().unwrap();
        assert_eq!(ours.read_u8().await.unwrap(), b'{');
        app.part::<Log>().closes();
        let said = String::from_utf8(written.0.lock().unwrap().clone()).unwrap();
        assert!(
            said.contains("phone was admitted over ingress.sock"),
            "{said:?}"
        );
    }

    /// asyncapi.yaml, server `ingress`: a device refused does not stand in the log as admitted. One
    /// whose secret goes while its session is held is refused alone; where only its session is
    /// found to be closed, once it was admitted and before it is served, that it was refused is
    /// said after that.
    #[tokio::test(flavor = "multi_thread")]
    async fn req_daemon_023_a_device_that_is_not_served_is_logged_as_refused() {
        const ADMITTED: &str = "phone was admitted over ingress.sock";
        const REFUSED: &str = "a client of an untrusted carrier was refused: \
                               unknown or revoked secret phone (ingress.sock)";
        for (goes, expected) in [(true, vec![REFUSED]), (false, vec![ADMITTED, REFUSED])] {
            let (app, _root) = daemon();
            let written = Written::default();
            app.keeps(Log::to(written.clone()));
            let identity = app.part::<Secrets>().identity("phone").unwrap();
            let (frees, stalling) = stalled(&app).await;
            let (mut ours, theirs) = tokio::io::duplex(1024);
            ours.write_all(greeting("phone").as_bytes()).await.unwrap();
            let admits = {
                let app = app.clone();
                tokio::spawn(
                    async move { refused(&app, &mut Some(tokio::io::split(theirs))).await },
                )
            };
            while app.sessions.listed().is_empty() {
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
            if goes {
                std::fs::remove_file(app.places.secrets_json()).unwrap();
            } else {
                app.sessions.rekeyed(&identity);
            }
            frees.send(()).unwrap();
            stalling.join().unwrap();
            let log = app.part::<Log>();
            log.refuses(admits.await.unwrap().expect("it is not served"));
            let mut answered = String::new();
            ours.read_to_string(&mut answered).await.unwrap();
            assert_eq!(answered, "");
            log.closes();
            let said = String::from_utf8(written.0.lock().unwrap().clone()).unwrap();
            let said = said
                .lines()
                .map(|one| one.split_once("hmz-daemon: ").unwrap().1);
            assert_eq!(said.collect::<Vec<_>>(), expected);
        }
    }

    /// REQ-DAEMON-023: a secret changed as a client is let in under it leaves no session of it.
    #[tokio::test]
    async fn req_daemon_023_a_secret_changed_as_a_client_comes_in() {
        let (app, _root) = daemon();
        let secrets = app.part::<Secrets>();
        for _ in 0..50 {
            let (mut ours, theirs) = tokio::io::duplex(1024);
            ours.write_all(PHONE.as_bytes()).await.unwrap();
            let changes = async {
                let (secrets, sessions) = (secrets.clone(), app.clone());
                let changed = tokio::task::spawn_blocking(move || {
                    let gone = secrets.rotate("phone").unwrap().gone.unwrap();
                    sessions.sessions.rekeyed(&gone);
                    secrets.identity("phone").unwrap()
                });
                changed.await.unwrap()
            };
            let mut pipe = Some(tokio::io::split(theirs));
            let admits = admitted(&app, &mut pipe);
            let (_, now) = tokio::join!(admits, changes);
            for one in app.sessions.listed() {
                assert_eq!(one.identity, now);
                one.close();
            }
        }
    }

    /// REQ-DAEMON-023: a session is closed by the value it was let in under. One let in under the
    /// value that took its place stays, though the daemon hears only then that the old one went.
    #[tokio::test]
    async fn req_daemon_023_the_old_sessions_of_a_secret_made_again_close_late() {
        for rotates in [true, false] {
            let (app, _root) = daemon();
            let secrets = app.part::<Secrets>();
            let mut ours = Vec::new();
            let mut gone = String::new();
            for is_again in [false, true] {
                if is_again && rotates {
                    gone = secrets.rotate("phone").unwrap().gone.unwrap();
                } else if is_again {
                    gone = secrets.revoke("phone").unwrap().unwrap();
                    secrets.generate("phone").unwrap();
                }
                let (mut mine, theirs) = tokio::io::duplex(1024);
                mine.write_all(PHONE.as_bytes()).await.unwrap();
                let said = admitted(&app, &mut Some(tokio::io::split(theirs))).await;
                assert_eq!(said, Ok(()));
                ours.push(mine);
            }
            assert_eq!(app.sessions.listed().len(), 2);
            app.sessions.rekeyed(&gone);
            let left = app.sessions.listed();
            let left: Vec<_> = left.iter().map(|one| Some(one.identity.clone())).collect();
            assert_eq!(left, [secrets.identity("phone")], "rotated: {rotates}");
        }
    }
}
