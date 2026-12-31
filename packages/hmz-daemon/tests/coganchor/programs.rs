//! What a harness driver has its owner start, by the real controller: programs of this machine and
//! homes that stand in for a user's, of no session. The driver is this test ([`Driver`]), which
//! speaks through a process that hands on what either end says: `doubles/relay`.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use hmz_daemon::plugins::drivers::{Drivers, Using};
use hmz_daemon::plugins::{DiscoveredPlugin, Kind, load_manifest};
use hmz_daemon::wire::harness::Owner;
use hmz_daemon::wire::peer::CallError;
use hmz_daemon::wire::{Call, Peer, PeerConfig, Serve};
use serde_json::{Value, json};
use tokio::net::UnixStream;

use super::far::{Home, PATIENCE};
use crate::common::double;
use crate::processes::{self, APART};

/// The most of a program's output that may be sent and not acknowledged.
const MOST: usize = 1_048_576;

/// What the driver was told of the programs it had started.
#[derive(Default)]
struct Told {
    /// Of each stream of each program, as `<its id> <the stream>`.
    said: std::collections::HashMap<String, Vec<u8>>,
    exited: Vec<Value>,
    /// How much of each is not acknowledged, now and at the most.
    open: std::collections::HashMap<String, usize>,
    most: std::collections::HashMap<String, usize>,
    /// How much was not as a program was said to have ended.
    early: usize,
}

struct Hears {
    told: Arc<Mutex<Told>>,
    late: Duration,
}

impl Serve for Hears {
    fn serve(&self, call: Call) {
        let mut told = self.told.lock().unwrap();
        let text = |name: &str| call.params[name].as_str().unwrap().to_owned();
        if call.method == "process.exited" {
            let open = told.open.get(&text("process")).copied();
            told.early += open.unwrap_or_default();
            told.exited.push(Value::Object(call.params.clone()));
            return call.answer(json!({}));
        }
        assert_eq!(call.method, "process.output");
        let data = STANDARD.decode(text("data")).unwrap();
        let id = text("process");
        let open = told.open.entry(id.clone()).or_default();
        *open += data.len();
        let open = *open;
        let most = told.most.entry(id.clone()).or_default();
        *most = open.max(*most);
        let whose = format!("{id} {}", text("stream"));
        told.said.entry(whose).or_default().extend(&data);
        let (told, late) = (self.told.clone(), self.late);
        tokio::spawn(async move {
            tokio::time::sleep(late).await;
            *told.lock().unwrap().open.get_mut(&id).unwrap() -= data.len();
            call.answer(json!({}));
        });
    }
}

/// A driver whose owner is a process of Humanize's in a home of its own, with a CLI whose home is
/// the directory `.acme` of a user: of an account's that says so, for none of this test's own to
/// be read.
struct Driver {
    peer: Peer,
    told: Arc<Mutex<Told>>,
    root: PathBuf,
    user: PathBuf,
    using: Option<Using>,
    drivers: Drivers,
    home: Home,
}

impl Driver {
    async fn new() -> Self {
        Self::of(json!({}), Duration::ZERO).await
    }

    /// One whose profile says this besides, and which acknowledges what it is sent so late.
    async fn of(also: Value, late: Duration) -> Self {
        let home = Home::real();
        let root = PathBuf::from(home.dir("relay"));
        let user = PathBuf::from(home.dir("user/.acme"));
        fs::copy(
            double("relay").join("harness_driver.py"),
            root.join("harness_driver.py"),
        )
        .unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"relay\"\n\
                        name = \"Relay\"\n[exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
        fs::write(root.join("hmz.toml"), manifest).unwrap();
        let mut profile = json!({
            "name": "acme", "aliases": ["acme"], "home_var": "ACME_HOME", "home_dir": ".acme",
            "logs": [], "efforts": [], "rewrites": ["config.toml"], "sessions": ["sessions/*"],
            "creds": ["auth.json"], "ambient": ["CARGO_MANIFEST_DIR"],
        });
        for (name, one) in also.as_object().unwrap() {
            profile[name] = one.clone();
        }
        let info = json!({
            "profile": profile, "models": null, "accounts": null, "mirror": null,
            "adoption": null, "tally": null, "install": null, "traces": false, "skills": false,
        });
        fs::write(root.join("info.json"), info.to_string()).unwrap();
        let plugin = DiscoveredPlugin {
            manifest: load_manifest(&root, Kind::Harness).unwrap(),
            origin: "user".into(),
            root: root.clone(),
        };
        let owner = Owner {
            pid: std::process::id().into(),
            started: "20260101000000000000".into(),
            run: None,
        };
        let drivers = Drivers::of(&home.places, owner, None).reaching(Arc::new(home.client()));
        let using = drivers.using(&plugin).await.unwrap();
        let told = Arc::<Mutex<Told>>::default();
        let hears = Hears {
            told: told.clone(),
            late,
        };
        let stream = UnixStream::connect(root.join("at")).await.unwrap();
        let (from, to) = stream.into_split();
        let peer = Peer::new(from, to, PeerConfig::DRIVER, Arc::new(hears));
        Self {
            peer,
            told,
            root,
            user,
            using: Some(using),
            drivers,
            home,
        }
    }

    async fn asks(&self, method: &str, params: Value) -> Result<Value, String> {
        within(self.asked(method, params)).await
    }

    /// The same, for as long as it takes.
    async fn asked(&self, method: &str, params: Value) -> Result<Value, String> {
        let said = self.peer.call(method, params).await;
        said.map_err(|why| match why {
            CallError::Refused(fault) => format!("{}: {}", fault.kind(), fault.message),
            why => why.to_string(),
        })
    }

    async fn does(&self, method: &str, params: Value) -> Value {
        let said = self.asks(method, params.clone()).await;
        said.unwrap_or_else(|why| panic!("{method} {params}: {why}"))
    }

