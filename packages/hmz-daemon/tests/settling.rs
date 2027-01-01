//! Black-box tests of what a runner that dies leaves, over real runners killed with what they
//! hold going on.

mod common;

use std::collections::BTreeSet;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use hmz_daemon::epic::{self, Liveness, Making};
use hmz_daemon::places::Places;
use hmz_daemon::seam::record::{EpicBegins, Record, Records};
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double, flows, processes};

const DIED: &str = "the runner running this died\n";
/// What a driver prints once its runner is gone.
const LAST: &str = "the last word of a driver\n";

struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        // A conversation of its own titles a chat, whose session its driver would count as well.
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), "[chat]\ntitles = false\n").unwrap();
        let daemon = Some(env.spawn_foreground());
        Self { daemon, env }
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn workspace(&self) -> PathBuf {
        self.env.workspace.canonicalize().unwrap()
    }

    fn at(&self, slot: &str) -> Value {
        json!({"workspace": self.workspace(), "slot": slot})
    }

    fn places(&self) -> Places {
        let hmz = |at: &Path| at.join("hmz");
        Places {
            config: hmz(&self.env.config),
            data: hmz(&self.env.data),
            state: hmz(&self.env.state),
            cache: hmz(&self.env.data.with_file_name("cache")),
            machine: hmz(self.env.runtime()),
        }
    }

    /// The pids of the runners there are records of. One put under another name meanwhile may be
    /// found under neither, so they are looked for until twice the same are there.
    fn recorded(&self) -> Vec<i64> {
        let at = self.places().machine.join("hosts");
        let looks = || {
            let hosts = std::fs::read_dir(&at);
            let records = hosts.into_iter().flatten().flatten().map(|one| one.path());
            let records = records.filter(|one| one.extension().is_some_and(|kind| kind == "json"));
            records.collect::<BTreeSet<_>>()
        };
        let mut records = looks();
        let said: Vec<_> = loop {
            let said = records.iter().filter_map(|one| std::fs::read(one).ok());
            let said = said.collect();
            let again = looks();
            if again == records {
                break said;
            }
            records = again;
        };
        let said = said.into_iter();
        let said = said.filter_map(|one| serde_json::from_slice::<Value>(&one).ok());
        said.filter_map(|one| one["pid"].as_i64()).collect()
    }

    /// The hosts the daemon holds.
    fn held(&self) -> Vec<Value> {
        let said = self.client().does("hosts.list", json!({}));
        said["held"].as_array().unwrap().clone()
    }

    /// An epic a runner has going, its record as that runner writes it. It goes for as long as
    /// what is given back is held.
    fn epic(&self, pid: i64) -> Arc<dyn Record> {
        let begins = EpicBegins {
            flow: "f".into(),
            task: "do it".into(),
            workspace: self.workspace(),
            git_ref: "local:f".into(),
            params: json!({}),
            ..EpicBegins::default()
        };
        let epic = Making(self.places()).epic(begins).unwrap();
        let record = epic.path().join(epic::JOURNAL);
        let said = std::fs::read_to_string(&record).unwrap();
        let mut lines = said.lines();
        let mut began: Value = serde_json::from_str(lines.next().unwrap()).unwrap();
        began["pid"] = json!(pid);
        let rest: String = lines.map(|line| format!("{line}\n")).collect();
        std::fs::write(&record, format!("{began}\n{rest}")).unwrap();
        epic
    }

    /// How an epic ended, or "" where its record says no end.
    fn how(&self, epic: &Path) -> String {
        epic::read(epic).unwrap().unwrap().how
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        for pid in self.recorded() {
            kills(pid);
        }
        self.daemon.take();
    }
}

fn kills(pid: i64) {
    let _ = killpg(Pid::from_raw(pid as i32), Signal::SIGKILL);
}

