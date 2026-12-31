use std::fs::{self, File};
use std::os::fd::AsRawFd;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::path::Path;

use crate::wire::{Call, Peer, PeerConfig, Serve};
use async_trait::async_trait;
use serde_json::json;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::sync::mpsc;

use super::*;
use crate::aichan::reach::Reach;
use crate::api::DaemonApp;
use crate::session::{Carried, Sessions};

mod attaching;

struct Daemon {
    root: tempfile::TempDir,
    app: Arc<DaemonApp>,
}

/// What came down a link, by method.
type Asked = mpsc::UnboundedReceiver<(String, Value)>;

/// The far end of a link: answers `{}` to every call, and keeps it.
struct Far(mpsc::UnboundedSender<(String, Value)>);

impl Serve for Far {
    fn serve(&self, call: Call) {
        let _ = self.0.send((call.method.clone(), json!(call.params)));
        let answer = match call.method.as_str() {
            "env_on" => {
                json!({"ok": true, "on": {"driver": "local", "provider": "", "target": null}})
            }
            "hold" => json!({"working": [{"of": "e1", "role": "one", "workdir": "/work"}]}),
            _ => json!({"ok": true}),
        };
        call.answer(answer);
    }
}

impl Daemon {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        fs::create_dir_all(app.places.machine.join("hosts")).unwrap();
        Self { root, app }
    }

    fn hosts(&self) -> &Arc<Hosts> {
        &self.app.hosts
    }

    fn session(&self, reach: Option<Reach>) -> (Arc<Session>, Peer, Asked) {
        let (near, far) = tokio::io::duplex(1 << 20);
        let carried = Carried {
            reach,
            ..Carried::local()
        };
        let session = Sessions::admit(&self.app, tokio::io::split(near), carried, || true);
        let (says, asked) = mpsc::unbounded_channel();
        let (from, to) = tokio::io::split(far);
        let far = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Far(says)));
        (session.unwrap(), far, asked)
    }

    /// Dials as a runner of a slot, and is taken on.
    fn dials(&self, slot: &str, version: &str) -> (Peer, Asked) {
        let (session, far, asked) = self.session(None);
        let said = json!({
            "workspace": "/work", "slot": slot, "pid": 1, "started": "", "protocol": "5.0.0",
            "version": version,
        });
        self.hosts().hello(&session, &said).unwrap();
        (far, asked)
    }

    /// The host of a workspace, whose end of the link is served by the test.
    fn serves(&self, workspace: &str, serve: Arc<dyn Serve>) -> (Peer, Arc<Hosted>) {
        let (near, far) = tokio::io::duplex(1 << 20);
        let near = tokio::io::split(near);
        let session = Sessions::admit(&self.app, near, Carried::local(), || true);
        let (from, to) = tokio::io::split(far);
        let far = Peer::new(from, to, PeerConfig::SESSION, serve);
        let said = json!({
            "workspace": workspace, "slot": "", "pid": 1, "started": "", "protocol": "5.0.0",
            "version": "9999.0",
        });
        self.hosts().hello(&session.unwrap(), &said).unwrap();
        (far, self.hosts().get(workspace, "").unwrap())
    }

    fn record(&self, slot: &str, said: &Value) -> (PathBuf, File) {
        let record = self.app.places.host_record("/work", slot);
        fs::write(&record, said.to_string()).unwrap();
        let lock = File::create(format!("{}.lock", record.display())).unwrap();
        (record, lock)
    }
}

/// Holds the lock a runner holds while it runs.
fn runs(lock: &File) {
    // SAFETY: the descriptor is this file's, open for as long as the call.
    assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) }, 0);
}

fn left(state: &str, status: Value) -> Value {
    let now = std::time::SystemTime::now().duration_since(std::time::SystemTime::UNIX_EPOCH);
    json!({
        "pid": 0, "started": now.unwrap().as_secs_f64(), "workspace": "/work", "slot": "",
        "state": state, "status": status,
    })
}

/// What each record of a runner in a directory says.
fn kept(hosts: &Path) -> Vec<Value> {
    let records = fs::read_dir(hosts).unwrap().flatten().map(|one| one.path());
    let records = records.filter(|one| one.extension().is_some_and(|kind| kind == "json"));
    records.map(|one| recorded(&one)).collect()
}

/// Keeps what it is asked to settle, `held` being what must have gone by then.
#[derive(Default)]
struct Settled {
    all: Mutex<Vec<Left>>,
    /// How many more times it fails.
    fails: Mutex<usize>,
    held: Mutex<Option<std::process::Child>>,
    /// Whether what it fails for lasts.
    lasts: Mutex<bool>,
    /// Where there must still be a record of the runner as it is first asked.
    records: Mutex<Option<PathBuf>>,
    /// How often it was asked, how many times at once now, and at most.
    asked: Mutex<(usize, usize, usize)>,
}

#[async_trait]
impl Settling for Settled {
    async fn settles(&self, left: &Left) -> anyhow::Result<()> {
        if let Some(records) = lock(&self.records).take() {
            let pids: Vec<_> = kept(&records)
                .iter()
                .map(|one| one["pid"].as_u64())
                .collect();
            assert_eq!(
                pids,
                [left.pid.map(u64::from)],
                "no record says what is settled"
            );
        }
        {
            let mut asked = lock(&self.asked);
            *asked = (asked.0 + 1, asked.1 + 1, asked.2.max(asked.1 + 1));
        }
        // Long enough for another to come upon it.
        tokio::time::sleep(Duration::from_millis(50)).await;
        lock(&self.asked).1 -= 1;
        if *lock(&self.fails) > 0 {
            *lock(&self.fails) -= 1;
            if *lock(&self.lasts) {
                let why = std::io::ErrorKind::PermissionDenied.into();
                return Err(crate::epic::Unsettled::Own(why).into());
            }
            let why = std::io::Error::from_raw_os_error(libc::EIO);
            return Err(crate::epic::Unsettled::Own(why).into());
        }
        let held = lock(&self.held).take();
        if let Some(mut held) = held {
            for _ in 0..100 {
                if held.try_wait()?.is_some() {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
            let killed = held.try_wait()?.is_some();
            let _ = held.kill();
            anyhow::ensure!(killed, "it goes on");
        }
        lock(&self.all).push(left.clone());
        Ok(())
    }
}

/// REQ-DAEMON-026: a runner that ended well leaves nothing to settle; one that did not has its
/// runs settled, and only then its record removed.
#[tokio::test]
async fn req_daemon_026_what_a_runner_left_is_settled() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let settled = Arc::new(Settled::default());
    hosts.settled_by(settled.clone());
    let mut said = left("running", Value::Null);
    said["pid"] = json!(999_999_999);
    let (record, _) = daemon.record("", &said);
    let records = record.parent().unwrap().to_owned();
    *lock(&settled.records) = Some(records.clone());
    assert!(hosts.settles(&record).await.unwrap());
    assert!(!record.exists());
    assert_eq!(*lock(&settled.records), None);
    assert!(kept(&records).is_empty());
    let theirs = Left {
        workspace: "/work".to_owned(),
        slot: String::new(),
        pid: Some(999_999_999),
        started: said["started"].as_f64().unwrap(),
        status: None,
    };
    assert_eq!(lock(&settled.all).pop(), Some(theirs));

    for (said, status) in [
        (left("ended", json!(0)), None),
        (json!({"pid": 0, "earlier": true}), None),
        (left("ended", json!(1)), Some(Some(1))),
        (left("running", Value::Null), Some(None)),
    ] {
        let (record, _) = daemon.record("", &said);
        assert!(hosts.settles(&record).await.unwrap());
        assert!(!record.exists(), "{said}");
        let took = lock(&settled.all).pop();
        assert_eq!(took.map(|one| one.status), status, "{said}");
    }

    let (record, lock_of) = daemon.record("", &left("running", Value::Null));
    runs(&lock_of);
    assert!(!hosts.settles(&record).await.unwrap());
    assert!(record.exists(), "one that runs is let be");
    drop(lock_of);
    fs::remove_file(format!("{}.lock", record.display())).unwrap();
    hosts.settles(&record).await.unwrap();
    assert!(!record.exists());
    assert!(lock(&settled.all).is_empty());
}

/// REQ-DAEMON-026: what one runner left keeps nothing of the next on its slot: its record goes
/// though it could not be settled, and that is tried again while the next runs, dies and has its
/// own group killed.
#[tokio::test]
async fn req_daemon_026_a_failed_settling_is_apart_from_the_slot() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let settled = Arc::new(Settled::default());
    hosts.settled_by(settled.clone());
    *lock(&settled.fails) = usize::MAX;
    let mut pids = Vec::new();
    for _ in 0..2 {
        let (pid, mut started) = leaderless();
        pids.push(Some(pid));
        let mut said = left("running", Value::Null);
        said["pid"] = json!(pid);
        let (record, _) = daemon.record("", &said);
        assert!(hosts.settles(&record).await.unwrap());
        assert!(!record.exists());
        waits(|| started.try_wait().unwrap().is_some()).await;
    }
    assert!(lock(&settled.all).is_empty());
    // A third has the slot by now, and is let be.
    let (record, lock_of) = daemon.record("", &left("running", Value::Null));
    runs(&lock_of);
    *lock(&settled.fails) = 0;
    waits(|| lock(&settled.all).len() == 2).await;
    let mut took: Vec<_> = lock(&settled.all).iter().map(|one| one.pid).collect();
    took.sort();
    pids.sort();
    assert_eq!(took, pids);
    assert!(record.exists());
}

/// REQ-DAEMON-026: two that come upon what a runner left at once settle it once, and it goes on
/// being tried though the one that failed was not the one that stayed.
#[tokio::test]
async fn req_daemon_026_a_contended_settling_goes_on() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let settled = Arc::new(Settled::default());
    hosts.settled_by(settled.clone());
    *lock(&settled.fails) = 2;
    let (record, _) = daemon.record("", &left("running", Value::Null));
    let (first, ()) = tokio::join!(hosts.settles(&record), hosts.sees_settled(&record));
    assert!(first.unwrap());
    assert!(!record.exists());
    waits(|| !lock(&settled.all).is_empty()).await;
    tokio::time::sleep(Duration::from_millis(1500)).await;
    assert_eq!(lock(&settled.all).len(), 1);
}