    /// An account whose user has their home where this one's is.
    fn account(&self) -> Value {
        json!({"cli": "acme", "name": "work", "env": {"ACME_HOME": self.user}})
    }

    /// What starts a shell that does this, with the account.
    fn shell(&self, does: &str) -> Value {
        json!({"account": self.account(), "argv": ["/bin/sh", "-c", does]})
    }

    async fn starts(&self, does: &str) -> (String, i32) {
        self.started(self.shell(does)).await
    }

    async fn started(&self, params: Value) -> (String, i32) {
        let said = self.does("process.start", params).await;
        let pid = said["pid"].as_i64().expect("it is of this machine");
        let id = said["process"].as_str().unwrap().to_owned();
        (id, pid.try_into().unwrap())
    }

    /// What a program wrote so far to its output.
    fn said(&self, id: &str) -> String {
        let told = self.told.lock().unwrap();
        let said = told.said.get(&format!("{id} stdout"));
        String::from_utf8(said.cloned().unwrap_or_default()).unwrap()
    }

    /// Waits until a program wrote so many numbers, which it answers.
    async fn numbers(&self, id: &str, count: usize) -> Vec<i32> {
        let numbers = || {
            let said = self.said(id);
            let whole = said.rsplit_once('\n').map_or("", |one| one.0).to_owned();
            whole
                .split_whitespace()
                .map(|one| one.parse().unwrap())
                .collect::<Vec<_>>()
        };
        until("its numbers", || numbers().len() >= count).await;
        numbers()
    }

    /// Waits until a program is said to have ended, and answers how.
    async fn exits(&self, id: &str) -> Value {
        let exited = || {
            let told = self.told.lock().unwrap();
            told.exited.iter().find(|one| one["process"] == id).cloned()
        };
        until("the end of a program", || exited().is_some()).await;
        exited().unwrap()
    }

    /// Opens a home of the account.
    async fn opens(&self, mut params: Value) -> (Value, Value) {
        params["account"] = self.account();
        let said = self.does("home.open", params).await;
        (said["home"].clone(), said)
    }

    /// Runs a shell to its end in a home, and answers what it wrote.
    async fn runs_in(&self, home: &Value, does: &str) -> String {
        let mut params = self.shell(does);
        params["home"] = home.clone();
        let said = self.does("process.run", params).await;
        assert_eq!(said["code"], 0, "{does}: {}", decoded(&said["err"]));
        decoded(&said["out"])
    }

    fn writes(&self, name: &str, text: &str) -> PathBuf {
        let at = self.user.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(&at, text).unwrap();
        at
    }

    async fn ends(mut self) {
        drop(self.using.take());
        within(self.drivers.close()).await;
    }
}

fn decoded(said: &Value) -> String {
    String::from_utf8(STANDARD.decode(said.as_str().unwrap()).unwrap()).unwrap()
}

fn read(at: impl AsRef<Path>) -> String {
    fs::read_to_string(at).unwrap()
}

async fn within<T>(does: impl Future<Output = T>) -> T {
    let said = tokio::time::timeout(PATIENCE, does).await;
    said.expect("it did not come to an end in time")
}