fn waits(what: &str, mut until: impl FnMut() -> bool) {
    let over = Instant::now() + Duration::from_secs(20);
    while !until() {
        assert!(Instant::now() < over, "{what} did not come to be");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// How many times a record says it ended.
fn ends(record: &Path) -> usize {
    let events = epic::events(record);
    events.iter().filter(|one| one["event"] == "ended").count()
}

/// The next message of the one subscription a client has, of a type.
fn told(client: &mut RpcClient, kind: &str) -> Value {
    loop {
        let said = client.next().expect("more is told");
        if said["params"]["message"]["type"] == kind {
            return said["params"]["message"].clone();
        }
    }
}

/// REQ-DAEMON-026: a runner killed in the middle of a turn leaves its chat and its epic ended as
/// failed, each saying why in its log, once; whoever was attached is told, and its record goes
/// after.
#[test]
fn req_daemon_026_what_a_killed_runner_held_has_failed() {
    let home = Home::new();
    let mut client = home.client();
    client.does(
        "harnessdrivers.install",
        json!({"source": double("harness")}),
    );
    let given = json!({"workspace": home.workspace(), "agent": "double/m:high", "task": "wait"});
    let slot = client.does("chat.start", given)["slot"].clone();
    client.does("epic.attach", home.at(slot.as_str().unwrap()));
    told(&mut client, "event");
    let pid = home.recorded()[0];
    let chat = epic::chats(&home.places(), Some(&home.workspace())).remove(0);
    assert_eq!(epic::liveness(&chat), Liveness::Running);
    let epic = home.epic(pid);
    let at = epic.path().to_owned();
    drop(epic);

    let lingers = home.places().data.join("harnessdrivers/double/lingers");
    std::fs::write(&lingers, LAST).unwrap();
    kills(pid);
    let gone = json!({"type": "gone", "why": "the host went away"});
    assert_eq!(told(&mut client, "gone"), gone);
    waits("its record's removal", || home.recorded().is_empty());
    assert_eq!(home.how(&at), "failed");
    assert_eq!(epic::read_chat(&chat).unwrap().unwrap().how, "failed");
    let log = std::fs::read_to_string(at.join("host.log")).unwrap();
    assert_eq!(log, DIED);
    // Its driver outlives it, and what that prints is kept beside the chat still, after the line. It
    // has read what to print by the time it says that its input ended, with the chat's session open.
    let ended = lingers.with_file_name("ended");
    waits("the end of its driver's input", || {
        let ended = std::fs::read_to_string(&ended).unwrap_or_default();
        ended.lines().any(|open| open == "1")
    });
    std::fs::remove_file(&lingers).unwrap();
    let mut log = String::new();
    waits("its driver's last word", || {
        log = std::fs::read_to_string(chat.join("host.log")).unwrap();
        log.contains(LAST)
    });
    let said: Vec<_> = log.split(DIED).collect();
    assert!(said.len() == 2 && said[1].contains(LAST), "{log}");
    assert_eq!(ends(&at.join(epic::JOURNAL)), 1);
    assert_eq!(ends(&chat.join(epic::CHATTED)), 1);
}

/// REQ-DAEMON-026: what a runner killed while no daemon ran left is settled by the next, once;
/// a runner that goes on is let be, with what it holds.
#[test]
fn req_daemon_026_the_next_daemon_settles_what_died_meanwhile() {
    let mut home = Home::new();
    let mut client = home.client();
    let [died, goes] = ["", "exec:0a"].map(|slot| {
        let pid = client.does("hosts.open", home.at(slot))["pid"]
            .as_i64()
            .unwrap();
        (pid, home.epic(pid))
    });
    home.daemon.take();
    let at = died.1.path().to_owned();
    drop(died.1);
    // Nothing holds this one's either, and it is of a runner that is there all the same.
    let kept = goes.1.path().to_owned();
    drop(goes.1);
    kills(died.0);
    let pid = Pid::from_raw(died.0 as i32);
    waits("its end", || nix::sys::signal::kill(pid, None).is_err());
    assert_eq!(home.how(&at), "");

    for _ in 0..2 {
        home.daemon = Some(home.env.spawn_foreground());
        waits("its settling", || home.recorded() == [goes.0]);
        assert_eq!(home.how(&at), "failed");
        let log = std::fs::read_to_string(at.join("host.log")).unwrap();
        assert_eq!(log, DIED);
        assert_eq!(ends(&at.join(epic::JOURNAL)), 1);
        let mut client = home.client();
        waits("the other's dialling", || {
            client.does("hosts.list", json!({}))["held"][0]["pid"] == json!(goes.0)
        });
        assert_eq!(home.how(&kept), "");
        assert!(!kept.join("host.log").exists());
        home.daemon.take();
    }
}

/// Lets a record be written, or not.
fn may(record: &Path, mode: u32) {
    let mode = std::fs::Permissions::from_mode(mode);
    std::fs::set_permissions(record, mode).unwrap();
}

/// REQ-DAEMON-026: an epic whose end cannot be written keeps nobody out of its workspace: the
/// next runner starts there, and the epic is ended, once, when it can be.
#[test]
fn req_daemon_026_what_cannot_be_settled_is_tried_again() {
    let home = Home::new();
    let mut client = home.client();
    let mut opens = || {
        let said = client.does("hosts.open", home.at(""));
        said["pid"].as_i64().unwrap()
    };
    let pid = opens();
    let [stuck, free] = [home.epic(pid), home.epic(pid)].map(|one| one.path().to_owned());
    let record = stuck.join(epic::JOURNAL);
    may(&record, 0o400);
    kills(pid);
    waits("the other's end", || home.how(&free) == "failed");
    waits("its host's going", || home.held().is_empty());
    let next = opens();
    assert_ne!(next, pid);
    assert_eq!(home.how(&stuck), "");

    may(&record, 0o600);
    waits("its settling", || home.how(&stuck) == "failed");
    for one in [&stuck, &free] {
        waits("its line", || one.join("host.log").exists());
        assert_eq!(ends(&one.join(epic::JOURNAL)), 1);
        let log = std::fs::read_to_string(one.join("host.log")).unwrap();
        assert_eq!(log, DIED);
    }
    // The one that has the slot by now is let be.
    waits("its record's removal", || home.recorded() == [next]);
    assert_eq!(opens(), next);
}

/// What takes nothing that is written to it, as a file of a full disk.
#[cfg(target_os = "linux")]
fn full() -> std::fs::File {
    let full = std::fs::OpenOptions::new().write(true).open("/dev/full");
    full.unwrap()
}

/// A Mac has no such file, and refuses what is written to a pipe nobody reads.
#[cfg(target_os = "macos")]
fn full() -> std::os::fd::OwnedFd {
    nix::unistd::pipe().unwrap().1
}

/// REQ-DAEMON-026: a daemon whose log cannot be written, its disk being full, settles what died
/// and starts the next all the same.
#[test]
fn req_daemon_026_a_log_that_cannot_be_written_keeps_nobody_out() {
    let mut home = Home::new();
    home.daemon.take();
    home.daemon = Some(home.env.spawn_logging(home.env.cmd(), full().into()));
    let mut client = home.client();
    let mut opens = || {
        let said = client.does("hosts.open", home.at(""));
        said["pid"].as_i64().unwrap()
    };
    let pid = opens();
    let stuck = home.epic(pid).path().to_owned();
    may(&stuck.join(epic::JOURNAL), 0o400);
    kills(pid);
    waits("its host's going", || home.held().is_empty());
    assert_ne!(opens(), pid);
}

/// A runner that cannot hold its slot says why to whoever started it, though its
/// log cannot be written.
#[test]
fn a_runner_says_why_it_goes_with_no_log() {
    let home = Home::new();
    let said = home.client().does("hosts.open", home.at(""));
    // The descriptor it tells is one of its own, above the three every program has.
    let mut runner = std::process::Command::new("sh");
    let set = home.env.cmd();
    runner.envs(set.get_envs().filter_map(|(name, to)| Some((name, to?))));
    runner.args(["-c", r#"exec "$0" "$@" 3>&1"#, common::daemon_bin()]);
    runner.args(["runner", "--slot", "", "--ready-fd", "3", "--workspace"]);
    let ran = runner.arg(home.workspace()).stderr(full()).output();
    let ran = ran.unwrap();
    let why = String::from_utf8(ran.stdout).unwrap();
    let held = format!(" is held by pid {}\n", said["pid"]);
    assert!(why.ends_with(&held), "{why:?}");
    assert_eq!(ran.status.code(), Some(1));
}

/// REQ-DAEMON-026: an epic that could not be ended for as long as its daemon ran is ended by the
/// next, once, though another runner has the slot by then.
#[test]
fn req_daemon_026_the_next_daemon_settles_what_this_one_could_not() {
    let mut home = Home::new();
    let mut client = home.client();
    let mut opens = || {
        let said = client.does("hosts.open", home.at(""));
        said["pid"].as_i64().unwrap()
    };
    let pid = opens();
    let stuck = home.epic(pid).path().to_owned();
    let record = stuck.join(epic::JOURNAL);
    may(&record, 0o400);
    kills(pid);
    waits("its host's going", || home.held().is_empty());
    let next = opens();
    drop(client);
    home.daemon.take();
    may(&record, 0o600);
    assert_eq!(home.how(&stuck), "");

    for _ in 0..2 {
        home.daemon = Some(home.env.spawn_foreground());
        waits("its settling", || home.recorded() == [next]);
        assert_eq!(home.how(&stuck), "failed");
        assert_eq!(ends(&record), 1);
        let log = std::fs::read_to_string(stuck.join("host.log")).unwrap();
        assert_eq!(log, DIED);
        home.daemon.take();
    }
}

/// The sockets that flow workers call back on, by name.
fn sockets(home: &Home) -> Vec<String> {
    let all = std::fs::read_dir(home.places().machine).unwrap().flatten();
    let names = all.map(|one| one.file_name().into_string().unwrap());
    let mut names: Vec<_> = names
        .filter(|one| one.starts_with("flow-") && one.ends_with(".sock"))
        .collect();
    names.sort();
    names
}

/// A runner of a slot with an epic of a task going, and the worker that runs in.
fn flowing(home: &Home, slot: &str, task: &str) -> (i64, i32) {
    let others = flows::workers(&home.env);
    let mut client = home.client();
    let pid = client.does("hosts.open", home.at(slot))["pid"].as_i64();
    let sub = client.does("epic.attach", home.at(slot))["sub"].clone();
    let _ = std::fs::remove_file(home.env.workspace.join("tasked/waiting"));
    let given = flows::tasked(&home.env, &sub, task);
    // Its CLI is started, whatever this machine can put a fence up with.
    let at = home.env.workspace.join("tasked/spec.json");
    let mut spec: Value = serde_json::from_slice(&std::fs::read(&at).unwrap()).unwrap();
    spec["agents"][0]["permission"] =
        json!({"preset": "danger-full-access", "network": true, "granular": []});
    std::fs::write(at, spec.to_string()).unwrap();
    client.does("epic.start", given);
    if task == "wait" {
        flows::waits(&home.env);
    }
    (pid.unwrap(), flows::worker(&home.env, &others))
}

/// The epics there are.
fn epics(home: &Home) -> Vec<PathBuf> {
    let all = std::fs::read_dir(home.places().data.join("epics")).unwrap();
    let all = all
        .flatten()
        .flat_map(|one| std::fs::read_dir(one.path()).unwrap());
    let all = all.map(|one| one.unwrap().path());
    all.filter(|one| one.join(epic::JOURNAL).exists()).collect()
}

/// The `sleep` of so long, wherever that program is.
fn sleeping(long: &str) -> Option<i32> {
    let said = std::process::Command::new("ps")
        .args(["-eo", "pid=,args="])
        .output();
    let said = String::from_utf8_lossy(&said.unwrap().stdout).into_owned();
    let mut all = said.lines().filter_map(|line| line.trim().split_once(' '));
    let called = format!("sleep {long}");
    let is_it = |args: &str| args.rsplit('/').next() == Some(called.as_str());
    let (pid, _) = all.find(|(_, args)| is_it(args.trim()))?;
    pid.parse().ok()
}

/// What started a process.
fn starter(pid: i32) -> Pid {
    let asked = ["-o", "ppid=", "-p", &pid.to_string()];
    let said = std::process::Command::new("ps").args(asked).output();
    let said = String::from_utf8(said.unwrap().stdout).unwrap();
    let above = said.trim().parse().unwrap();
    assert!(above > 1, "{pid} is nobody's");
    Pid::from_raw(above)
}

/// REQ-DAEMON-026 (What a killed runner had started): its flow worker, which is not of its process
/// group, is gone by the time its epic is listed as ended, with what that started; and so is the CLI
/// of a turn, which is waited for however it is ended, though 10 seconds at most.
#[test]
fn req_daemon_026_what_a_killed_runner_had_started_goes_first() {
    for goes in [true, false] {
        let home = Home::new();
        // No other process is called so.
        let long = format!("60.{}{}", std::process::id(), u8::from(goes));
        let does = json!([
            {"owner": "process.start", "params": {"argv": ["sleep", long]}},
            {"wait": true},
        ]);
        let (dies, worker) = flowing(&home, "", &format!("do {does}"));
        waits("its CLI", || sleeping(&long).is_some());
        let cli = sleeping(&long).unwrap();
        // What its runner has it started by would end it at once. Held, that leaves it running.
        let starter = starter(cli);
        nix::sys::signal::kill(starter, Signal::SIGSTOP).unwrap();
        let epics = epics(&home);
        let [epic] = &epics[..] else {
            panic!("one epic is there: {epics:?}")
        };
        let killed = Instant::now();
        // Not its process group, of which nothing else is to be.
        nix::sys::signal::kill(Pid::from_raw(dies as i32), Signal::SIGKILL).unwrap();
        waits("the end of its worker", || !processes::runs(worker));
        if goes {
            std::thread::sleep(Duration::from_secs(2));
            assert_eq!(home.how(epic), "", "its CLI is there still");
            nix::sys::signal::kill(starter, Signal::SIGCONT).unwrap();
        }
        waits("its settling", || home.how(epic) == "failed");
        let took = killed.elapsed();
        assert!(goes == (took < Duration::from_secs(10)), "{goes}: {took:?}");
        waits("its record's removal", || home.recorded().is_empty());
        let _ = nix::sys::signal::kill(starter, Signal::SIGCONT);
        waits("the end of its CLI", || !processes::runs(cli));
    }
}

/// REQ-DAEMON-026: the next daemon waits for what is there of it in
/// the same way.
#[test]
fn req_daemon_026_the_next_daemon_waits_for_what_a_killed_runner_had_started() {
    let mut home = Home::new();
    let (dies, worker) = flowing(&home, "", "wait");
    let epics = epics(&home);
    home.daemon.take();
    kills(dies);
    waits("the end of its worker", || !processes::runs(worker));
    assert_eq!(home.how(&epics[0]), "");
    home.daemon = Some(home.env.spawn_foreground());
    waits("its settling", || home.how(&epics[0]) == "failed");
    waits("its record's removal", || home.recorded().is_empty());
}

/// Leaves a socket as a runner of an earlier release, whose workers called it on sockets of its own,
/// leaves one as it dies. Answers its name, which ends as that is told to.
fn planted(home: &Home, runner: i64, ends: char) -> String {
    let hosts = std::fs::read_dir(home.places().machine.join("hosts")).unwrap();
    let its = hosts.map(|one| one.unwrap().path()).find(|one| {
        let said = std::fs::read(one).unwrap_or_default();
        let said: Value = serde_json::from_slice(&said).unwrap_or_default();
        said["pid"] == json!(runner)
    });
    let its = its.expect("it has a record");
    let key = its.file_stem().unwrap().to_str().unwrap();
    let name = format!("flow-{}abc{ends}.sock", &key[..8]);
    drop(std::os::unix::net::UnixListener::bind(home.places().machine.join(&name)).unwrap());
    name
}

/// REQ-DAEMON-026: a runner has no socket of its own. Those that one of an earlier release left go
/// as it is settled, and no other file of their directory does: not the socket of a runner that goes on, nor one nobody is known to have
/// made, nor what is no socket though it has a name like the killed runner's.
#[test]
fn req_daemon_026_a_killed_runner_leaves_no_socket() {
    let home = Home::new();
    let machine = home.places().machine;
    let (dies, _) = flowing(&home, "", "wait");
    let (goes, _) = flowing(&home, "exec:0a", "wait");
    // That of whoever was asked what the flow declares goes by itself.
    waits("no socket", || sockets(&home).is_empty());
    let its = planted(&home, dies, '0');
    let others = planted(&home, goes, '0');
    let like = |last: &str| its.replace("abc0", &format!("abc{last}"));
    let [file, link, dir] = ["1", "2", "3"].map(like);
    let nobodys = "flow-0123456789ab.sock".to_owned();
    std::fs::write(machine.join(&file), "").unwrap();
    std::os::unix::fs::symlink(machine.join(&nobodys), machine.join(&link)).unwrap();
    std::fs::create_dir(machine.join(&dir)).unwrap();
    drop(std::os::unix::net::UnixListener::bind(machine.join(&nobodys)).unwrap());

    kills(dies);
    waits("its record's removal", || home.recorded() == [goes]);
    let mut left = vec![others, file, link, dir, nobodys];
    left.sort();
    assert_eq!(sockets(&home), left);
}

/// REQ-DAEMON-026: the next daemon takes away the sockets of a runner of an earlier release killed
/// while none ran, and that of such a daemon. This one has none as it asks what a flow declares, and
/// what it asked is ended with it.
#[test]
fn req_daemon_026_the_next_daemon_takes_away_the_sockets_left() {
    let mut home = Home::new();
    let (dies, _) = flowing(&home, "", "wait");
    let (goes, _) = flowing(&home, "exec:0a", "wait");
    waits("no socket", || sockets(&home).is_empty());
    let (its, others) = (planted(&home, dies, '0'), planted(&home, goes, '0'));
    std::fs::write(home.env.workspace.join("tasked/hangs"), "").unwrap();
    let workers = || std::fs::read_to_string(home.env.workspace.join("tasked/workers")).unwrap();
    let before = workers();
    let asked = json!({"workspace": home.workspace(), "flow": "./tasked"});
    let asked = json!({"jsonrpc": "2.0", "id": 9, "method": "flows.check", "params": asked});
    let mut asks = home.client();
    asks.send_raw(&asked.to_string());
    waits("the daemon's own", || workers().len() > before.len());
    let hangs = workers().lines().last().unwrap().parse().unwrap();
    assert_eq!(sockets(&home).len(), 2, "it has none itself");
    let of_a_daemon = home.places().machine.join("flow-daemon0a1b2c.sock");
    drop(std::os::unix::net::UnixListener::bind(&of_a_daemon).unwrap());
    home.daemon.as_mut().unwrap().kill();
    home.daemon.take();
    waits("the end of what it asked", || !processes::runs(hangs));
    kills(dies);
    let pid = Pid::from_raw(dies as i32);
    waits("its end", || nix::sys::signal::kill(pid, None).is_err());
    assert!(sockets(&home).contains(&its));

    home.daemon = Some(home.env.spawn_foreground());
    waits("its settling", || home.recorded() == [goes]);
    waits("the sockets' going", || sockets(&home) == [others.clone()]);
}
