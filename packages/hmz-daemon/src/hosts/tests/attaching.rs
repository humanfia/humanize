use super::*;
use crate::hosts::starting::{holding, running};

/// REQ-DAEMON-026: a folderless workspace is kept while a host starts or stands in it, though
/// nothing of it is recorded yet, and is nobody's once that host is gone.
#[tokio::test]
async fn req_daemon_026_a_folderless_workspace_is_its_hosts() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let at = daemon.app.places.nofolder().unwrap();
    let record = daemon.app.places.host_record(&at, "chat:0a");
    // One on its way up, which is waited for and not started again.
    let lock_of = File::create(format!("{}.lock", record.display())).unwrap();
    runs(&lock_of);
    let (opener, workspace) = (hosts.clone(), at.clone());
    let opening = tokio::spawn(async move { opener.opened(&workspace, "chat:0a").await });
    waits(|| lock(&hosts.state).waiting.contains_key(&record)).await;
    hosts.sweeps(&at);
    assert!(Path::new(&at).is_dir(), "swept from under a host starting");

    let (session, far, _asked) = daemon.session(None);
    let said = json!({
        "workspace": at, "slot": "chat:0a", "pid": 1, "started": "", "protocol": "4.16.0",
        "version": "9999.0",
    });
    hosts.hello(&session, &said).unwrap();
    opening.await.unwrap().unwrap();
    hosts.sweeps(&at);
    assert!(Path::new(&at).is_dir(), "swept from under a host");
    far.close();
    waits(|| {
        hosts.sweeps(&at);
        !Path::new(&at).exists()
    })
    .await;
}

/// REQ-DAEMON-025: the lock of a runner's record is waited for while it is only looked at, is
/// another's where a runner holds it, and is nobody's where it cannot be made.
#[test]
fn req_daemon_025_a_look_at_a_lock_is_waited_out() {
    let root = tempfile::tempdir().unwrap();
    let record = root.path().join("one.json");
    let looked = File::create(root.path().join("one.json.lock")).unwrap();
    let takes = |how| {
        // SAFETY: the descriptor is this file's, open for as long as the call.
        assert_eq!(unsafe { libc::flock(looked.as_raw_fd(), how) }, 0);
    };
    takes(libc::LOCK_SH);
    std::thread::scope(|scope| {
        let runner = scope.spawn(|| holding(&record));
        std::thread::sleep(Duration::from_millis(100));
        assert!(!runner.is_finished(), "a look at it is no runner");
        takes(libc::LOCK_UN);
        let held = runner.join().unwrap().unwrap();
        assert!(held.is_some() && running(&record));
    });
    takes(libc::LOCK_EX);
    assert!(holding(&record).unwrap().is_none());

    assert!(holding(&root.path().join("none/one.json")).is_err());
    fs::create_dir(root.path().join("two.json.lock")).unwrap();
    assert!(holding(&root.path().join("two.json")).is_err());
}

/// REQ-DAEMON-019: a start is reserved on a host whose runner spells this store through a link,
/// and on none that says no whole path of it.
#[tokio::test]
async fn req_daemon_019_a_store_is_the_same_through_a_link() {
    let daemon = Daemon::new();
    let hosts = daemon.hosts();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    let hosted = hosts.get("/work", "").unwrap();
    let (session, _far, _told) = daemon.session(None);
    let sub = Subscription::new(session, hosted, None);
    let data = &daemon.app.places.data;
    fs::create_dir_all(data).unwrap();
    let linked = daemon.root.path().join("linked");
    std::os::unix::fs::symlink(data, &linked).unwrap();

    let here = std::env::current_dir().unwrap();
    let up = "../".repeat(here.components().count() - 1);
    let from_here = format!("{up}{}", data.strip_prefix("/").unwrap().display());
    assert!(Path::new(&from_here).is_dir());
    daemon.record("", &json!({"data": from_here}));
    let why = hosts.reserves("attempt-1", &sub).await.unwrap_err();
    assert!(why.message.contains("another store"), "{}", why.message);

    daemon.record("", &json!({"data": linked}));
    hosts.reserves("attempt-1", &sub).await.unwrap();
    assert!(hosts.attempted("/work", "attempt-1"));
}

/// REQ-DAEMON-019: an epic told again before the subscription is answered is what was, which ends
/// no scope; the next to start does.
#[tokio::test]
async fn req_daemon_019_an_earlier_epic_told_again_ends_no_scope() {
    let daemon = Daemon::new();
    let (_runner, _asked) = daemon.dials("", "9999.0");
    let hosted = daemon.hosts().get("/work", "").unwrap();
    let reach = Reach {
        scope: "epic".to_owned(),
        workspace: "/work".to_owned(),
        epic: "hers".to_owned(),
        ..Reach::default()
    };
    let (session, _far, mut told) = daemon.session(Some(reach));
    let sub = Subscription::new(session, hosted, None);
    let run = |epic: &str| json!({"type": "run", "state": "running", "run": 1, "epic": epic});
    for epic in ["earlier", "hers"] {
        sub.told(run(epic));
    }
    sub.opened();
    assert!(!sub.is_gone());
    sub.told(run("later"));
    let gone = json!({"type": "gone", "why": "out of Ai-chan's scope"});
    for said in [run("earlier"), run("hers"), gone] {
        assert_eq!(told.recv().await.unwrap().1["message"], said);
    }
    assert!(sub.is_gone());
}

/// REQ-DAEMON-025: attaching to a host that closes before it answers may have been done, which is
/// said apart from what was never sent.
#[tokio::test]
async fn req_daemon_025_an_answer_lost_is_said_apart() {
    let daemon = Daemon::new();
    let (near, far) = tokio::io::duplex(1 << 20);
    let near = tokio::io::split(near);
    let admitted = Sessions::admit(&daemon.app, near, Carried::local(), || true).unwrap();
    let (from, to) = tokio::io::split(far);
    let mute = Arc::new(Mute(Mutex::default()));
    let far = Peer::new(from, to, PeerConfig::SESSION, mute.clone());
    let said = json!({
        "workspace": "/work", "slot": "", "pid": 1, "started": "", "protocol": "4.16.0",
        "version": "9999.0",
    });
    daemon.hosts().hello(&admitted, &said).unwrap();
    let hosted = daemon.hosts().get("/work", "").unwrap();
    let (session, _client, _told) = daemon.session(None);
    let sub = Subscription::new(session, hosted.clone(), None);
    let attaches = {
        let (hosted, sub) = (hosted.clone(), sub.clone());
        tokio::spawn(async move { hosted.attach(&sub, false, None, "one").await })
    };
    waits(|| !lock(&mute.0).is_empty()).await;
    far.close();
    let lost = attaches.await.unwrap().unwrap_err();
    let unsent = hosted.attach(&sub, false, None, "one").await.unwrap_err();
    for (why, data) in [(lost, Some(json!({"lost": true}))), (unsent, None)] {
        assert_eq!((why.code, &*why.message), (409, "this host has closed"));
        assert_eq!(why.data, data);
    }
}