async fn until(what: &str, is: impl Fn() -> bool) {
    let waits = async {
        while !is() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    let waited = tokio::time::timeout(PATIENCE, waits).await;
    waited.unwrap_or_else(|_| panic!("{what} never came"));
}

/// Waits for what is long, for as long as `far` says that more of it has come: how fast it comes is
/// the machine's to say, and that it goes on is not.
async fn while_it_goes_on<T>(does: impl Future<Output = T>, far: impl Fn() -> usize) -> T {
    let mut does = std::pin::pin!(does);
    let mut was = far();
    loop {
        if let Ok(said) = tokio::time::timeout(PATIENCE, &mut does).await {
            return said;
        }
        let now = far();
        assert!(now > was, "nothing more came after {now}");
        was = now;
    }
}

/// Waits until every one of these has come so far.
async fn all_read(most: usize, read: impl Fn() -> Vec<usize>) {
    // One that has all it is waited for does not hide another that has come to a stand.
    let far = || read().iter().map(|one| *one.min(&most)).sum();
    let waits = async {
        while read().iter().any(|one| *one < most) {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    while_it_goes_on(waits, far).await;
}

/// REQ-HRNDRV-057, INV-HRNDRV-007, INV-HRNDRV-008 (Output and an exit together): all of it, in
/// order and never more than a mebibyte of it unacknowledged, and then the end.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_057_all_a_program_wrote_comes_ahead_of_its_end() {
    let driver = Driver::of(json!({}), Duration::from_millis(5)).await;
    let does = "python3 -c 'import os, sys\n\
                for one in range(3 << 10):\n \
                sys.stdout.buffer.write(one.to_bytes(4, \"big\") * 256)\n \
                one % 7 or (sys.stderr.buffer.write(one.to_bytes(4, \"big\")), \
                sys.stderr.flush())\n\
                sys.stdout.flush(); os._exit(7)'";
    let (id, _) = driver.starts(does).await;
    let ended = json!({"process": id, "code": 7, "signal": null});
    assert_eq!(driver.exits(&id).await, ended);
    let out: Vec<u8> = (0..3_u32 << 10)
        .flat_map(|one| one.to_be_bytes().repeat(256))
        .collect();
    let err: Vec<u8> = (0..3_u32 << 10)
        .filter(|one| one % 7 == 0)
        .flat_map(u32::to_be_bytes)
        .collect();
    {
        let told = driver.told.lock().unwrap();
        assert!(told.said[&format!("{id} stdout")] == out);
        assert!(told.said[&format!("{id} stderr")] == err);
        assert_eq!(told.early, 0);
        assert!(told.most[&id] <= MOST, "{} at once", told.most[&id]);
    }
    driver.ends().await;
}

/// INV-HRNDRV-007, INV-HRNDRV-008: a flood without an end is held for as long as its driver takes,
/// time and again, with nothing lost and all else going on.
#[tokio::test(flavor = "multi_thread")]
async fn inv_hrndrv_008_a_flood_waits_for_its_reader() {
    let driver = Driver::of(json!({}), Duration::from_millis(20)).await;
    let (id, _) = driver.starts("yes 0123456").await;
    let read = || {
        let told = driver.told.lock().unwrap();
        let said = told.said.get(&format!("{id} stdout"));
        vec![said.map_or(0, Vec::len)]
    };
    all_read(MOST, read).await;
    let beside = driver.shell("echo beside");
    let said = driver.does("process.run", beside).await;
    assert_eq!(decoded(&said["out"]), "beside\n");
    // Longer than all the controller lets wait for this end before it gives a session up.
    all_read(64 * MOST, read).await;
    let stops = json!({"process": id, "grace_ms": 0});
    let how = driver.does("process.stop", stops).await;
    assert!([json!(15), json!(9)].contains(&how["signal"]), "{how}");
    driver.exits(&id).await;
    let said = driver.said(&id);
    let whole = "0123456\n".repeat(said.len() / 8 + 1);
    assert!(whole.starts_with(&said), "of {}", said.len());
    {
        let told = driver.told.lock().unwrap();
        assert!(told.most[&id] <= MOST, "{} at once", told.most[&id]);
        assert_eq!(told.early, 0);
    }
    driver.ends().await;
}

/// INV-HRNDRV-008: several floods at once each wait for their reader, none loses anything, and what
/// else the driver has started goes on beside them.
#[tokio::test(flavor = "multi_thread")]
async fn inv_hrndrv_008_several_floods_wait_beside_a_quiet_program() {
    let driver = Driver::of(json!({}), Duration::from_millis(20)).await;
    let (quiet, _) = driver.starts("while read x; do echo \"$x\"; done").await;
    let mut floods = Vec::new();
    for nth in 0..3 {
        floods.push(driver.starts(&format!("yes 012345{nth}")).await.0);
    }
    let read = |id: &str| {
        let told = driver.told.lock().unwrap();
        told.said.get(&format!("{id} stdout")).map_or(0, Vec::len)
    };
    // More of them all than the controller lets wait for this end before it gives a session up.
    for (nth, most) in [8, 16, 24, 32].into_iter().enumerate() {
        all_read(most * MOST, || floods.iter().map(|id| read(id)).collect()).await;
        let typed = json!({"process": quiet, "data": STANDARD.encode(format!("{nth}\n"))});
        let said = driver.does("process.write", typed).await;
        assert_eq!(said, json!({"open": true}));
        assert_eq!(driver.numbers(&quiet, nth + 1).await[nth], nth as i32);
    }
    assert_eq!(driver.told.lock().unwrap().exited, Vec::<Value>::new());
    for (nth, id) in floods.iter().enumerate() {
        let stops = json!({"process": id, "grace_ms": 0});
        let how = driver.does("process.stop", stops).await;
        assert!([json!(15), json!(9)].contains(&how["signal"]), "{how}");
        driver.exits(id).await;
        let said = driver.said(id);
        let whole = format!("012345{nth}\n").repeat(said.len() / 8 + 1);
        assert!(whole.starts_with(&said), "of {}", said.len());
        let told = driver.told.lock().unwrap();
        assert!(told.most[id] <= MOST, "{} at once", told.most[id]);
        assert_eq!(told.early, 0);
    }
    driver.ends().await;
}

/// `process.write` is answered once the program's pipe took it: no sooner, though what else is
/// asked meanwhile is; all of it is typed in order, but what is given up before its turn.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_typed_is_answered_once_the_program_took_it() {
    let driver = Driver::new().await;
    let read = driver.root.join("read");
    let does = format!(
        "echo 1; while [ ! -e '{}' ]; do sleep .02; done; wc -c; exec sleep 60",
        read.display()
    );
    let (id, _) = driver.starts(&does).await;
    driver.numbers(&id, 1).await;
    let types = |size: usize, eof: bool| {
        let data = STANDARD.encode(vec![b'x'; size]);
        let params = json!({"process": id, "data": data, "eof": eof});
        driver.peer.request("process.write", params).unwrap()
    };
    let mut first = types(3 * MOST, false);
    let mut given_up = types(5, false);
    let mut last = types(7, true);
    let soon = tokio::time::timeout(Duration::from_millis(700), first.wait());
    assert!(soon.await.is_err(), "answered though nothing was read");
    given_up.cancel();
    let Err(CallError::Refused(why)) = within(given_up.wait()).await else {
        panic!("typed though it was given up");
    };
    assert_eq!(why.kind(), "Cancelled");
    let soon = tokio::time::timeout(Duration::from_millis(50), last.wait());
    assert!(soon.await.is_err(), "answered ahead of what is before it");
    // Of the program itself, and of another.
    let looked = driver.does("process.look", json!({"process": id})).await;
    assert_eq!(looked["running"], true);
    let beside = driver
        .does("process.run", driver.shell("echo beside"))
        .await;
    assert_eq!(decoded(&beside["out"]), "beside\n");
    fs::write(&read, "").unwrap();
    for one in [&mut first, &mut last] {
        assert_eq!(within(one.wait()).await.unwrap(), json!({"open": true}));
    }
    let all = i32::try_from(3 * MOST + 7).unwrap();
    assert_eq!(driver.numbers(&id, 2).await[1], all);
    driver.does("process.stop", json!({"process": id})).await;
    driver.ends().await;
}

/// `process.write` to a program that never reads: given up, it is answered, and so it is as the
/// program is stopped, which does not wait for it.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_never_read_is_answered_as_it_is_given_up_or_the_program_ends() {
    let driver = Driver::new().await;
    let (id, _) = driver.starts("echo 1; exec sleep 60").await;
    driver.numbers(&id, 1).await;
    let types = || {
        let data = STANDARD.encode(vec![b'x'; 3 * MOST]);
        let params = json!({"process": id, "data": data});
        driver.peer.request("process.write", params).unwrap()
    };
    let (mut given_up, mut left) = (types(), types());
    let soon = tokio::time::timeout(Duration::from_millis(700), given_up.wait());
    assert!(soon.await.is_err(), "answered though nothing was read");
    given_up.cancel();
    let Err(CallError::Refused(why)) = within(given_up.wait()).await else {
        panic!("it was never read");
    };
    assert_eq!(why.kind(), "Cancelled");
    let soon = tokio::time::timeout(Duration::from_millis(300), left.wait());
    assert!(soon.await.is_err(), "answered though nothing was read");
    let stops = json!({"process": id, "grace_ms": 5000});
    let said = driver.does("process.stop", stops).await;
    assert_eq!(said, json!({"code": null, "signal": 15}));
    // Whether it runs is as far as this is told by then.
    let left = within(left.wait()).await.unwrap();
    assert!(left["open"].is_boolean(), "{left}");
    driver.ends().await;
}