/// REQ-DAEMON-026: a record that cannot be removed names no runner after, whose number would be
/// killed again.
#[tokio::test]
async fn req_daemon_026_a_record_that_stays_names_nobody() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let settled = Arc::new(Settled::default());
    hosts.settled_by(settled.clone());
    let (record, _) = daemon.record("", &left("running", Value::Null));
    let may = |mode| {
        let mode = fs::Permissions::from_mode(mode);
        fs::set_permissions(record.parent().unwrap(), mode).unwrap();
    };
    may(0o500);
    for _ in 0..2 {
        let _ = hosts.settles(&record).await;
    }
    may(0o700);
    assert_eq!(recorded(&record), Value::Null);
    assert_eq!(lock(&settled.all).len(), 1);
}

/// REQ-DAEMON-026: a runner whose record can be neither removed nor emptied has its group killed
/// and its runs settled once, however often its slot is opened.
#[tokio::test]
async fn req_daemon_026_a_record_nobody_can_change_is_settled_once() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let settled = Arc::new(Settled::default());
    hosts.settled_by(settled.clone());
    let (pid, mut first) = leaderless();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(pid);
    let (record, _) = daemon.record("", &said);
    let may = |mode, of| {
        fs::set_permissions(&record, fs::Permissions::from_mode(of)).unwrap();
        let mode = fs::Permissions::from_mode(mode);
        fs::set_permissions(record.parent().unwrap(), mode).unwrap();
    };
    may(0o500, 0o400);
    assert!(hosts.settles(&record).await.is_err());
    // Another in that group, which the first, dead and not reaped, still keeps.
    let mut other = std::process::Command::new("sleep")
        .arg("600")
        .process_group(pid as i32)
        .spawn()
        .unwrap();
    assert!(hosts.settles(&record).await.is_err());
    may(0o700, 0o600);
    tokio::time::sleep(Duration::from_millis(50)).await;
    let spared = other.try_wait().unwrap().is_none();
    let _ = other.kill();
    other.wait().unwrap();
    assert!(!first.wait().unwrap().success());
    assert!(spared, "its group was killed again");
    assert_eq!(lock(&settled.all).len(), 1);
    // Gone once it can be, and then it is anybody's.
    assert!(hosts.settles(&record).await.unwrap());
    assert!(!record.exists());
    assert_eq!(lock(&settled.all).len(), 1);
}

/// REQ-DAEMON-026: what can never be read is not tried for ever, nor by one task for each runner
/// that died in the workspace; its record stays for a later daemon.
#[tokio::test(start_paused = true)]
async fn req_daemon_026_what_lasts_is_not_tried_for_ever() {
    const HOUR: Duration = Duration::from_secs(3600);
    let daemon = Daemon::new();
    let hosts = daemon.app.places.machine.join("hosts");
    let settled = Arc::new(Settled::default());
    daemon.hosts().settled_by(settled.clone());
    (*lock(&settled.fails), *lock(&settled.lasts)) = (usize::MAX, true);
    let dies = async || {
        let (record, _) = daemon.record("", &left("running", Value::Null));
        assert!(daemon.hosts().settles(&record).await.unwrap());
        assert!(!record.exists());
    };
    for _ in 0..3 {
        dies().await;
    }
    tokio::time::sleep(HOUR).await;
    let (often, _, most) = *lock(&settled.asked);
    assert!(often > 3 * 5, "tried {often} times");
    assert_eq!(most, 1, "tried by more than one at once");
    tokio::time::sleep(HOUR).await;
    assert_eq!(lock(&settled.asked).0, often, "it goes on for ever");
    assert_eq!(kept(&hosts).len(), 3);
}

/// REQ-DAEMON-026: a runner's record goes once its own epics are ended, though another of the
/// workspace cannot be looked at for as long as anybody tries; one of its own that cannot be
/// ended keeps it.
#[tokio::test(start_paused = true)]
async fn req_daemon_026_what_nobody_can_read_keeps_no_record() {
    const HOUR: Duration = Duration::from_secs(3600);
    let may = |at: &Path, mode| fs::set_permissions(at, fs::Permissions::from_mode(mode)).unwrap();
    let daemon = Daemon::new();
    let places = &daemon.app.places;
    let hosts = places.machine.join("hosts");
    let kept_in = crate::epic::under(&places.epics_dir(), Path::new("/work"));
    let epic = |name: &str, pid: u32| {
        let at = kept_in.join(name);
        fs::create_dir_all(&at).unwrap();
        fs::write(at.join(".held"), "").unwrap();
        let began = json!({"event": "began", "pid": pid, "workspace": "/work"});
        fs::write(at.join(crate::epic::JOURNAL), format!("{began}\n")).unwrap();
        at
    };
    let (unread, looping) = (epic("unread", 1), epic("looping", 1));
    may(&unread, 0);
    let looped = looping.join(crate::epic::JOURNAL);
    fs::remove_file(&looped).unwrap();
    std::os::unix::fs::symlink(&looped, &looped).unwrap();
    let ended = |at: &Path| fs::read_to_string(at.join("host.log")).is_ok();
    for (stuck, left_after) in [(false, 0), (true, 1)] {
        let (pid, mut started) = leaderless();
        let mut said = left("running", Value::Null);
        said["pid"] = json!(pid);
        said["started"] = json!(said["started"].as_f64().unwrap() - 5.0);
        let own = epic(if stuck { "stuck" } else { "own" }, pid);
        if stuck {
            may(&own.join(crate::epic::JOURNAL), 0o400);
        }
        let (record, _) = daemon.record("", &said);
        assert!(daemon.hosts().settles(&record).await.unwrap());
        assert_eq!(ended(&own), !stuck);
        // Whose it is cannot be told, so it is tried again at first.
        assert_eq!(kept(&hosts).len(), 1);
        tokio::time::sleep(HOUR).await;
        assert_eq!(kept(&hosts).len(), left_after, "stuck: {stuck}");
        started.wait().unwrap();
    }
    may(&unread, 0o700);
}

/// REQ-DAEMON-026: what fails for a while, as on a full disk, is tried until it is settled,
/// however long that is; each runner that died is tried again at its own times.
#[tokio::test(start_paused = true)]
async fn req_daemon_026_what_passes_is_waited_out() {
    let daemon = Daemon::new();
    let hosts = daemon.app.places.machine.join("hosts");
    let settled = Arc::new(Settled::default());
    daemon.hosts().settled_by(settled.clone());
    *lock(&settled.fails) = usize::MAX;
    let dies = async || {
        let (record, _) = daemon.record("", &left("running", Value::Null));
        assert!(daemon.hosts().settles(&record).await.unwrap());
    };
    dies().await;
    tokio::time::sleep(Duration::from_secs(24 * 3600)).await;
    assert_eq!(kept(&hosts).len(), 1);
    // Another dies there, and is not kept waiting for the turn of the first.
    dies().await;
    *lock(&settled.fails) = 0;
    tokio::time::sleep(Duration::from_secs(2)).await;
    assert!(!lock(&settled.all).is_empty());
    tokio::time::sleep(Duration::from_secs(60)).await;
    assert_eq!(lock(&settled.all).len(), 2);
    assert!(kept(&hosts).is_empty());
}

/// REQ-DAEMON-026: the next daemon settles what this one could not, whoever has the slot by then,
/// and kills nobody for it: the group was killed.
#[tokio::test]
async fn req_daemon_026_the_next_daemon_settles_and_kills_nobody() {
    let daemon = Daemon::new();
    let hosts = daemon.app.places.machine.join("hosts");
    let settled = Arc::new(Settled::default());
    daemon.hosts().settled_by(settled.clone());
    *lock(&settled.fails) = usize::MAX;
    let (pid, mut first) = leaderless();
    let mut said = left("ended", json!(3));
    said["pid"] = json!(pid);
    let (record, _) = daemon.record("", &said);
    assert!(daemon.hosts().settles(&record).await.unwrap());
    daemon.hosts().release_all();
    let (record, lock_of) = daemon.record("", &left("running", Value::Null));
    runs(&lock_of);
    // Another in that group, which the first, dead and not reaped, still keeps.
    let mut other = std::process::Command::new("sleep")
        .arg("600")
        .process_group(pid as i32)
        .spawn()
        .unwrap();

    let next = DaemonApp::new(daemon.app.places.clone());
    let took = Arc::new(Settled::default());
    next.hosts.settled_by(took.clone());
    let coming = next.clone();
    tokio::spawn(async move { coming.hosts.adopted().await });
    waits(|| !lock(&took.all).is_empty()).await;
    waits(|| kept(&hosts).len() == 1).await;
    tokio::time::sleep(Duration::from_millis(100)).await;
    let spared = other.try_wait().unwrap().is_none();
    let _ = other.kill();
    other.wait().unwrap();
    assert!(!first.wait().unwrap().success());
    assert!(spared, "its group was killed again");
    let all = std::mem::take(&mut *lock(&took.all));
    let all: Vec<_> = all.iter().map(|one| (one.pid, one.status)).collect();
    assert_eq!(all, [(Some(pid), Some(3))]);
    assert!(record.exists(), "the one that has the slot is let be");
}

/// REQ-DAEMON-025: a runner whose record is replaced while a daemon lists them is found all the
/// same, by its lock.
#[test]
fn req_daemon_025_a_record_replaced_as_it_is_listed_is_found() {
    let root = tempfile::tempdir().unwrap();
    let at = |name: &str| root.path().join(name);
    for one in [
        "a.json",
        "a.json.lock",
        "b.json",
        "gone.json.lock",
        "a.sock",
    ] {
        fs::write(at(one), "").unwrap();
    }
    let listed = ["a.json.lock", "b.json", "gone.json.lock", "a.sock"];
    let found = starting::records(listed.into_iter().map(at));
    assert_eq!(found, [at("a.json"), at("b.json")].into());
    let whole = fs::read_dir(root.path()).unwrap().flatten();
    assert_eq!(starting::records(whole.map(|one| one.path())), found);
}