/// `process.run` answers `TooLarge` past 67108864 bytes of both streams together, the program
/// stopped.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_that_writes_more_than_is_answered_is_stopped() {
    let driver = Driver::new().await;
    let pid = driver.root.join("pid");
    let far = driver.root.join("far");
    // A mebibyte at a time, for it to say how far it is.
    let does = format!(
        "echo $$ > '{}'; far() {{ echo >> '{}'; }}; \
         for one in $(seq 32); do head -c 1048576 /dev/zero; far; done; \
         for one in $(seq 32); do head -c 1048576 /dev/zero >&2; far; done; \
         head -c 1 /dev/zero >&2; exec sleep 600",
        pid.display(),
        far.display()
    );
    let ran = driver.asked("process.run", driver.shell(&does));
    let ran = while_it_goes_on(ran, || fs::read(&far).map_or(0, |one| one.len())).await;
    let why = ran.unwrap_err();
    assert!(why.starts_with("TooLarge"), "{why}");
    assert!(!processes::runs(read(&pid).trim().parse().unwrap()));
    driver.ends().await;
}

/// REQ-HRNDRV-057: the end of a program is told though something it left behind, in a session of its
/// own, goes on writing where it wrote.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_057_what_is_left_writing_does_not_keep_the_end() {
    let driver = Driver::new().await;
    let writes = "import os, time; os.setsid(); print(os.getpid(), flush=True); \
                  [(os.write(1, b\"0\\n\" * 32768), time.sleep(.02)) for _ in range(5000)]";
    let does = format!("python3 -c '{writes}' & read x; exit 7");
    let (id, _) = driver.starts(&does).await;
    // Told once it writes, for that to be what is left.
    let left = driver.numbers(&id, 9).await[0];
    let typed = json!({"process": id, "data": STANDARD.encode("\n")});
    driver.does("process.write", typed).await;
    let ended = json!({"process": id, "code": 7, "signal": null});
    assert_eq!(driver.exits(&id).await, ended);
    assert!(processes::runs(left));
    driver.ends().await;
    until("the end of what was left", || !processes::runs(left)).await;
}

/// REQ-HRNDRV-058 (A child that ignores the signal, Stopped twice): the child is in a session of
/// its own, which its parent did not wait for.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_a_program_is_stopped_with_all_it_started() {
    let driver = Driver::new().await;
    let child = "trap \"\" TERM; echo $$; while :; do sleep 0.05; done";
    let does = format!("echo $$; {APART} sh -c '{child}' & sleep 60; wait");
    let (id, pid) = driver.starts(&does).await;
    let pids = driver.numbers(&id, 2).await;
    assert!(pids.contains(&pid), "{pids:?} {pid}");
    let said = driver
        .does("process.stop", json!({"process": id, "grace_ms": 200}))
        .await;
    assert!(!pids.iter().any(|pid| processes::runs(*pid)), "{pids:?}");
    assert_eq!(said, json!({"code": null, "signal": 15}));
    driver.exits(&id).await;
    let again = driver.does("process.stop", json!({"process": id})).await;
    assert_eq!(again, said);

    // One that ended by itself is answered with how it did.
    let (id, _) = driver.starts("exit 3").await;
    driver.exits(&id).await;
    let said = driver.does("process.stop", json!({"process": id})).await;
    assert_eq!(said, json!({"code": 3, "signal": null}));
    driver.ends().await;
}

/// A program that cleans up as it is asked to end has its time to.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_a_program_that_is_stopped_ends_by_itself_where_it_does() {
    let driver = Driver::new().await;
    let does = "trap 'sleep 0.3; echo 0; exit 9' TERM; echo $$; while :; do sleep 0.05; done";
    let (id, _) = driver.starts(does).await;
    driver.numbers(&id, 1).await;
    let said = driver.does("process.stop", json!({"process": id})).await;
    assert_eq!(said, json!({"code": 9, "signal": null}));
    driver.exits(&id).await;
    assert_eq!(driver.numbers(&id, 2).await[1], 0);
    driver.ends().await;
}

/// REQ-HRNDRV-058: what a program started is asked to end as it is, and has its time to.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_what_a_program_started_ends_by_itself_where_it_does() {
    let driver = Driver::new().await;
    let child = "trap \"echo 0; exit\" TERM; echo $$; while :; do sleep 0.05; done";
    let does = format!("{APART} sh -c '{child}' & wait");
    let (id, _) = driver.starts(&does).await;
    // Which it says once it hears the signal.
    let child = driver.numbers(&id, 1).await[0];
    let since = std::time::Instant::now();
    let stops = json!({"process": id, "grace_ms": 15000});
    let said = driver.does("process.stop", stops).await;
    assert_eq!(said, json!({"code": null, "signal": 15}));
    assert!(since.elapsed() < Duration::from_secs(14));
    driver.exits(&id).await;
    assert_eq!(driver.numbers(&id, 2).await, [child, 0]);
    driver.ends().await;
}

/// REQ-HRNDRV-058: with no time to end at all, a program is still asked to first.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_one_with_no_time_to_end_is_asked_to_first() {
    let driver = Driver::new().await;
    let (id, _) = driver.starts("echo 1; exec sleep 60").await;
    driver.numbers(&id, 1).await;
    let stops = json!({"process": id, "grace_ms": 0});
    let said = driver.does("process.stop", stops).await;
    // The first signal is what it ends by where nothing keeps it from that.
    assert_eq!(said, json!({"code": null, "signal": 15}));
    driver.ends().await;
}

/// REQ-HRNDRV-058: one whose parent ended before anybody looked, in a session of its own, is the
/// program's as well, told by nothing but what it was started with. It is no program that comes with
/// the system, of which a Mac does not say that.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_an_orphan_in_a_session_of_its_own_is_stopped_too() {
    let driver = Driver::new().await;
    let orphan = "import os, sys, time\n\
                  if os.fork(): sys.exit()\n\
                  os.setsid()\n\
                  if os.fork(): sys.exit()\n\
                  print(os.getpid(), flush=True); time.sleep(60)";
    let does = format!("python3 -c '{orphan}'; while :; do sleep 0.05; done");
    let (id, _) = driver.starts(&does).await;
    let orphan = driver.numbers(&id, 1).await[0];
    assert!(processes::runs(orphan));
    driver.does("process.stop", json!({"process": id})).await;
    assert!(!processes::runs(orphan));
    driver.ends().await;
}

/// REQ-HRNDRV-058: what a program starts just as it is told to end is ended as well.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_058_what_is_started_as_a_program_ends_is_stopped_too() {
    let driver = Driver::new().await;
    for number in 0..10 {
        let helper = format!("5{number}.{}", std::process::id());
        let does = format!(
            "trap 'setsid sleep {helper} & exit 0' TERM; echo $$; while :; do sleep 0.01; done"
        );
        let (id, _) = driver.starts(&does).await;
        driver.numbers(&id, 1).await;
        driver.does("process.stop", json!({"process": id})).await;
        let left = processes::those_of(&helper);
        assert!(left.is_empty(), "{left:?}");
    }
    driver.ends().await;
}

/// A program is seen with all it started, a signal goes to it, to all of them or to those named.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_is_looked_at_and_signalled() {
    let driver = Driver::new().await;
    let child = |name: &str| {
        format!("sh -c 'trap \"echo {name}\" USR1; echo $$; while :; do sleep 0.05; done' &")
    };
    let does = format!(
        "trap 'echo 1' USR1; {} {} echo $$; while :; do sleep 0.05; done",
        child("2"),
        child("3")
    );
    let (id, pid) = driver.starts(&does).await;
    let pids = driver.numbers(&id, 3).await;
    let looked = driver.does("process.look", json!({"process": id})).await;
    assert_eq!(
        (&looked["running"], &looked["waiting"]),
        (&json!(true), &json!(0))
    );
    let tree = looked["tree"].as_array().unwrap();
    for one in &pids {
        let found = tree.iter().find(|of| of["pid"] == *one).unwrap();
        if *one != pid {
            assert_eq!(found["parent"], pid);
        }
        assert!(found["cpu_ms"].is_i64(), "{found}");
        assert!(
            found["started"].as_f64().is_some_and(|at| at > 1.7e9),
            "{found}"
        );
    }

    let heard = |from: usize| {
        let said = driver.said(&id);
        let mut names: Vec<_> = said.split_whitespace().skip(from).collect();
        names.sort_unstable();
        names.join(" ")
    };
    let usr1 = libc::SIGUSR1;
    let one = json!({"process": id, "signal": usr1});
    driver.does("process.signal", one).await;
    until("the program's own", || heard(3) == "1").await;
    let all = json!({"process": id, "signal": usr1, "to": "tree"});
    driver.does("process.signal", all).await;
    until("everybody's", || heard(4) == "1 2 3").await;
    let mut children = pids.iter().filter(|one| **one != pid);
    // Neither this test nor what is nobody's is a process of the program.
    let named = json!([children.next().unwrap(), std::process::id(), 1]);
    let named = json!({"process": id, "signal": libc::SIGKILL, "pids": named});
    driver.does("process.signal", named).await;
    until("a child's end", || {
        pids.iter().filter(|one| processes::runs(**one)).count() == 2
    })
    .await;
    assert!(processes::runs(pid));
    driver.does("process.stop", json!({"process": id})).await;
    assert!(!pids.iter().any(|one| processes::runs(*one)));
    let looked = driver.does("process.look", json!({"process": id})).await;
    assert_eq!(looked["running"], false);
    assert_eq!(looked["tree"], json!([]));
    driver.ends().await;
}