/// REQ-DAEMON-049, schemas/runner-record.schema.json: the record of a dead runner says that its
/// group was killed for as long as its runs are not settled, and nothing is sent to the group of
/// one that says so, whose runs are settled all the same.
#[tokio::test]
async fn req_daemon_049_the_group_of_a_dead_runner_is_killed_once() {
    let schema = include_str!("../../../../protocol/daemon/schemas/runner-record.schema.json");
    let schema = serde_json::from_str(schema).unwrap();
    let daemon = Daemon::new();
    let settled = Arc::new(Settled::default());
    daemon.hosts().settled_by(settled.clone());
    *lock(&settled.fails) = usize::MAX;
    let (pid, mut first) = leaderless();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(pid);
    let (record, _) = daemon.record("", &said);
    daemon.hosts().settles(&record).await.unwrap();
    assert!(!first.wait().unwrap().success());
    said["group_killed"] = json!(true);
    let kept = kept(&daemon.app.places.machine.join("hosts"));
    assert_eq!(kept, [said.clone()]);
    if let Err(why) = jsonschema::draft202012::validate(&schema, &kept[0]) {
        panic!("{why}: {}", kept[0]);
    }
    daemon.hosts().release_all();

    // As it is left where that daemon ended at once: still in its slot. The group is another's.
    let (pid, mut other) = leaderless();
    said["pid"] = json!(pid);
    let (record, _) = daemon.record("", &said);
    let next = DaemonApp::new(daemon.app.places.clone());
    let took = Arc::new(Settled::default());
    next.hosts.settled_by(took.clone());
    assert!(next.hosts.settles(&record).await.unwrap());
    tokio::time::sleep(Duration::from_millis(100)).await;
    let spared = other.try_wait().unwrap().is_none();
    let _ = other.kill();
    other.wait().unwrap();
    assert!(spared, "it is killed for another");
    let took: Vec<_> = lock(&took.all).iter().map(|one| one.pid).collect();
    assert_eq!(took, [Some(pid)]);
    assert!(!record.exists());
}

/// A process group whose leader has ended, and the one program left in it.
fn leaderless() -> (u32, std::process::Child) {
    let mut leader = std::process::Command::new("true")
        .process_group(0)
        .spawn()
        .unwrap();
    let left = std::process::Command::new("sleep")
        .arg("600")
        .process_group(leader.id() as i32)
        .spawn()
        .unwrap();
    leader.wait().unwrap();
    (leader.id(), left)
}

/// REQ-DAEMON-026: what a dead runner started is killed before its runs are settled.
#[tokio::test(flavor = "multi_thread")]
async fn req_daemon_026_what_a_dead_runner_started_is_killed() {
    let daemon = Daemon::new();
    let (pid, left_behind) = leaderless();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(pid);
    let settled = Arc::new(Settled::default());
    *lock(&settled.held) = Some(left_behind);
    daemon.hosts().settled_by(settled.clone());
    let (record, _) = daemon.record("", &said);
    // Which fails where what it started goes on.
    daemon.hosts().settles(&record).await.unwrap();
    assert_eq!(lock(&settled.all).len(), 1);
}

/// REQ-DAEMON-026: nothing of what a dead runner started is left where one of it starts others as
/// they are killed, the last of which may have come as the rest was.
#[tokio::test]
async fn req_daemon_026_what_starts_others_as_it_is_killed_is_killed_whole() {
    // So many at most that a machine bears them, if nothing ever ends them.
    const BREEDS: &str = "
import os, signal, sys
os.setpgid(0, 0)
if os.fork():
    sys.stdin.read()
    os._exit(0)
print(flush=True)
for _ in range(400):
    if not os.fork():
        break
while True:
    signal.pause()
";
    for round in 0..10 {
        let mut leader = tokio::process::Command::new("python3")
            .args(["-c", BREEDS])
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped())
            .spawn()
            .unwrap();
        let pid = leader.id().unwrap() as i32;
        let mut says = BufReader::new(leader.stdout.take().unwrap());
        says.read_line(&mut String::new()).await.unwrap();
        tokio::time::sleep(Duration::from_millis(round)).await;
        drop(leader.stdin.take());
        leader.wait().await.unwrap();
        let daemon = Daemon::new();
        let mut said = left("running", Value::Null);
        said["pid"] = json!(pid);
        let (record, _) = daemon.record("", &said);
        daemon.hosts().settles(&record).await.unwrap();
        // Each of them holds this open, so that its end is that of the last. One that was told
        // nothing never ends, and a machine with much to do may take a while to end the rest.
        let mut more = Vec::new();
        let ended = says.read_to_end(&mut more);
        let ended = tokio::time::timeout(Duration::from_secs(30), ended).await;
        let left = crate::lifecycle::groups::those_left(pid);
        // SAFETY: a plain system call; the group is this test's while any of it is left.
        while ended.is_err() && unsafe { libc::killpg(pid, libc::SIGKILL) } == 0 {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        assert!(ended.is_ok(), "left in round {round}: {left:?}");
    }
}

/// REQ-DAEMON-026: only what is left of the runner's group is killed, not another program's that
/// was given its number since.
#[tokio::test]
async fn req_daemon_026_a_number_given_again_is_left_alone() {
    let daemon = Daemon::new();
    let mut other = std::process::Command::new("sh")
        .args(["-c", "sleep 600 & wait"])
        .process_group(0)
        .spawn()
        .unwrap();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(other.id());
    let (record, _) = daemon.record("", &said);
    daemon.hosts().settles(&record).await.unwrap();
    assert_eq!(other.try_wait().unwrap(), None);
    super::starting::signal(other.id() as i32, libc::SIGKILL);
    other.wait().unwrap();

    // One that ran before the machine last started left nothing, whoever leads that group.
    let (pid, mut other) = leaderless();
    for started in [json!(1.0), Value::Null] {
        said["pid"] = json!(pid);
        said["started"] = started;
        let (record, _) = daemon.record("", &said);
        daemon.hosts().settles(&record).await.unwrap();
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert_eq!(other.try_wait().unwrap(), None);
    }
    other.kill().unwrap();
    other.wait().unwrap();
}

/// REQ-DAEMON-025: a slot an earlier build's process holds is not taken over.
#[tokio::test]
async fn req_daemon_025_an_earlier_build_keeps_its_slot() {
    let daemon = Daemon::new();
    let (_, lock_of) = daemon.record("", &json!({"pid": 4242}));
    runs(&lock_of);
    let why = daemon.hosts().opened("/work", "").await.err().unwrap();
    let held = "The host (pid 4242) runs another version of hmz, which this daemon cannot reach.";
    assert_eq!(why.code, 409);
    assert!(why.message.starts_with(held), "{}", why.message);
}

/// A folderless workspace is removed with its last host, unless something of it
/// is recorded; a folder that is somebody's never is.
#[tokio::test]
async fn a_folderless_workspace_is_swept() {
    let daemon = Daemon::new();
    let places = &daemon.app.places;
    let made = |kept: Option<PathBuf>| {
        let at = places.nofolder().unwrap();
        if let Some(kept) = kept {
            let epic = crate::epic::under(&kept, Path::new(&at)).join("one");
            fs::create_dir_all(epic).unwrap();
        }
        daemon.hosts().sweeps(&at);
        Path::new(&at).exists()
    };
    assert!(!made(None));
    assert!(made(Some(places.epics_dir())));
    assert!(made(Some(places.chats_dir())));
    let theirs = daemon.root.path().join("theirs");
    fs::create_dir(&theirs).unwrap();
    daemon.hosts().sweeps(theirs.to_str().unwrap());
    assert!(theirs.exists());

    // Nor is one a host stands in, or starts in, that has recorded nothing yet.
    let at = places.nofolder().unwrap();
    let (runner, _) = daemon.serves(&at, Arc::new(Far(mpsc::unbounded_channel().0)));
    daemon.hosts().sweeps(&at);
    assert!(Path::new(&at).exists(), "a host stands in it");
    runner.close();
    waits(|| daemon.hosts().get(&at, "").is_none()).await;
    waits(|| !Path::new(&at).exists()).await;
    let at = places.nofolder().unwrap();
    let key = (at.clone(), "chat:01".to_owned());
    let (_starts, starting) = watch::channel(None);
    lock(&daemon.hosts().state)
        .starting
        .insert(key.clone(), starting);
    daemon.hosts().sweeps(&at);
    assert!(Path::new(&at).exists(), "a host starts in it");
    lock(&daemon.hosts().state).starting.remove(&key);
    daemon.hosts().sweeps(&at);
    assert!(!Path::new(&at).exists());
}

/// Conversations that say what they are told, and fail as they begin where `fails`.
struct Talks {
    said: Mutex<Vec<String>>,
    fails: bool,
}

#[async_trait]
impl Conversations for Talks {
    async fn before(&self, _: &str, slot: &str) -> Result<Vec<(String, String)>, RpcError> {
        lock(&self.said).push(format!("before {slot}"));
        assert_ne!(slot, "ai:ff", "a slot that panics");
        if slot == "ai:00" {
            return Err(RpcError::not_found("none such"));
        }
        Ok(Vec::new())
    }
    async fn after(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        lock(&self.said).push(format!("after {}", hosted.slot));
        anyhow::ensure!(!self.fails, "no agent");
        Ok(())
    }
    async fn again(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        lock(&self.said).push(format!("again {}", hosted.slot));
        Ok(())
    }
    fn went(&self, slot: &str) {
        lock(&self.said).push(format!("went {slot}"));
    }
}

impl Talks {
    fn new(fails: bool) -> Arc<Self> {
        let said = Mutex::default();
        Arc::new(Self { said, fails })
    }

    fn said(&self) -> Vec<String> {
        std::mem::take(&mut *lock(&self.said))
    }
}

impl Daemon {
    /// Opens an Ai-chan slot whose runner is on its way, and has it dial.
    async fn talks(&self, version: &str) -> (Result<Arc<Hosted>, RpcError>, Peer, Asked) {
        let (_, lock_of) = self.record("ai:0a", &left("running", Value::Null));
        runs(&lock_of);
        let hosts = self.hosts().clone();
        let opening = tokio::spawn(async move { hosts.opened("/work", "ai:0a").await });
        let record = self.app.places.host_record("/work", "ai:0a");
        while !lock(&self.hosts().state).waiting.contains_key(&record) {
            tokio::task::yield_now().await;
        }
        let (far, asked) = self.dials("ai:0a", version);
        (opening.await.unwrap(), far, asked)
    }
}

/// REQ-DAEMON-025: a runner left by the daemon before dials whenever it does, and dials once: one
/// taken on just as its host is asked for is that host, and not waited for again.
#[tokio::test]
async fn req_daemon_025_a_runner_that_dials_as_its_host_is_asked_for_is_that_host() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let talks = Talks::new(false);
    hosts.converses(talks.clone());
    for slot in ["chat:0a", "ai:0a"] {
        let (_, lock_of) = daemon.record(slot, &left("running", Value::Null));
        runs(&lock_of);
        let mut opening = std::pin::pin!(hosts.opened("/work", slot));
        // Asked for, with nothing done about it yet.
        assert!(futures_util::FutureExt::now_or_never(&mut opening).is_none());
        let (_far, _asked) = daemon.dials(slot, "9999.0");
        let opened = tokio::time::timeout(Duration::from_secs(5), opening).await;
        let hosted = opened.expect("it waits for what came already").unwrap();
        assert!(Arc::ptr_eq(&hosted, &hosts.get("/work", slot).unwrap()));
        let held = hosts.listed().into_iter();
        assert_eq!(held.filter(|one| one.slot == slot).count(), 1);
        assert!(hosts.alone().0.is_none());
    }
    // Followed as one that dialled by itself, and not begun again.
    let mut said = talks.said();
    while !said.contains(&"again ai:0a".to_owned()) {
        tokio::task::yield_now().await;
        said.extend(talks.said());
    }
    said.sort();
    assert_eq!(said, ["again ai:0a", "before ai:0a"]);
}

/// REQ-DAEMON-025: Ai-chan's hosts are started with what keeps her conversations, which follows
/// each while it is up.
#[tokio::test]
async fn req_daemon_025_hosts_of_ai_chan() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let refused = |said: Result<Arc<Hosted>, RpcError>| {
        let why = said.err().unwrap();
        (why.code, why.message)
    };
    let none = "There is no Ai-chan conversation ai:0a.".to_owned();
    assert_eq!(refused(hosts.opened("/work", "ai:0a").await), (404, none));

    let talks = Talks::new(false);
    hosts.converses(talks.clone());
    let none = (404, "none such".to_owned());
    assert_eq!(refused(hosts.opened("/work", "ai:00").await), none);
    assert_eq!(talks.said(), ["before ai:00", "went ai:00"]);

    let (hosted, far, _asked) = daemon.talks("9999.0").await;
    let hosted = hosted.unwrap();
    assert_eq!(talks.said(), ["before ai:0a", "after ai:0a"]);
    far.close();
    assert!(hosts.outwaited(&hosted).await);
    assert_eq!(talks.said(), ["went ai:0a"]);

    // It is started again once it has gone, and an older one is taken up as it is.
    let (hosted, far, _asked) = daemon.talks("0.0.0.dev1").await;
    assert!(hosted.unwrap().older);
    assert_eq!(talks.said(), ["before ai:0a", "again ai:0a"]);
    far.close();

    // One left running by an earlier daemon dials by itself.
    let (_far, _asked) = daemon.dials("ai:0b", "9999.0");
    while !talks.said().contains(&"again ai:0b".to_owned()) {
        tokio::task::yield_now().await;
    }
}

/// REQ-DAEMON-025: a start that panics holds its slot no longer than it lasts.
#[tokio::test]
async fn req_daemon_025_a_start_that_panics_lets_go_of_its_slot() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let talks = Talks::new(false);
    hosts.converses(talks.clone());
    for _ in 0..2 {
        let why = hosts.opened("/work", "ai:ff").await.err().unwrap();
        assert_eq!(why.code, RpcError::internal("").code);
        assert_eq!(talks.said(), ["before ai:ff"]);
        assert!(hosts.alone().0.is_some());
    }
}

/// REQ-DAEMON-025: a conversation that cannot begin closes the host started for it.
#[tokio::test]
async fn req_daemon_025_a_conversation_that_cannot_begin() {
    let daemon = Daemon::new();
    daemon.hosts().converses(Talks::new(true));
    let (hosted, _far, mut asked) = daemon.talks("9999.0").await;
    let why = hosted.err().unwrap();
    let said = "Ai-chan could not start: no agent";
    assert_eq!((why.code, why.message.as_str()), (409, said));
    assert_eq!(asked.recv().await.unwrap().0, "close");
}

/// REQ-DAEMON-019: what an epic-scoped Ai-chan follows ends once another epic than hers starts.
#[tokio::test]
async fn req_daemon_019_another_epic_ends_a_scoped_subscription() {
    let daemon = Daemon::new();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    let hosted = daemon.hosts().get("/work", "").unwrap();
    let reach = Reach {
        id: 1,
        scope: "epic".to_owned(),
        workspace: "/work".to_owned(),
        epic: "hers".to_owned(),
        ..Reach::default()
    };
    let (session, _far, mut told) = daemon.session(Some(reach));
    let sub = Subscription::new(session, hosted, None);
    let run = |epic: &str| json!({"type": "run", "state": "running", "run": 1, "epic": epic});
    // Replayed to her as she attaches: it started before, and ends nothing.
    sub.told(run("before"));
    sub.opened();
    assert_eq!(told.recv().await.unwrap().1["message"], run("before"));
    assert!(!sub.is_gone());
    for epic in ["hers", "", "another", "hers"] {
        sub.told(run(epic));
    }
    for said in [
        run("hers"),
        run(""),
        json!({"type": "gone", "why": "out of Ai-chan's scope"}),
    ] {
        let (method, params) = told.recv().await.unwrap();
        assert_eq!(method, "epic.event");
        assert_eq!(params["message"], said);
    }
    assert!(sub.is_gone());
    assert!(told.try_recv().is_err());
}

/// REQ-DAEMON-019: a start is let go of with the subscription that reserved it, but not while it
/// is handed to its host.
#[tokio::test]
async fn req_daemon_019_a_reservation_goes_with_its_subscription() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    let (record, _) = daemon.record("", &json!({"data": daemon.app.places.data}));
    let hosted = hosts.get("/work", "").unwrap();
    assert_eq!(hosted.record, record);
    let (session, _far, _told) = daemon.session(None);
    let subscribes = || Subscription::new(session.clone(), hosted.clone(), None);

    let (one, two) = (subscribes(), subscribes());
    hosts.reserves("attempt-1", &one).await.unwrap();
    assert!(hosts.attempted("/work", "attempt-1"));
    let why = hosts.handing("/work", "attempt-1", &two).err().unwrap();
    assert_eq!(why.message, "attempt-1 is no start this frontend reserved.");
    let handing = hosts.handing("/work", "attempt-1", &one).unwrap();
    one.end("let go");
    assert!(hosts.attempted("/work", "attempt-1"));
    drop(handing);
    assert!(!hosts.attempted("/work", "attempt-1"));

    hosts.reserves("attempt-2", &two).await.unwrap();
    two.dropped();
    assert!(!hosts.attempted("/work", "attempt-2"));
    let why = hosts.reserves("attempt-2", &two).await.err().unwrap();
    assert_eq!(why.message, "This frontend has gone.");
}

/// REQ-DAEMON-019: a name reserved again, once a start of it was refused, is not let go of with
/// whoever reserved it first.
#[tokio::test]
async fn req_daemon_019_a_reservation_is_its_own_subscriptions() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    daemon.record("", &json!({"data": daemon.app.places.data}));
    let hosted = hosts.get("/work", "").unwrap();
    let (session, _far, _told) = daemon.session(None);
    let subscribes = || Subscription::new(session.clone(), hosted.clone(), None);
    let (one, two) = (subscribes(), subscribes());
    hosts.reserves("attempt-1", &one).await.unwrap();
    drop(hosts.handing("/work", "attempt-1", &one).unwrap());
    hosts.reserves("attempt-1", &two).await.unwrap();
    one.end("let go");
    assert!(hosts.attempted("/work", "attempt-1"));
    assert!(hosts.handing("/work", "attempt-1", &two).is_ok());
}

/// The far end of a link that answers nothing, and keeps every call open.
struct Mute(Mutex<Vec<Call>>);

impl Serve for Mute {
    fn serve(&self, call: Call) {
        lock(&self.0).push(call);
    }
}