/// What a program is started with: its directory, the variables set and unset, those of its
/// account and none another way in names, and the sign-in of the account at the user's place.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_is_started_as_it_is_asked_and_as_its_account_has_it() {
    let driver = Driver::new().await;
    let work = driver.home.dir("work");
    let mut asked = driver.shell("pwd; echo $ONE-${TWO-none}-${HMZ_CALLBACK:+marked}; cat");
    asked["cwd"] = work.clone().into();
    asked["env"] = json!({"ONE": "1", "TWO": "2"});
    asked["unset"] = json!(["TWO"]);
    asked["stdin"] = STANDARD.encode("typed\n").into();
    let said = driver.does("process.run", asked.clone()).await;
    assert_eq!(
        decoded(&said["out"]),
        format!("{work}\n1-none-marked\ntyped\n")
    );

    asked["cwd"] = "/nonexistent".into();
    let refused = driver.asks("process.run", asked).await.unwrap_err();
    assert!(refused.starts_with("HarnessUnrecoverable"), "{refused}");

    // The account's own words come after those of the program.
    let does = "echo \"$1 $ACME_TOKEN ${CARGO_MANIFEST_DIR+hears}\"";
    let mut asked = driver.shell(does);
    asked["argv"].as_array_mut().unwrap().push("sh".into());
    asked["account"]["args"] = json!(["last"]);
    asked["account"]["env"]["ACME_TOKEN"] = "theirs".into();
    let said = driver.does("process.run", asked).await;
    assert_eq!(decoded(&said["out"]), "last theirs \n");
    let own = json!({"account": null, "argv": ["/bin/sh", "-c", does]});
    let said = driver.does("process.run", own).await;
    assert_eq!(decoded(&said["out"]), "  hears\n");

    // What is relative in its PATH is so to where it is started.
    crate::common::pythons::script(&Path::new(&work).join("bin/acme"), "echo here");
    let near = json!({
        "account": null, "argv": ["acme"], "cwd": work, "env": {"PATH": "bin:/usr/bin:/bin"},
    });
    let said = driver.does("process.run", near).await;
    assert_eq!(decoded(&said["out"]), "here\n");

    let missing = json!({"account": null, "argv": ["/nonexistent/program"]});
    let refused = driver.asks("process.run", missing).await.unwrap_err();
    assert!(refused.starts_with("HarnessNotInstalled"), "{refused}");
    driver.ends().await;
}

/// The sign-in of an account answers where a user's is, though this one has none; and what a
/// driver says is answered from elsewhere is, and is as it was.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread")]
async fn a_program_reads_the_sign_in_of_its_account() {
    let driver = Driver::new().await;
    let theirs = PathBuf::from(driver.home.dir("accounts/work"));
    fs::create_dir(theirs.join("home")).unwrap();
    fs::write(theirs.join("home/auth.json"), "the account's").unwrap();
    let (from, to) = (driver.writes("cache", "old"), theirs.join("cache"));
    fs::write(&to, "new").unwrap();
    let does = format!(
        "cat \"$HOME/.acme/auth.json\"; echo; cat '{}'",
        from.display()
    );
    let asked = json!({
        "account": {"cli": "acme", "name": "work", "directory": theirs},
        "argv": ["/bin/sh", "-c", does], "answered": [[from, to]],
    });
    let said = driver.does("process.run", asked).await;
    let whole = (decoded(&said["out"]), decoded(&said["err"]));
    assert_eq!(whole, ("the account's\nnew".into(), String::new()));
    assert_eq!(read(from), "old");
    driver.ends().await;
}

/// REQ-HRNDRV-053 (Reading a configuration): what is read, copied, left out and led on.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_053_a_home_stands_in_for_the_users() {
    let driver = Driver::new().await;
    let config = driver.writes("config.toml", "model = \"a\"\n");
    let mcp = driver.writes("mcp.json", "{}");
    driver.writes("state.db", "rows");
    let rules = driver.writes("rules/one", "be kind");
    let (home, said) = driver
        .opens(json!({
            "reads": ["config.toml", "absent.json"], "rewrites": ["mcp.json"],
            "without": ["*.db"],
        }))
        .await;
    assert_eq!(
        said["files"],
        json!({"config.toml": "model = \"a\"\n", "absent.json": null})
    );
    let at = said["at"].as_str().unwrap().to_owned();
    let does = "cd \"$ACME_HOME\"; pwd; cat config.toml mcp.json rules/one; echo; ls state.db \
                2>/dev/null; echo x > config.toml; echo y > mcp.json; echo z > rules/one";
    let out = driver.runs_in(&home, does).await;
    assert_eq!(out, format!("{at}\nmodel = \"a\"\n{{}}be kind\n"));
    driver.does("home.close", json!({"home": home})).await;
    assert!(!Path::new(&at).exists(), "{at} is left");
    // The copies were its own, and all else is the user's.
    assert_eq!(
        (read(config), read(mcp)),
        ("model = \"a\"\n".into(), "{}".into())
    );
    assert_eq!(read(rules), "z\n");
    driver.ends().await;
}

/// REQ-HRNDRV-054 (Tools written into a configuration): neither files, copies nor an own that is
/// not to go back change what the user has.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_054_the_users_home_is_as_it_was() {
    let driver = Driver::new().await;
    let users = [
        driver.writes("mcp.json", "mine"),
        driver.writes("agents/a.md", "a"),
        driver.writes("plugins/p", "p"),
        driver.writes("config.toml", "model"),
    ];
    let before = users.each_ref().map(read);
    let (home, _) = driver.opens(json!({})).await;
    let writes = json!({
        "home": home,
        "files": [{"path": "mcp.json", "text": "{\"tools\": 1}"}, {"path": "new", "text": "n"}],
        "copies": [{"path": "agents"}],
        "own": [{"path": "plugins", "back": false}],
    });
    driver.does("home.write", writes).await;
    let does = "cd \"$ACME_HOME\"; cat mcp.json new agents/a.md; for one in mcp.json new \
                config.toml agents/a.md agents/b.md plugins/q; do echo changed > $one; done";
    assert_eq!(driver.runs_in(&home, does).await, "{\"tools\": 1}na");
    driver.does("home.close", json!({"home": home})).await;
    assert_eq!(users.each_ref().map(read), before);
    for new in ["new", "agents/b.md", "plugins/q"] {
        assert!(!driver.user.join(new).exists(), "{new}");
    }
    driver.ends().await;
}