async fn waits(mut until: impl FnMut() -> bool) {
    let waited = async {
        while !until() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let within = tokio::time::timeout(Duration::from_secs(10), waited);
    within.await.expect("it never came to be");
}

/// REQ-DAEMON-019: one whose host goes, or lets it go, while its start is still being reserved is
/// refused, and never hears of a subscription it was not answered with.
#[tokio::test]
async fn req_daemon_019_one_that_ends_as_it_attaches_is_refused() {
    ends_as_it_attaches(false).await;
    ends_as_it_attaches(true).await;
}

async fn ends_as_it_attaches(let_go: bool) {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (runner, mut asked) = daemon.dials("", "9999.0");
    daemon.record("", &json!({"data": daemon.app.places.data}));
    // Another host of the workspace, whose standing is waited for.
    let (near, far) = tokio::io::duplex(1 << 20);
    let admitted = Sessions::admit(
        &daemon.app,
        tokio::io::split(near),
        Carried::local(),
        || true,
    );
    let (from, to) = tokio::io::split(far);
    let mute = Arc::new(Mute(Mutex::default()));
    let stuck = Peer::new(from, to, PeerConfig::SESSION, mute.clone());
    let said = json!({
        "workspace": "/work", "slot": "exec:0a", "pid": 1, "started": "", "protocol": "5.0.0",
        "version": "9999.0",
    });
    hosts.hello(&admitted.unwrap(), &said).unwrap();

    let (session, client, mut told) = daemon.session(None);
    let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
    client.call("session.hello", hello).await.unwrap();
    let at = json!({"workspace": "/work", "slot": "", "attempt": "attempt-1"});
    let asking = client.clone();
    let attaching = tokio::spawn(async move { asking.call("epic.attach", at).await });
    waits(|| !lock(&mute.0).is_empty()).await;
    if let_go {
        let (_, attach) = asked.recv().await.unwrap();
        let gone = json!({"type": "gone", "why": "let go"});
        let said = json!({"tag": attach["tag"], "message": gone});
        runner.notify("told", said).unwrap();
        // Heard by the time a call sent after it is answered.
        let _ = runner.call("nothing", json!({})).await;
    } else {
        runner.close();
        waits(|| hosts.get("/work", "").is_none()).await;
    }
    stuck.close();
    match attaching.await.unwrap() {
        Err(crate::wire::peer::CallError::Refused(why)) => {
            assert_eq!((why.code, &*why.message), (409, "This frontend has gone."));
        }
        said => panic!("it is refused, not {said:?}"),
    }
    client.call("session.info", json!({})).await.ok();
    assert!(told.try_recv().is_err(), "nothing is told of it");
    assert!(lock(&session.subs).is_empty());
    assert!(!hosts.attempted("/work", "attempt-1"));
}

/// REQ-DAEMON-019: what ends a subscription before its `sub` is answered is told after it, last.
#[tokio::test]
async fn req_daemon_019_an_end_waits_for_the_answer() {
    let daemon = Daemon::new();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    let hosted = daemon.hosts().get("/work", "").unwrap();
    let (session, _far, mut told) = daemon.session(None);
    let sub = Subscription::new(session.clone(), hosted, None);
    sub.told(json!({"type": "welcome"}));
    sub.end("the host went away");
    sub.told(json!({"type": "live"}));
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert!(
        told.try_recv().is_err(),
        "nothing is told before the answer"
    );
    sub.opened();
    for said in [
        json!({"type": "welcome"}),
        json!({"type": "gone", "why": "the host went away"}),
    ] {
        assert_eq!(told.recv().await.unwrap().1["message"], said);
    }
    assert!(lock(&session.subs).is_empty());
    assert!(told.try_recv().is_err());
}

/// REQ-DAEMON-019: a host that lets a frontend go before its `sub` is answered has ended it, and
/// its link closing after ends it no second time.
#[tokio::test]
async fn req_daemon_019_a_host_ends_one_not_answered_yet_once() {
    let gone = |why: &str| json!({"type": "gone", "why": why});
    for host_first in [true, false] {
        let daemon = Daemon::new();
        let (_runner, _asked) = daemon.dials("", "9999.0");
        let hosted = daemon.hosts().get("/work", "").unwrap();
        let (session, _far, mut told) = daemon.session(None);
        let sub = Subscription::new(session.clone(), hosted, None);
        sub.told(json!({"type": "welcome"}));
        if host_first {
            sub.told(gone("let go"));
            assert!(sub.is_gone());
            sub.ends(WENT_AWAY, false);
        } else {
            sub.ends(WENT_AWAY, false);
            sub.told(gone("let go"));
        }
        sub.opened();
        let last = gone(if host_first { "let go" } else { WENT_AWAY });
        for said in [json!({"type": "welcome"}), last] {
            assert_eq!(told.recv().await.unwrap().1["message"], said);
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert!(told.try_recv().is_err(), "it ends once");
        assert!(lock(&session.subs).is_empty());
    }
}

/// REQ-DAEMON-026: a dead runner nobody has reaped is no other program: what it started is
/// killed.
#[tokio::test]
async fn req_daemon_026_an_unreaped_runner_is_dead() {
    // Reaps the leader of a group never, and the other program of it once it ends.
    const HOLDS: &str = "
import os
leader = os.fork()
if not leader:
    os.setpgid(0, 0)
    os._exit(0)
os.waitid(os.P_PID, leader, os.WEXITED | os.WNOWAIT)
left = os.fork()
if not left:
    os.setpgid(0, leader)
    os.execvp('sleep', ['sleep', '600'])
while os.getpgid(left) != leader:
    pass
print(leader, flush=True)
os.waitpid(left, 0)
print('killed', flush=True)
";
    use tokio::io::AsyncBufReadExt;
    let mut holder = tokio::process::Command::new("python3")
        .args(["-c", HOLDS])
        .stdout(std::process::Stdio::piped())
        .kill_on_drop(true)
        .spawn()
        .unwrap();
    let mut lines = tokio::io::BufReader::new(holder.stdout.take().unwrap()).lines();
    let pid: i32 = lines.next_line().await.unwrap().unwrap().parse().unwrap();
    let daemon = Daemon::new();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(pid);
    let (record, _) = daemon.record("", &said);
    daemon.hosts().settles(&record).await.unwrap();
    let killed = tokio::time::timeout(Duration::from_secs(5), lines.next_line()).await;
    // SAFETY: a plain system call; the group is this test's own while its leader is unreaped.
    unsafe { libc::killpg(pid, libc::SIGKILL) };
    assert_eq!(killed.unwrap().unwrap().unwrap(), "killed");
}

/// A runner that keeps how much its client had been sent as it was told to close.
struct Closing {
    client: OnceLock<Arc<Session>>,
    sent: mpsc::UnboundedSender<u64>,
}

impl Serve for Closing {
    fn serve(&self, call: Call) {
        if call.method == "close" {
            let client = self.client.get().unwrap().peer().unwrap();
            let _ = self.sent.send(client.traffic().0);
        } else {
            call.answer(json!({}));
        }
    }
}

/// REQ-DAEMON-026: once a stop of a host is answered, nobody attaches to it any more, though it
/// has yet to hear of it.
#[tokio::test]
async fn req_daemon_026_nobody_attaches_to_a_host_told_to_stop() {
    let daemon = Daemon::new();
    let (_runner, mut asked) = daemon.dials("", "9999.0");
    let (_session, client, _told) = daemon.session(None);
    let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
    client.call("session.hello", hello).await.unwrap();
    let at = json!({"workspace": "/work", "slot": ""});
    client.call("hosts.stop", at.clone()).await.unwrap();
    match client.call("epic.attach", at).await {
        Err(crate::wire::peer::CallError::Refused(why)) => {
            assert_eq!((why.code, &*why.message), (409, "this host has closed"));
        }
        said => panic!("it is refused, not {said:?}"),
    }
    while let Ok((method, _)) = asked.try_recv() {
        assert_ne!(method, "attach");
    }
}

/// A daemon that goes right after `ends` one host of two leaves the other running, and keeps the
/// link of that one until it has heard: it takes in nothing more once it cannot write.
async fn goes_after(ends: impl FnOnce(&Arc<Hosted>)) {
    let daemon = Daemon::new();
    let (kept, mut others) = daemon.dials("", "9999.0");
    let (near, far) = tokio::io::duplex(1 << 20);
    let near = tokio::io::split(near);
    let session = Sessions::admit(&daemon.app, near, Carried::local(), || true).unwrap();
    let said = json!({
        "workspace": "/work", "slot": "exec:01", "pid": 1, "started": "", "protocol": "5.0.0",
        "version": "9999.0",
    });
    daemon.hosts().hello(&session, &said).unwrap();
    ends(&daemon.hosts().get("/work", "exec:01").unwrap());

    let closing = daemon.hosts().release_all();
    kept.closed().await;
    assert!(others.try_recv().is_err());
    assert_eq!(closing.len(), 1);
    let told = tokio::spawn(async move { closing[0].hears_to_close().await });
    let (from, mut to) = tokio::io::split(far);
    let mut lines = BufReader::new(from).lines();
    let mut said = Vec::new();
    for _ in 0..2 {
        let line = lines.next_line().await.unwrap().unwrap();
        said.push(serde_json::from_str::<Value>(&line).unwrap());
    }
    assert_eq!(
        (&said[0]["method"], &said[1]["method"]),
        (&json!("close"), &json!("status"))
    );
    let more = tokio::time::timeout(Duration::from_millis(50), lines.next_line()).await;
    assert!(more.is_err() && !told.is_finished(), "{more:?}");
    let answer = json!({"jsonrpc": "2.0", "id": said[1]["id"], "result": {}});
    to.write_all(format!("{answer}\n").as_bytes())
        .await
        .unwrap();
    assert_eq!(lines.next_line().await.unwrap(), None);
    told.await.unwrap();
}

/// REQ-DAEMON-026: a host whose stop was answered closes though the daemon goes before it has told
/// it so, and only that one.
#[tokio::test]
async fn req_daemon_026_a_daemon_that_goes_leaves_no_host_it_was_to_stop() {
    goes_after(|host| host.closes()).await;
}

/// REQ-DAEMON-026: so does one stopped without that, as Ai-chan's is that is forgotten, or did
/// not start.
#[tokio::test]
async fn req_daemon_026_a_daemon_that_goes_leaves_no_host_it_stopped() {
    goes_after(Hosted::stop).await;
}

/// A conversation of Ai-chan's kept as `ai:0a`, its host, whose end of the link the test serves,
/// and a client that has it forgotten.
struct Forgetting {
    daemon: Daemon,
    runner: Peer,
    asked: mpsc::UnboundedReceiver<Call>,
    said: tokio::task::JoinHandle<Result<Value, crate::wire::peer::CallError>>,
}

impl Forgetting {
    async fn begins() -> Self {
        let daemon = Daemon::new();
        let said = json!({"slot": "ai:0a", "workspace": "/work"});
        let store = crate::aichan::kept(&daemon.app);
        store.made(said.as_object().unwrap().clone()).unwrap();
        let (near, far) = tokio::io::duplex(1 << 20);
        let near = tokio::io::split(near);
        let session = Sessions::admit(&daemon.app, near, Carried::local(), || true).unwrap();
        let (asks, asked) = mpsc::unbounded_channel();
        let (from, to) = tokio::io::split(far);
        let runner = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Asks(asks)));
        let said = json!({
            "workspace": "/work", "slot": "ai:0a", "pid": 1, "started": "", "protocol": "5.0.0",
            "version": "9999.0",
        });
        daemon.hosts().hello(&session, &said).unwrap();
        let (_session, client, _told) = daemon.session(None);
        let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
        client.call("session.hello", hello).await.unwrap();
        let said = tokio::spawn(async move {
            let _open = (_session, _told);
            client.call("aichan.forget", json!({"id": 1})).await
        });
        Self {
            daemon,
            runner,
            asked,
            said,
        }
    }

    /// The host is asked how it stands, which is not answered yet.
    async fn is_asked(&mut self) -> Call {
        let call = self.asked.recv().await.unwrap();
        assert_eq!(call.method, "status");
        call
    }

    fn is_kept(&self) -> bool {
        crate::aichan::kept(&self.daemon.app).of("ai:0a").is_some()
    }
}

/// openrpc.json `aichan.forget`: a conversation whose host this daemon let go of, as it went, is
/// not forgotten: nobody would close that host any more.
#[tokio::test]
async fn a_conversation_is_not_forgotten_whose_host_is_left_to_the_next_daemon() {
    let mut forgetting = Forgetting::begins().await;
    let call = forgetting.is_asked().await;
    assert!(forgetting.daemon.hosts().release_all().is_empty());
    forgetting.runner.closed().await;
    drop(call);
    assert!((&mut forgetting.said).await.unwrap().is_err());
    assert!(forgetting.is_kept());
}

/// openrpc.json `aichan.forget`: one that cannot be forgotten keeps its host, which is attached to
/// as before and left to the next daemon.
#[tokio::test]
async fn a_conversation_that_cannot_be_forgotten_keeps_its_host() {
    let mut forgetting = Forgetting::begins().await;
    let call = forgetting.is_asked().await;
    let store = crate::aichan::kept(&forgetting.daemon.app);
    fs::create_dir(store.at.join("forgotten.yaml")).unwrap();
    call.answer(json!({"chat": "hers"}));
    assert!((&mut forgetting.said).await.unwrap().is_err());
    assert!(forgetting.is_kept());
    let hosted = forgetting.daemon.hosts().get("/work", "ai:0a").unwrap();
    assert!(!hosted.is_closing());
    assert!(forgetting.daemon.hosts().release_all().is_empty());
    forgetting.runner.closed().await;
    assert!(forgetting.asked.try_recv().is_err(), "it is told nothing");
}

/// Ai-chan's conversations as a daemon keeps them, each of whose runners is on its way as it is
/// started, with the lock that says so.
struct Coming(Arc<crate::aichan::Links>, Places, Mutex<Vec<File>>);

#[async_trait]
impl Conversations for Coming {
    async fn before(&self, workspace: &str, slot: &str) -> Result<Vec<(String, String)>, RpcError> {
        let record = self.1.host_record(workspace, slot);
        fs::write(&record, left("running", Value::Null).to_string()).unwrap();
        let held = File::create(format!("{}.lock", record.display())).unwrap();
        runs(&held);
        lock(&self.2).push(held);
        self.0.before(workspace, slot).await
    }
    async fn after(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        self.0.after(hosted).await
    }
    async fn again(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        self.0.again(hosted).await
    }
    fn went(&self, slot: &str) {
        self.0.went(slot);
    }
}

impl Daemon {
    /// Follows conversations as a daemon does.
    fn converses(&self) -> Arc<crate::aichan::Conversations> {
        let links = self.app.part::<crate::aichan::Links>();
        links.serves(&self.app);
        let coming = Coming(links, self.app.places.clone(), Mutex::default());
        self.hosts().converses(Arc::new(coming));
        crate::aichan::kept(&self.app)
    }

    /// Dials as the runner of a slot, whose calls the test answers.
    fn dialled(&self, workspace: &str, slot: &str) -> (Peer, mpsc::UnboundedReceiver<Call>) {
        let (near, far) = tokio::io::duplex(1 << 20);
        let near = tokio::io::split(near);
        let session = Sessions::admit(&self.app, near, Carried::local(), || true).unwrap();
        let (asks, asked) = mpsc::unbounded_channel();
        let (from, to) = tokio::io::split(far);
        let runner = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Asks(asks)));
        let said = json!({
            "workspace": workspace, "slot": slot, "pid": 1, "started": "", "protocol": "5.0.0",
            "version": "9999.0",
        });
        self.hosts().hello(&session, &said).unwrap();
        (runner, asked)
    }

    /// Calls a method as a client, on a task of its own.
    async fn calls(
        &self,
        method: &'static str,
        params: Value,
    ) -> tokio::task::JoinHandle<Result<Value, crate::wire::peer::CallError>> {
        let (session, client, told) = self.session(None);
        let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
        client.call("session.hello", hello).await.unwrap();
        tokio::spawn(async move {
            let _open = (session, told);
            client.call(method, params).await
        })
    }
}

/// The next call of a runner, which is of this method.
async fn next(asked: &mut mpsc::UnboundedReceiver<Call>, method: &str) -> Call {
    let next = tokio::time::timeout(Duration::from_secs(10), asked.recv()).await;
    let call = next.expect("it is asked").expect("its link is open");
    assert_eq!(call.method, method);
    call
}

/// The runner is told to close, however it is asked before how it stands: its chat is `hers`.
async fn is_closed(asked: &mut mpsc::UnboundedReceiver<Call>) {
    let told = async {
        while let Some(call) = asked.recv().await {
            match call.method.as_str() {
                "close" => return true,
                _ => call.answer(json!({"chat": "hers"})),
            }
        }
        false
    };
    let told = tokio::time::timeout(Duration::from_secs(10), told).await;
    assert_eq!(told, Ok(true), "nobody closes it");
}

fn entry(slot: &str) -> crate::aichan::Entry {
    let said = json!({"slot": slot, "workspace": "/work"});
    said.as_object().unwrap().clone()
}

/// openrpc.json `aichan.forget`: the host of a conversation forgotten before its runner dialled
/// the next daemon is closed as it does, and its chat stays off every list of chats, though it is
/// named only then. One still kept is followed.
#[tokio::test]
async fn the_runner_of_a_forgotten_conversation_is_closed_as_it_dials() {
    let daemon = Daemon::new();
    let kept = daemon.converses();
    kept.made(entry("ai:0a")).unwrap();
    kept.made(entry("ai:0b")).unwrap();
    let said = daemon.calls("aichan.forget", json!({"id": 1})).await;
    assert_eq!(said.await.unwrap().unwrap(), json!({}));

    let (_far, mut asked) = daemon.dialled("/work", "ai:0a");
    next(&mut asked, "status").await.answer(json!({}));
    next(&mut asked, "close").await;
    let named = json!({"chat": "hers"});
    next(&mut asked, "status").await.answer(named);
    waits(|| kept.holds("hers")).await;

    let (_far, mut asked) = daemon.dialled("/work", "ai:0b");
    for _ in 0..3 {
        next(&mut asked, "status").await.answer(json!({}));
    }
}

/// openrpc.json `aichan.forget`: so is one whose runner dials just as its conversation is
/// forgotten, and was taken up for that.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn a_runner_that_dials_as_its_conversation_is_forgotten_is_closed() {
    let daemon = Daemon::new();
    let kept = daemon.converses();
    kept.made(entry("ai:0a")).unwrap();
    let (stalled, is_stalled) = std::sync::mpsc::channel();
    let (goes_on, going) = std::sync::mpsc::channel::<()>();
    let stalling = kept.clone();
    let stalls = std::thread::spawn(move || {
        let _held = stalling.stalls();
        stalled.send(()).unwrap();
        let _ = going.recv();
    });
    is_stalled.recv().unwrap();
    let said = daemon.calls("aichan.forget", json!({"id": 1})).await;
    // By when it has looked for a host, found none, and waits to write. Had it not, it would find
    // the host there is by then, and close it all the same.
    tokio::time::sleep(Duration::from_millis(300)).await;
    let (_far, mut asked) = daemon.dialled("/work", "ai:0a");
    next(&mut asked, "status").await.answer(json!({}));
    goes_on.send(()).unwrap();
    stalls.join().unwrap();
    is_closed(&mut asked).await;
    assert_eq!(said.await.unwrap().unwrap(), json!({}));
    assert!(kept.of("ai:0a").is_none());
}

/// A runner is left alone where nothing says that its conversation was forgotten: what keeps them
/// cannot be read, or is gone.
#[tokio::test]
async fn a_runner_whose_conversation_nobody_knows_of_goes_on() {
    let daemon = Daemon::new();
    let kept = crate::aichan::kept(&daemon.app);
    let links = daemon.app.part::<crate::aichan::Links>();
    // Taken on with nobody to follow it, so that it is what is done here alone that it hears.
    let (_far, mut asked) = daemon.dialled("/work", "ai:0a");
    let hosted = daemon.hosts().get("/work", "ai:0a").unwrap();
    assert!(links.again(&hosted).await.is_err());
    kept.made(entry("ai:0b")).unwrap();
    fs::write(kept.at.join("conversations.yaml"), "- {").unwrap();
    assert!(links.again(&hosted).await.is_err());
    assert!(!hosted.is_closing());
    assert!(asked.try_recv().is_err(), "it is told nothing");
}

/// openrpc.json `aichan.create`: one that fails as the daemon goes makes no conversation, and its
/// runner, which that daemon has let go of, is closed by the next.
#[tokio::test]
async fn a_conversation_not_made_as_the_daemon_goes_leaves_no_runner() {
    let daemon = Daemon::new();
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/talker/hmz.toml");
    let at = daemon.app.places.harnessdrivers_dir().join("talker");
    fs::create_dir_all(&at).unwrap();
    fs::copy(double, at.join("hmz.toml")).unwrap();
    let kept = daemon.converses();
    let given = json!({"scope": "daemon", "nous": "talker/m:high", "task": "hello"});
    let said = daemon.calls("aichan.create", given).await;
    let hosts = daemon.hosts();
    waits(|| {
        assert!(
            !said.is_finished(),
            "it is refused before its host is started"
        );
        !lock(&hosts.state).waiting.is_empty()
    })
    .await;
    let made = kept.all().unwrap().remove(0);
    let text = |name: &str| made[name].as_str().unwrap().to_owned();
    let (workspace, slot) = (text("workspace"), text("slot"));
    let (far, mut asked) = daemon.dialled(&workspace, &slot);
    next(&mut asked, "status").await.answer(json!({}));
    let start = next(&mut asked, "chat").await;
    assert_eq!(start.params["said"]["do"], "start");
    assert!(hosts.release_all().is_empty());
    far.closed().await;
    drop(start);
    assert!(said.await.unwrap().is_err());
    assert!(kept.all().unwrap().is_empty());

    let app = DaemonApp::new(Places::under(daemon.root.path()));
    let next = Daemon { app, ..daemon };
    let kept = next.converses();
    let (_far, mut asked) = next.dialled(&workspace, &slot);
    is_closed(&mut asked).await;
    waits(|| kept.holds("hers")).await;
}