/// REQ-HRNDRV-055 (A conversation begun, Newer in the user's home).
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_055_what_a_home_brings_back_is_the_users() {
    let driver = Driver::new().await;
    let changed = driver.writes("v2/sessions/b.json", "b");
    let same = driver.writes("v2/sessions/c.json", "c");
    let (home, _) = driver.opens(json!({})).await;
    let own = json!({"home": home, "own": [{"path": "v2/sessions", "back": true}]});
    driver.does("home.write", own).await;
    let does = "cd \"$ACME_HOME/v2/sessions\"; echo new > a.json; echo theirs > b.json; \
                echo more >> c.json";
    driver.runs_in(&home, does).await;
    // After what the CLI wrote, on a clock that may be coarse.
    tokio::time::sleep(Duration::from_millis(1100)).await;
    fs::write(&changed, "mine since").unwrap();
    driver.does("home.close", json!({"home": home})).await;
    assert_eq!(read(driver.user.join("v2/sessions/a.json")), "new\n");
    assert_eq!(read(changed), "mine since");
    assert_eq!(read(same), "cmore\n");
    driver.ends().await;
}

/// A bare home holds nothing of the user's but what is put there, and its program is told where
/// the user's is.
#[tokio::test(flavor = "multi_thread")]
async fn a_bare_home_holds_only_what_is_put_there() {
    let driver = Driver::new().await;
    driver.writes("config.toml", "mine");
    let (home, said) = driver.opens(json!({"bare": true})).await;
    let writes = json!({"home": home, "files": [{"path": "tools", "text": "t"}]});
    driver.does("home.write", writes).await;
    let at = said["at"].as_str().unwrap();
    let does = format!("cd '{at}'; ls -A; cat tools; echo; cat \"$ACME_HOME/config.toml\"");
    assert_eq!(driver.runs_in(&home, &does).await, "tools\nt\nmine");
    driver.does("home.close", json!({"home": home})).await;
    driver.ends().await;
}

/// One beside something put in a directory the user has as well: that directory holds that alone,
/// and nothing of what is made there comes to the user but where the driver says so.
#[tokio::test(flavor = "multi_thread")]
async fn a_bare_home_holds_nothing_of_the_users_beneath_either() {
    let driver = Driver::new().await;
    let skill = driver.writes("skills/a/SKILL.md", "a");
    driver.writes("sessions/old", "old");
    driver.writes("plugins/p", "p");
    driver.writes("plugins/[q]", "q");
    let (home, said) = driver.opens(json!({"bare": true})).await;
    let writes = json!({
        "home": home, "files": [{"path": "skills/tool/SKILL.md", "text": "t"}],
        "own": [{"path": "sessions", "back": true}], "copies": [{"path": "plugins/p"}],
    });
    driver.does("home.write", writes).await;
    let at = said["at"].as_str().unwrap();
    let does = format!(
        "cd '{at}'; find . -type f -o -type l | sort; echo n > skills/new; echo n > sessions/new"
    );
    assert_eq!(
        driver.runs_in(&home, &does).await,
        "./plugins/p\n./skills/tool/SKILL.md\n"
    );
    driver.does("home.close", json!({"home": home})).await;
    assert_eq!(read(skill), "a");
    assert!(!driver.user.join("skills/new").exists());
    assert_eq!(read(driver.user.join("sessions/new")), "n\n");
    driver.ends().await;
}

/// REQ-HRNDRV-053: what `without` names is absent wherever its glob leads, whatever else is said of
/// what is beside it; what `less` leaves out of the files copied is the user's as before.
#[tokio::test(flavor = "multi_thread")]
async fn req_hrndrv_053_what_a_glob_leaves_out_is_left_out() {
    let driver = Driver::new().await;
    for name in [
        "agents/cache",
        "plugins/cache",
        "log1/secret",
        "logs/secret",
    ] {
        driver.writes(name, "x");
        driver.writes(&format!("{}/kept", name.split('/').next().unwrap()), "x");
    }
    driver.writes("one.json", "one");
    let auth = driver.writes("auth.json", "old");
    let without = json!({"without": ["*/cache", "log[0-9]/secret"]});
    let (home, _) = driver.opens(without).await;
    let writes = json!({
        "home": home, "own": [{"path": "plugins"}],
        "copies": [{"path": "agents"}, {"path": "*.json", "less": ["auth.json"]}],
    });
    driver.does("home.write", writes).await;
    let does = "cd \"$ACME_HOME\"; ls -d */*; echo new > auth.json; echo new > one.json";
    assert_eq!(
        driver.runs_in(&home, does).await,
        "agents/kept\nlog1/kept\nlogs/kept\nlogs/secret\nplugins/kept\n"
    );
    driver.does("home.close", json!({"home": home})).await;
    assert_eq!(read(auth), "new\n");
    assert_eq!(read(driver.user.join("one.json")), "one");
    driver.ends().await;
}

/// A program whose home cannot be made never ran, which is not told as an end of its own.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_whose_home_cannot_be_made_was_not_started() {
    let driver = Driver::new().await;
    driver.writes("plugins", "no directory");
    let (home, _) = driver.opens(json!({})).await;
    let own = json!({"home": home, "own": [{"path": "plugins"}]});
    driver.does("home.write", own).await;
    for method in ["process.start", "process.run"] {
        let mut params = driver.shell("echo ran");
        params["home"] = home.clone();
        let refused = driver.asks(method, params).await.unwrap_err();
        assert!(refused.starts_with("HarnessUnrecoverable"), "{refused}");
        assert!(refused.contains("plugins"), "{refused}");
    }
    assert!(driver.told.lock().unwrap().exited.is_empty());
    // It is what is said of it still, for none was started there.
    fs::remove_file(driver.user.join("plugins")).unwrap();
    let files = json!([{"path": "said.txt", "text": "said"}]);
    let writes = json!({"home": home, "files": files});
    driver.does("home.write", writes.clone()).await;
    let said = driver.runs_in(&home, "cat \"$ACME_HOME/said.txt\"").await;
    assert_eq!(said, "said");
    let refused = driver.asks("home.write", writes).await.unwrap_err();
    assert!(refused.starts_with("Conflict"), "{refused}");
    driver.does("home.close", json!({"home": home})).await;
    driver.ends().await;
}