/// Whether a child has ended, having had the time to.
fn ended(one: &mut std::process::Child) -> bool {
    for _ in 0..50 {
        if one.try_wait().unwrap().is_some() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    false
}

/// REQ-DAEMON-026: a runner that hears no `close` is ended with all it started, its group sent
/// SIGTERM after twenty seconds, and SIGKILL after twenty more.
#[tokio::test(start_paused = true)]
async fn req_daemon_026_a_runner_that_goes_on_is_ended_with_its_group() {
    let daemon = Daemon::new();
    let mut runner = std::process::Command::new("sh")
        .args(["-c", "trap '' TERM; echo; while :; do sleep 0.05; done"])
        .stdout(std::process::Stdio::piped())
        .process_group(0)
        .spawn()
        .unwrap();
    let mut heeds = std::process::Command::new("sleep")
        .arg("600")
        .process_group(runner.id() as i32)
        .spawn()
        .unwrap();
    // It heeds no SIGTERM by now.
    std::io::Read::read_exact(runner.stdout.as_mut().unwrap(), &mut [0]).unwrap();
    let (session, _far, _asked) = daemon.session(None);
    let mut said = left("running", Value::Null);
    said["pid"] = json!(runner.id());
    said["protocol"] = json!("5.0.0");
    said["version"] = json!("9999.0");
    let (_record, lock) = daemon.record("", &said);
    runs(&lock);
    daemon.hosts().hello(&session, &said).unwrap();
    let (_caller, client, _told) = daemon.session(None);
    let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
    client.call("session.hello", hello).await.unwrap();
    let at = json!({"workspace": "/work", "slot": ""});
    client.call("hosts.stop", at).await.unwrap();

    tokio::time::sleep(Duration::from_secs(19)).await;
    assert!(!ended(&mut heeds) && !ended(&mut runner));
    tokio::time::sleep(Duration::from_secs(2)).await;
    assert!(ended(&mut heeds) && !ended(&mut runner));
    tokio::time::sleep(Duration::from_secs(20)).await;
    assert!(ended(&mut runner));
}

/// REQ-DAEMON-026: `hosts.stop` answers first, and then the host closes: once for one `idem`.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_daemon_026_a_stop_is_answered_before_the_host_closes() {
    let daemon = Daemon::new();
    let (session, client, _told) = daemon.session(None);
    let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
    client.call("session.hello", hello).await.unwrap();
    for round in 0..100 {
        let slot = format!("exec:{round:02x}");
        let (near, far) = tokio::io::duplex(1 << 20);
        let near = tokio::io::split(near);
        let admitted = Sessions::admit(&daemon.app, near, Carried::local(), || true).unwrap();
        let (sent, mut closing) = mpsc::unbounded_channel();
        let runner = Closing {
            client: OnceLock::from(session.clone()),
            sent,
        };
        let (from, to) = tokio::io::split(far);
        let link = Peer::new(from, to, PeerConfig::SESSION, Arc::new(runner));
        let said = json!({
            "workspace": "/work", "slot": slot, "pid": 1, "started": "", "protocol": "5.0.0",
            "version": "9999.0",
        });
        daemon.hosts().hello(&admitted, &said).unwrap();
        let before = session.peer().unwrap().traffic().0;
        let at = json!({"workspace": "/work", "slot": slot, "idem": format!("stop-{round}")});
        let first = client.call("hosts.stop", at.clone()).await;
        assert_eq!(first.unwrap(), json!({}));
        let as_it_closed = closing.recv().await.unwrap();
        assert!(as_it_closed > before, "round {round}");
        assert_eq!(client.call("hosts.stop", at).await.unwrap(), json!({}));
        tokio::task::yield_now().await;
        assert!(closing.try_recv().is_err(), "it is closed once");
        link.close();
    }
}

/// A host's end of its link: what it was asked, for the test to answer when it will.
struct Asks(mpsc::UnboundedSender<Call>);

impl Serve for Asks {
    fn serve(&self, call: Call) {
        let _ = self.0.send(call);
    }
}

/// openrpc.json, error 409: what a host refuses is refused with its words; what its link closed
/// on may have been carried out, which `lost` says, and what never went was not.
#[tokio::test]
async fn req_daemon_025_a_host_that_refuses_and_one_whose_link_closed() {
    let daemon = Daemon::new();
    let (asks, mut asked) = mpsc::unbounded_channel();
    let (runner, hosted) = daemon.serves("/work", Arc::new(Asks(asks)));
    let (session, _far, _told) = daemon.session(None);
    let attaches = async || {
        let sub = Subscription::new(session.clone(), hosted.clone(), None);
        hosted.attach(&sub, false, None, "me").await.unwrap_err()
    };
    let refuses = async |asked: &mut mpsc::UnboundedReceiver<Call>| {
        let said = "Something went wrong here: no room";
        let call = asked.recv().await.unwrap();
        assert_eq!(call.method, "attach");
        call.fail(crate::wire::Fault::new(-32603, said));
    };
    let (why, ()) = tokio::join!(attaches(), refuses(&mut asked));
    assert_eq!(why, RpcError::conflict("no room"));

    let closes = async {
        let held = asked.recv().await.unwrap();
        runner.close();
        held
    };
    let (why, _held) = tokio::join!(attaches(), closes);
    let lost = json!({"lost": true});
    assert_eq!(why, RpcError::with_data(409, CLOSED, lost));
    assert!(hosted.peer.is_closed());
    assert_eq!(attaches().await, RpcError::conflict(CLOSED));
    assert!(lock(&hosted.subs).is_empty());
}

/// REQ-DAEMON-019: the frontend a host holds for a subscription is let go of once that ends, its
/// session closes, or it had ended by the time the host held one.
#[tokio::test]
async fn req_daemon_019_a_frontend_is_let_go_with_its_subscription() {
    let daemon = Daemon::new();
    let (asks, mut asked) = mpsc::unbounded_channel();
    let (_runner, hosted) = daemon.serves("/work", Arc::new(Asks(asks)));
    for (nth, ends) in ["ends", "closes", "meanwhile"].into_iter().enumerate() {
        let client = format!("c{nth}");
        let (session, _far, _told) = daemon.session(None);
        let sub = Subscription::new(session.clone(), hosted.clone(), None);
        let holds = async {
            let call = asked.recv().await.unwrap();
            assert_eq!(call.method, "attach");
            if ends == "meanwhile" {
                sub.end("let go");
            }
            call.answer(json!({ "client": client }));
        };
        let (attached, ()) = tokio::join!(hosted.attach(&sub, false, None, "me"), holds);
        attached.unwrap();
        match ends {
            "ends" => sub.end("let go"),
            "closes" => session.close(),
            _ => {}
        }
        let call = tokio::time::timeout(Duration::from_secs(5), asked.recv()).await;
        let call = call.unwrap_or_else(|_| panic!("{ends}: it is still held"));
        let call = call.unwrap();
        assert_eq!(
            (&*call.method, json!(call.params)),
            ("detach", json!({"client": client}))
        );
        call.answer(json!({}));
        assert!(lock(&hosted.subs).is_empty(), "{ends}");
    }
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert!(asked.try_recv().is_err(), "each is let go of once");
}

/// REQ-DAEMON-025: a lock somebody only looks at is had in a moment, another runner's is not, and
/// one that cannot be made is an error and nobody's.
#[test]
fn req_daemon_025_a_look_at_a_lock_is_waited_out() {
    let root = tempfile::tempdir().unwrap();
    let record = root.path().join("host.json");
    let looking = File::create(root.path().join("host.json.lock")).unwrap();
    // SAFETY: the descriptor is this file's, open for as long as the call.
    assert_eq!(
        unsafe { libc::flock(looking.as_raw_fd(), libc::LOCK_SH) },
        0
    );
    let looks = std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(50));
        drop(looking);
    });
    let held = starting::holding(&record).unwrap();
    looks.join().unwrap();
    assert!(held.is_some() && starting::running(&record));
    assert!(starting::holding(&record).unwrap().is_none());
    drop(held);
    // A program that another test is starting has a copy of the descriptor until it is that program.
    let until = Instant::now() + Duration::from_secs(10);
    while starting::running(&record) {
        assert!(Instant::now() < until, "a lock let go of is held on to");
        std::thread::sleep(Duration::from_millis(5));
    }
    let why = starting::holding(&root.path().join("none/host.json")).unwrap_err();
    assert_eq!(why.kind(), std::io::ErrorKind::NotFound);
}

/// REQ-DAEMON-025: whoever asks for a host that cannot be started is told what was wrong, down to
/// what the system said.
#[tokio::test]
async fn req_daemon_025_why_a_host_does_not_start_is_said_whole() {
    let daemon = Daemon::new();
    let why = std::io::Error::from_raw_os_error(libc::ENOENT);
    let why = anyhow::Error::from(why).context("hmz-daemon runner");
    let key = ("/work".to_owned(), String::new());
    let said = daemon.hosts().started(&key, Err(why)).err().unwrap();
    assert_eq!(said.code, 503);
    assert!(
        said.message.contains("hmz-daemon runner: No such file"),
        "{}",
        said.message
    );
}

/// What a link is told next of rewinds: the method, and what names the rewind.
async fn holds(asked: &mut Asked) -> (String, Value) {
    loop {
        let (method, said) = asked.recv().await.expect("the link is open");
        if method.ends_with("hold") {
            return (method, said["hold"].clone());
        }
    }
}

/// REQ-DAEMON-034: a host that dials while files are put back is told of it before anything else
/// is asked of it, and let go on as the others are.
#[tokio::test]
async fn req_daemon_034_a_host_that_dials_during_a_rewind_waits_for_it() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (_own, _) = daemon.dials("", "9999.0.0");
    let (_other, mut others) = daemon.dials("exec:01", "9999.0.0");
    let by = hosts.get("/work", "").unwrap();
    let rewinding = hosts.rewinds(&by, "1:local").await.unwrap();
    assert_eq!(
        rewinding.working,
        json!([{"of": "e1", "role": "one", "workdir": "/work"}])
    );
    let (method, hold) = holds(&mut others).await;
    assert_eq!(method, "hold");
    let (_late, mut lates) = daemon.dials("exec:02", "9999.0.0");
    assert_eq!(holds(&mut lates).await, ("hold".to_owned(), hold.clone()));
    drop(rewinding);
    for asked in [&mut others, &mut lates] {
        assert_eq!(holds(asked).await, ("unhold".to_owned(), hold.clone()));
    }
    let (_after, mut after) = daemon.dials("exec:03", "9999.0.0");
    after.close();
    assert_eq!(after.recv().await, None, "it is told of no rewind");
}

/// The turns of every other host wait for the rewind a flow of a runner asks for, for
/// as long as it goes on, and until it is over or the link of its runner closes.
#[tokio::test(start_paused = true)]
async fn the_others_wait_for_as_long_as_a_flow_rewinds() {
    let daemon = Daemon::new();
    let (own, mut owns) = daemon.dials("", "9999.0.0");
    let (_other, mut others) = daemon.dials("exec:01", "9999.0.0");
    let on = json!({"driver": "local", "provider": "", "target": null});
    let begins = async |hold: &str| {
        let said = own.call("rewinding", json!({"hold": hold, "on": on}));
        said.await.unwrap()
    };
    let told = |does: &str, hold: &str| (does.to_owned(), json!(hold));
    let one = json!([{"of": "e1", "role": "one", "workdir": "/work"}]);
    assert_eq!(begins("a").await, json!({"working": one}));
    assert_eq!(holds(&mut others).await, told("hold", "a"));
    tokio::time::sleep(Duration::from_secs(101)).await;
    assert_eq!(holds(&mut others).await, told("hold", "a"));
    let ends = |hold: &str| own.notify("rewound", json!({ "hold": hold })).unwrap();
    ends("a");
    assert_eq!(holds(&mut others).await, told("unhold", "a"));

    // One an earlier daemon had them wait for.
    ends("before");
    assert_eq!(holds(&mut others).await, told("unhold", "before"));
    assert_eq!(holds(&mut owns).await, told("unhold", "before"));

    // Over before every host has answered: whichever was told of it hears that.
    let said = own.request("rewinding", json!({"hold": "b", "on": on}));
    drop(said.unwrap());
    ends("b");
    // Its runner has gone, and the rewind with it.
    begins("c").await;
    let mut next = holds(&mut others).await;
    if next == told("hold", "b") {
        assert_eq!(holds(&mut others).await, told("unhold", "b"));
        next = holds(&mut others).await;
    }
    assert_eq!(next, told("hold", "c"));
    own.close();
    assert_eq!(holds(&mut others).await, told("unhold", "c"));
    assert!(lock(&daemon.hosts().state).holds.is_empty());
    // It had not gone after all.
    let (own, _owns) = daemon.dials("", "9999.0.0");
    let said = json!({"hold": "c", "on": on});
    assert!(own.call("rewinding", said).await.is_ok());
    assert_eq!(holds(&mut others).await, told("hold", "c"));
}

/// A rewind that goes on while the link of its runner closes is waited for until
/// it is over, and one that is over is let go of by a host that dials after.
#[tokio::test(start_paused = true)]
async fn a_rewind_outlasts_the_link_of_its_runner() {
    let daemon = Daemon::new();
    let mut stands = left("running", Value::Null);
    stands["pid"] = json!(1);
    let (_, held) = daemon.record("", &stands);
    runs(&held);
    let (own, _owns) = daemon.dials("", "9999.0.0");
    let (_other, mut others) = daemon.dials("exec:01", "9999.0.0");
    let said = json!({"hold": "a", "on": {"driver": "local", "provider": "", "target": null}});
    let told = |does: &str| (does.to_owned(), json!("a"));
    own.call("rewinding", said.clone()).await.unwrap();
    assert_eq!(holds(&mut others).await, told("hold"));
    own.close();
    tokio::time::sleep(Duration::from_secs(350)).await;
    assert_eq!(holds(&mut others).await, told("hold"), "it is renewed");
    while others.try_recv().is_ok() {}
    // Told of nothing of its own as it dials again.
    let (own, mut owns) = daemon.dials("", "9999.0.0");
    own.call("rewinding", said.clone()).await.unwrap();
    assert_eq!(holds(&mut others).await, told("hold"));
    tokio::time::sleep(Duration::from_secs(5)).await;
    assert_eq!(lock(&daemon.hosts().state).holds.len(), 1);
    assert!(others.try_recv().is_err(), "it goes on");
    assert!(owns.try_recv().is_err());

    own.call("rewound", json!({"hold": "a"})).await.unwrap();
    assert_eq!(holds(&mut others).await, told("unhold"));
    let (_late, mut lates) = daemon.dials("exec:02", "9999.0.0");
    assert_eq!(holds(&mut lates).await, told("unhold"));
    assert!(own.call("rewinding", said).await.is_err(), "it is over");
    assert!(lock(&daemon.hosts().state).holds.is_empty());
}

/// REQ-DAEMON-034: a runner that runs and has not dialled is waited for, and counts as one with a
/// turn open where it does not; but for one being started, in which nothing is open yet.
#[tokio::test(start_paused = true)]
async fn req_daemon_034_a_runner_not_heard_of_may_be_working() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (_own, _) = daemon.dials("", "9999.0.0");
    let by = hosts.get("/work", "").unwrap();
    let mut said = left("running", Value::Null);
    said["pid"] = json!(4242);
    let (_, lock_of) = daemon.record("exec:01", &said);
    runs(&lock_of);
    let refused = hosts.rewinds(&by, "1:local").await.err().unwrap();
    assert_eq!(refused.code, 409);
    assert_eq!(
        refused.message,
        "The host of /work (pid 4242) does not answer, so whether a turn of its is open here is \
         not known, and nothing is rewound."
    );
    assert!(lock(&hosts.state).holds.is_empty());

    let key = ("/work".to_owned(), "exec:01".to_owned());
    let (_settles, starting) = watch::channel(None);
    lock(&hosts.state).starting.insert(key.clone(), starting);
    assert!(hosts.rewinds(&by, "1:local").await.is_ok());
    lock(&hosts.state).starting.remove(&key);
    let dials = async {
        tokio::time::sleep(Duration::from_secs(1)).await;
        daemon.dials("exec:01", "9999.0.0")
    };
    let (rewinding, _dialled) = tokio::join!(hosts.rewinds(&by, "1:local"), dials);
    assert_eq!(rewinding.unwrap().working.as_array().unwrap().len(), 1);
}

/// REQ-DAEMON-019: a client that went, and a host that did, are let go of whole; and what a host
/// still says to a client that went reaches no other, though its session took the place of that one.
#[tokio::test]
async fn req_daemon_019_who_went_is_let_go_of_and_is_mistaken_for_nobody() {
    let daemon = Daemon::new();
    let (runner, mut asked) = daemon.dials("", "9999.0");
    let hosted = Arc::downgrade(&daemon.hosts().get("/work", "").unwrap());
    let mut tags = HashSet::new();
    for _ in 0..50 {
        let (session, client) = {
            let (session, client, _told) = daemon.session(None);
            (Arc::downgrade(&session), client)
        };
        let hello = json!({"protocol": "5.0.0", "client": {"name": "one", "kind": "cli"}});
        client.call("session.hello", hello).await.unwrap();
        let at = json!({"workspace": "/work", "slot": ""});
        client.call("epic.attach", at).await.unwrap();
        client.close();
        waits(|| session.strong_count() == 0).await;
        while let Ok((method, said)) = asked.try_recv() {
            if method == "attach" {
                assert!(tags.insert(said["tag"].to_string()), "{said} names two");
            }
        }
    }
    assert_eq!(tags.len(), 50);
    runner.close();
    waits(|| hosted.strong_count() == 0).await;
}

/// REQ-DAEMON-026: a worker that was being started as a runner died, which nobody noted, is waited
/// for as those are that were: told by where it calls back and by when it started. One of before
/// that, or of another home, is not.
#[tokio::test]
async fn a_worker_that_was_being_started_as_its_runner_died_is_waited_for() {
    // Another thread notes the process as it is started, which a Mac tells of its own alone.
    let calls_back = |machine: &Path| {
        let mut one = std::process::Command::new("python3");
        let at = machine.join("tmp/abcdef/s");
        one.args(["-c", "import time; time.sleep(600)"]);
        one.env("HMZ_FLOW_CALLBACK", format!("0123:{}", at.display()));
        let one = one.spawn().unwrap();
        let _ = std::fs::create_dir_all(machine.join("tmp"));
        one
    };
    let now = || {
        let now = std::time::SystemTime::now().duration_since(std::time::SystemTime::UNIX_EPOCH);
        now.unwrap().as_secs_f64()
    };
    for (is_its, starts, waits) in [(true, 0.0, true), (false, 0.0, false), (true, 60.0, false)] {
        let daemon = Daemon::new();
        daemon.hosts().settled_by(Arc::new(Settled::default()));
        let own = daemon.app.places.machine.clone();
        let other = tempfile::tempdir().unwrap();
        let mut worker = calls_back(if is_its { &own } else { other.path() });
        let (record, mut lock) = daemon.record("", &left("running", Value::Null));
        std::io::Write::write_all(&mut lock, format!("starts {}\n", now() + starts).as_bytes())
            .unwrap();
        drop(lock);
        let hosts = daemon.hosts().clone();
        let settles = tokio::spawn(async move { hosts.settles(&record).await });
        tokio::time::sleep(Duration::from_secs(3)).await;
        assert_eq!(settles.is_finished(), !waits, "{is_its} {starts}");
        worker.kill().unwrap();
        worker.wait().unwrap();
        let settled = tokio::time::timeout(Duration::from_secs(5), settles).await;
        assert!(settled.expect("it is settled").unwrap().unwrap());
    }
}

/// REQ-DAEMON-026: the sockets of a runner that has ended are taken away, but not while another
/// runs that names its own alike: the names say only a part of whose they are.
#[tokio::test]
async fn sockets_that_may_be_a_living_runners_stay() {
    let daemon = Daemon::new();
    let (record, _lock) = daemon.record("", &left("ended", json!(0)));
    let said = whose(&record);
    let machine = &daemon.app.places.machine;
    let [socket, longer, others] = ["0a1f", "0a1f0", "0B1F"]
        .map(|own| machine.join(format!("flow-{said}{own}.sock")))
        .map(|at| {
            drop(std::os::unix::net::UnixListener::bind(&at).unwrap());
            at
        });
    let like = record.with_file_name(format!("{said}00000000.json"));
    let lives = File::create(format!("{}.lock", like.display())).unwrap();
    fs::write(&like, "{}").unwrap();
    runs(&lives);
    assert!(daemon.hosts().settles(&record).await.unwrap());
    assert!(!record.exists() && socket.exists());

    // Let go of for a program another test is starting too, which has it until it runs.
    // SAFETY: the descriptor is this file's, open for as long as the call.
    assert_eq!(unsafe { libc::flock(lives.as_raw_fd(), libc::LOCK_UN) }, 0);
    // Its record has gone already, as where somebody else settled it.
    assert!(daemon.hosts().settles(&record).await.unwrap());
    assert!(!socket.exists() && longer.exists() && others.exists());
}