/// What a home is asked to answer of its files is as much in all as one of them may be, each
/// counted once.
#[tokio::test(flavor = "multi_thread")]
async fn a_home_answers_so_much_of_its_files_in_all() {
    let driver = Driver::new().await;
    for name in ["one.log", "other.log"] {
        driver.writes(name, &"x".repeat(40 << 20));
    }
    let both = json!({"account": driver.account(), "reads": ["one.log", "other.log"]});
    let refused = driver.asks("home.open", both).await.unwrap_err();
    assert!(refused.starts_with("TooLarge"), "{refused}");
    driver.opens(json!({"reads": ["one.log", "one.log"]})).await;
    driver.ends().await;
}

/// A path of `own` and of `copies` is a glob of `*` alone: any other is refused, and nothing of it
/// is done.
#[tokio::test(flavor = "multi_thread")]
async fn a_glob_of_a_home_is_of_stars_alone() {
    let driver = Driver::new().await;
    driver.writes("sessions/a", "a");
    let (home, _) = driver.opens(json!({})).await;
    for path in ["session?", "sessions/?", "[s]essions", "sessions/[a"] {
        for (key, one) in [
            ("own", json!({"path": path, "back": true})),
            ("copies", json!({"path": path})),
        ] {
            let params = json!({"home": home, "makes": ["made"], key: [one]});
            let refused = driver.asks("home.write", params).await.unwrap_err();
            assert!(refused.starts_with("InvalidParams"), "{path} {refused}");
        }
    }
    assert!(!driver.user.join("made").exists());
    let stars = json!({"home": home, "copies": [{"path": "sess*/*"}]});
    driver.does("home.write", stars).await;
    let does = "cat \"$ACME_HOME/sessions/a\"";
    assert_eq!(driver.runs_in(&home, does).await, "a");
    driver.does("home.close", json!({"home": home})).await;
    driver.ends().await;
}

/// `makes` is made in the user's home, whichever that is.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_that_is_to_be_there_is_made_for_the_user() {
    let driver = Driver::new().await;
    let (home, _) = driver.opens(json!({})).await;
    let makes = json!({"home": home, "makes": ["deep/logs"]});
    driver.does("home.write", makes).await;
    assert!(driver.user.join("deep/logs").is_dir());
    let does = "echo 1 > \"$ACME_HOME/deep/logs/one\"";
    driver.runs_in(&home, does).await;
    assert_eq!(read(driver.user.join("deep/logs/one")), "1\n");
    driver.does("home.close", json!({"home": home})).await;
    driver.ends().await;
}

/// What names a session is refused, with nothing started: nothing here holds a program to the
/// permission of one yet.
#[tokio::test(flavor = "multi_thread")]
async fn nothing_is_started_for_a_session() {
    let driver = Driver::new().await;
    let ran = driver.root.join("ran");
    for (method, params) in [
        ("process.start", json!({"argv": ["/usr/bin/touch", ran]})),
        ("process.run", json!({"argv": ["/usr/bin/touch", ran]})),
        ("home.open", json!({})),
        ("work.read", json!({"path": "a"})),
    ] {
        let mut params = params;
        params["session_id"] = "s".into();
        let refused = driver.asks(method, params).await.unwrap_err();
        assert!(
            refused.starts_with("UnsupportedOperation"),
            "{method} {refused}"
        );
    }
    assert!(!ran.exists());
    assert_eq!(driver.home.pid(), None, "a controller was started");
    driver.ends().await;
}

/// A driver that dies takes all it had started with it, one that is in a session of its own and
/// ends for no signal but the last among them, and what its homes hold goes back.
#[tokio::test(flavor = "multi_thread")]
async fn nothing_is_left_of_a_driver_that_died() {
    let driver = Driver::new().await;
    let lasts = "trap \"\" TERM HUP; echo $$; while :; do sleep 0.05; done";
    let (first, _) = driver
        .starts(&format!("echo $$; {APART} sh -c '{lasts}' & {lasts}"))
        .await;
    let (home, said) = driver.opens(json!({})).await;
    let own = json!({"home": home, "own": [{"path": "sessions", "back": true}]});
    driver.does("home.write", own).await;
    let does = "echo kept > \"$ACME_HOME/sessions/a\"; echo $$; while :; do sleep 0.05; done";
    let mut second = driver.shell(does);
    second["home"] = home;
    let (second, _) = driver.started(second).await;
    let mut pids = driver.numbers(&first, 3).await;
    pids.extend(driver.numbers(&second, 1).await);
    assert!(pids.iter().all(|one| processes::runs(*one)), "{pids:?}");

    let relay: i32 = read(driver.root.join("pid")).parse().unwrap();
    // SAFETY: a plain system call, of a process this test started.
    assert_eq!(unsafe { libc::kill(relay, libc::SIGKILL) }, 0);
    let at = PathBuf::from(said["at"].as_str().unwrap());
    until("the end of all it started", || {
        !pids.iter().any(|one| processes::runs(*one)) && !at.exists()
    })
    .await;
    assert_eq!(read(driver.user.join("sessions/a")), "kept\n");
    driver.ends().await;
}
