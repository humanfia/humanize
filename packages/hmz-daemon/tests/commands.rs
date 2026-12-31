//! Black-box tests of what `hmz-daemon` does beside being the daemon: `status`, `stop` and `serve`.
//! Derived from `protocol/daemon/{hmz-daemon.1.scd,behavior.md,effects.yaml}`.

mod common;

use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Output, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{leaves, tasked, waits};
use common::processes;
use common::pythons::{copied, script};
use common::{IsolatedEnv, RpcClient};

fn eventually(what: &str, seconds: u64, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(seconds);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn asks(env: &IsolatedEnv, args: &[&str]) -> Output {
    env.cmd().args(args).output().unwrap()
}

fn code(said: &Output) -> Option<i32> {
    said.status.code()
}

fn out(said: &Output) -> String {
    String::from_utf8(said.stdout.clone()).unwrap()
}

fn err(said: &Output) -> String {
    String::from_utf8(said.stderr.clone()).unwrap()
}

/// The one JSON document a command wrote, and nothing on standard error.
fn json_of(said: &Output) -> Value {
    assert_eq!(err(said), "");
    serde_json::from_slice(&said.stdout).unwrap()
}

/// The code of the refusal a command wrote as JSON, which says why.
fn refusal(said: &Output) -> i64 {
    let said = json_of(said);
    let whole = said.as_object().unwrap();
    assert_eq!(whole.len(), 1, "{said}");
    let error = said["error"].as_object().unwrap();
    assert_eq!(error.len(), 2, "{said}");
    assert_ne!(error["message"].as_str().unwrap(), "");
    error["code"].as_i64().unwrap()
}

fn local(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn signals(pid: i64, how: i32) {
    // SAFETY: a plain system call; the pid is of a process this test had started.
    assert_eq!(unsafe { libc::kill(pid as i32, how) }, 0);
}

fn runs(pid: i64) -> bool {
    processes::runs(pid as i32)
}

/// Whom the record of a home names; 0 where there is none.
fn recorded(env: &IsolatedEnv) -> i64 {
    let record = fs::read_to_string(env.daemon_json()).unwrap_or_default();
    let record: Value = serde_json::from_str(&record).unwrap_or_default();
    record["pid"].as_i64().unwrap_or(0)
}

/// The machine directory of a home, as a daemon makes it.
fn machine(env: &IsolatedEnv) -> PathBuf {
    let at = env.runtime().join("hmz");
    fs::create_dir_all(&at).unwrap();
    fs::set_permissions(&at, fs::Permissions::from_mode(0o700)).unwrap();
    at
}

fn records(env: &IsolatedEnv, pid: u32) {
    let record = json!({
        "pid": pid, "started": "2026-01-02T03:04:05Z", "kind": "daemon", "protocol": "4.16.0",
    });
    fs::write(machine(env).join("daemon.json"), record.to_string()).unwrap();
}

/// A daemon with an epic going, and with a host beside it that does nothing. Answers the pid of the
/// runner of that epic.
fn going(env: &IsolatedEnv) -> i64 {
    let mut client = local(env);
    let workspace = env.workspace.to_string_lossy().into_owned();
    client.does("hosts.open", json!({"workspace": workspace}));
    let held = client.does("hosts.list", json!({}));
    let runner = held["held"][0]["pid"].as_i64().unwrap();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    client.does("epic.start", tasked(env, &sub, "wait"));
    waits(env);
    runner
}

// ---- status

/// REQ-DAEMON-078 (One runs): its pid, its version, its sockets, and how many runners it has, of
/// which how many have something going.
#[test]
fn req_daemon_078_one_runs() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    going(&env);
    let beside = env.tmp.path().join("beside");
    fs::create_dir(&beside).unwrap();
    let beside = json!({"workspace": beside.to_string_lossy()});
    local(&env).does("hosts.open", beside.clone());

    let said = asks(&env, &["status", "--json"]);
    assert_eq!(code(&said), Some(0));
    let whole = json!({
        "running": true, "pid": daemon.0.id(), "socket": env.sock(), "ingress": env.ingress_sock(),
        "version": env!("CARGO_PKG_VERSION"), "runners": 2, "active": 1,
    });
    assert_eq!(json_of(&said), whole);

    let said = asks(&env, &["status"]);
    assert_eq!((code(&said), err(&said)), (Some(0), String::new()));
    let said = out(&said);
    for one in [
        format!("pid {}", daemon.0.id()),
        env.sock().display().to_string(),
        env.ingress_sock().display().to_string(),
        env!("CARGO_PKG_VERSION").to_owned(),
        "2 (1 active)".to_owned(),
    ] {
        assert!(said.contains(&one), "{one}: {said}");
    }
    let mut client = local(&env);
    client.does("hosts.stop", beside);
    leaves(&env, &mut client);
}

/// REQ-DAEMON-078 (None runs): it is said, none is started, and nothing is made.
#[test]
fn req_daemon_078_none_runs() {
    let env = IsolatedEnv::new();
    let none = json!({
        "running": false, "pid": null, "socket": env.sock(), "ingress": env.ingress_sock(),
        "version": null, "runners": null, "active": null,
    });
    let said = asks(&env, &["status", "--json"]);
    assert_eq!((code(&said), json_of(&said)), (Some(3), none.clone()));
    let said = asks(&env, &["status"]);
    assert_eq!((code(&said), err(&said)), (Some(3), String::new()));
    assert!(out(&said).starts_with("not running"), "{}", out(&said));
    assert_eq!(fs::read_dir(env.runtime()).unwrap().count(), 0);

    // Nor does one that was killed, whose files are there still.
    let mut daemon = env.spawn_foreground();
    eventually("it says it runs", 10, || env.is_up());
    daemon.kill();
    assert!(env.sock().exists() && env.daemon_json().exists());
    let said = asks(&env, &["status", "--json"]);
    assert_eq!((code(&said), json_of(&said)), (Some(3), none));
}

/// Answers each connection to the socket of a home by what is said to each line of it: nothing
/// where that is None, and the end of the connection where it is empty.
fn answers(env: &IsolatedEnv, says: impl Fn(&Value) -> Option<String> + Send + 'static) {
    records(env, std::process::id());
    let listener = UnixListener::bind(env.sock()).unwrap();
    std::thread::spawn(move || {
        for one in listener.incoming() {
            let one = one.unwrap();
            let mut writes = one.try_clone().unwrap();
            for line in BufReader::new(one).lines().map_while(Result::ok) {
                match says(&serde_json::from_str(&line).unwrap()).as_deref() {
                    None => {}
                    Some("") => break,
                    Some(said) => writes.write_all(said.as_bytes()).unwrap(),
                }
            }
        }
    });
}

/// REQ-DAEMON-078 (One that does not answer).
#[test]
fn req_daemon_078_one_that_does_not_answer() {
    let env = IsolatedEnv::new();
    answers(&env, |_| None);
    let since = Instant::now();
    let said = asks(&env, &["status"]);
    assert!(since.elapsed() < Duration::from_secs(11));
    assert_eq!((code(&said), out(&said)), (Some(3), String::new()));
    assert!(err(&said).contains("did not answer"), "{}", err(&said));
    let said = asks(&env, &["status", "--json"]);
    assert_eq!((code(&said), refusal(&said)), (Some(3), 504));
}

/// REQ-DAEMON-078, hmz-daemon(1), *status*: one of another protocol does not say more than that it
/// runs; one that ends the session was not reached; and what it refuses is said with its code.
#[test]
fn req_daemon_078_one_that_says_less() {
    let refuses = |ask: &Value, code: i64| {
        let error = json!({"code": code, "message": "not this one", "data": {"protocol": "9.0.0"}});
        format!(
            "{}\n",
            json!({"jsonrpc": "2.0", "id": ask["id"], "error": error})
        )
    };
    let env = IsolatedEnv::new();
    answers(&env, move |ask| Some(refuses(ask, 426)));
    let said = asks(&env, &["status", "--json"]);
    let whole = json!({
        "running": true, "pid": std::process::id(), "socket": env.sock(),
        "ingress": env.ingress_sock(), "version": null, "runners": null, "active": null,
    });
    assert_eq!((code(&said), json_of(&said)), (Some(0), whole));
    let said = asks(&env, &["status"]);
    assert_eq!((code(&said), err(&said)), (Some(0), String::new()));

    for (method, said, status, number) in [
        ("session.hello", "", 3, 503),
        ("hosts.list", "", 3, 503),
        ("hosts.running", "refused", 1, 403),
    ] {
        let env = IsolatedEnv::new();
        answers(&env, move |ask| {
            if ask["method"] == method {
                let refused = refuses(ask, number);
                return Some(if said.is_empty() {
                    String::new()
                } else {
                    refused
                });
            }
            let result = json!({
                "protocol": "4.16.0", "version": "9.9", "held": [], "running": [],
            });
            let told = json!({"jsonrpc": "2.0", "method": "notice", "params": {}});
            let answer = json!({"jsonrpc": "2.0", "id": ask["id"], "result": result});
            Some(format!("{told}\n{answer}\n"))
        });
        let said = asks(&env, &["status", "--json"]);
        assert_eq!(
            (code(&said), refusal(&said)),
            (Some(status), number),
            "{method}"
        );
        let said = asks(&env, &["status"]);
        assert_eq!((code(&said), out(&said)), (Some(status), String::new()));
        assert!(
            err(&said).starts_with("hmz-daemon status: "),
            "{}",
            err(&said)
        );
    }
}

/// REQ-DAEMON-015, hmz-daemon(1), EXIT STATUS: a machine directory somebody else could have put
/// there is not looked into, and nothing in it is told to end.
#[test]
fn req_daemon_015_a_directory_others_can_write_is_not_asked() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let at = env.runtime().join("hmz");
    fs::set_permissions(&at, fs::Permissions::from_mode(0o777)).unwrap();
    for one in ["status", "stop"] {
        let said = asks(&env, &[one, "--json"]);
        assert_eq!((code(&said), refusal(&said)), (Some(3), 503), "{one}");
        let said = asks(&env, &[one]);
        assert_eq!((code(&said), out(&said)), (Some(3), String::new()));
        assert!(err(&said).contains("only this user can write"), "{one}");
    }
    // `serve` starts nothing there.
    let said = asks(&env, &["serve"]);
    assert_eq!(code(&said), Some(1));
    assert!(err(&said).contains("only this user can write"));
    fs::set_permissions(&at, fs::Permissions::from_mode(0o700)).unwrap();
    local(&env).does("hosts.list", json!({}));
}

// ---- stop

/// REQ-DAEMON-079 (One with a runner): the daemon is gone, and the epic goes on.
#[test]
fn req_daemon_079_one_with_a_runner() {
    for as_json in [false, true] {
        let env = IsolatedEnv::new();
        let mut daemon = env.spawn_foreground();
        let pid = daemon.0.id();
        let runner = going(&env);
        let args: &[&str] = if as_json {
            &["stop", "--json"]
        } else {
            &["stop"]
        };
        let said = asks(&env, args);
        assert_eq!(code(&said), Some(0), "{}", err(&said));
        assert!(UnixStream::connect(env.sock()).is_err());
        if as_json {
            assert_eq!(json_of(&said), json!({"stopped": true, "pid": pid}));
        } else {
            assert_eq!(out(&said), format!("stopped hmz-daemon (pid {pid})\n"));
        }
        assert_eq!(daemon.ends().code(), Some(0));
        assert!(runs(runner), "the runner went with it");

        // The next one has the epic going.
        let _next = env.spawn_foreground();
        let mut client = local(&env);
        eventually("the epic is going", 30, || {
            let running = client.does("hosts.running", json!({}));
            running["running"][0]["state"] == "running"
        });
        leaves(&env, &mut client);
    }
}

/// REQ-DAEMON-079 (None runs), also where one was killed, whose number is another's by now.
#[test]
fn req_daemon_079_none_runs() {
    let env = IsolatedEnv::new();
    let mut others = Command::new("sleep").arg("600").spawn().unwrap();
    for left in [false, true] {
        if left {
            records(&env, others.id());
            drop(UnixListener::bind(env.sock()).unwrap());
        }
        let said = asks(&env, &["stop"]);
        assert_eq!((code(&said), out(&said)), (Some(1), String::new()));
        assert!(
            err(&said).starts_with("hmz-daemon stop: "),
            "{}",
            err(&said)
        );
        let said = asks(&env, &["stop", "--json"]);
        assert_eq!((code(&said), refusal(&said)), (Some(1), 0));
    }
    assert!(
        others.try_wait().unwrap().is_none(),
        "another was told to end"
    );
    others.kill().unwrap();
    others.wait().unwrap();
}

/// REQ-DAEMON-079 (One that does not stop): it is waited for 5 seconds, and told to end once.
#[test]
fn req_daemon_079_one_that_does_not_stop() {
    let env = IsolatedEnv::new();
    let (sock, told) = (
        machine(&env).join("daemon.sock"),
        env.tmp.path().join("told"),
    );
    let deaf = "import signal, socket, sys\n\
        def told(*_): open(sys.argv[2], 'a').write('told\\n')\n\
        signal.signal(signal.SIGTERM, told)\n\
        one = socket.socket(socket.AF_UNIX); one.bind(sys.argv[1]); one.listen(64)\n\
        print(flush=True)\n\
        while True: one.accept()\n";
    let mut deaf = Command::new("python3")
        .args(["-c", deaf])
        .args([&sock, &told])
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut listens = BufReader::new(deaf.stdout.take().unwrap());
    listens.read_line(&mut String::new()).unwrap();
    records(&env, deaf.id());
    let since = Instant::now();
    let said = asks(&env, &["stop"]);
    let since = since.elapsed();
    assert!((5..9).contains(&since.as_secs()), "{since:?}");
    assert_eq!((code(&said), out(&said)), (Some(3), String::new()));
    assert!(err(&said).contains("did not stop"), "{}", err(&said));
    assert_eq!(fs::read_to_string(&told).unwrap(), "told\n");
    let said = asks(&env, &["stop", "--json"]);
    assert_eq!((code(&said), refusal(&said)), (Some(3), 504));
    deaf.kill().unwrap();
    deaf.wait().unwrap();
}

// ---- serve

/// `hmz-daemon serve`, with all it writes in files, ended with its home.
struct Serving {
    child: Child,
    at: PathBuf,
}

impl Serving {
    fn new(env: &IsolatedEnv, args: &[&str]) -> Self {
        Self::by(env, env.cmd(), args)
    }

    fn by(env: &IsolatedEnv, mut command: Command, args: &[&str]) -> Self {
        let at = tempfile::tempdir_in(env.tmp.path()).unwrap().keep();
        let file = |name: &str| fs::File::create(at.join(name)).unwrap();
        command.arg("serve").args(args).stdin(Stdio::null());
        let child = command.stdout(file("out")).stderr(file("err"));
        let child = child.spawn().unwrap();
        Self { child, at }
    }

    fn pid(&self) -> i64 {
        self.child.id().into()
    }

    fn out(&self) -> String {
        fs::read_to_string(self.at.join("out")).unwrap()
    }

    fn err(&self) -> String {
        fs::read_to_string(self.at.join("err")).unwrap()
    }

    fn is_there(&mut self) -> bool {
        self.child.try_wait().unwrap().is_none()
    }

    fn ends(&mut self) -> ExitStatus {
        let mut status = None;
        eventually("serve ends", 30, || {
            status = self.child.try_wait().unwrap();
            status.is_some()
        });
        status.unwrap()
    }

    /// Has it end as its user does.
    fn stops(mut self) {
        signals(self.pid(), libc::SIGTERM);
        assert_eq!(self.ends().code(), Some(0), "{}", self.err());
    }
}

impl Drop for Serving {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// Waits for a daemon other than `but` to be the one of a home, and answers its pid.
fn comes_up(env: &IsolatedEnv, but: i64) -> i64 {
    eventually("a daemon listens", 60, || {
        env.is_up() && recorded(env) != but
    });
    recorded(env)
}

/// Has the settings of a home hold these lines too.
fn sets(env: &IsolatedEnv, said: &str) {
    let was = fs::read_to_string(env.settings_toml()).unwrap();
    fs::write(env.settings_toml(), format!("{said}\n{was}")).unwrap();
}

/// A connector that writes down each start of it, a line of its pid and what it was given, and
/// then does as it is told.
struct Double(PathBuf);

impl Double {
    /// One that listens until it is told to end.
    const LISTENS: &str = "echo \"$1://of-the-double:7\"\n\
        trap 'echo ended >> \"$0.ended\"; exit 0' TERM\nwhile :; do sleep 0.05; done";

    fn new(at: PathBuf, does: &str) -> Self {
        script(&at, &format!("echo \"$$ $*\" >> \"$0.starts\"\n{does}"));
        Self(at)
    }

    /// The one the settings of a home name.
    fn named(env: &IsolatedEnv, does: &str) -> Self {
        let one = Self::new(env.tmp.path().join("own connector"), does);
        sets(env, &format!("connector = {:?}", one.0));
        one
    }

    fn beside(&self, what: &str) -> PathBuf {
        let mut at = self.0.clone().into_os_string();
        at.push(format!(".{what}"));
        at.into()
    }

    /// The pid of each start of it, and what it was given.
    fn starts(&self) -> Vec<(i64, String)> {
        let said = fs::read_to_string(self.beside("starts")).unwrap_or_default();
        let line = |one: &str| {
            let (pid, args) = one.split_once(' ').unwrap();
            (pid.parse().unwrap(), args.to_owned())
        };
        said.lines().map(line).collect()
    }

    fn comes_up(&self, times: usize) {
        eventually("the connectors start", 30, || self.starts().len() >= times);
    }

    fn given(&self) -> Vec<String> {
        let mut all: Vec<_> = self.starts().into_iter().map(|one| one.1).collect();
        all.sort();
        all
    }

    fn all_ended(&self) -> bool {
        self.starts().iter().all(|one| !runs(one.0))
    }
}

/// REQ-DAEMON-080 (A listener named on the command line, Stopping it): one connector for each
/// listener of `--listen` and of the settings, however often it is named; its route is said; and all
/// it started ends with it, but the runners.
#[test]
fn req_daemon_080_a_listener_named_on_the_command_line() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    sets(
        &env,
        "listen = [\"p2p\", \"tcp://127.0.0.1:7002\", \"p2p\", \"no listener\"]",
    );
    let one = "tcp://127.0.0.1:7001";
    let listen = [
        "--listen",
        one,
        "--listen",
        one,
        "--listen",
        "tcp://[::1]:0",
    ];
    let serving = Serving::new(&env, &listen);
    let daemon = comes_up(&env, 0);
    connector.comes_up(4);
    let given = [
        "p2p",
        "tcp 127.0.0.1:7001",
        "tcp 127.0.0.1:7002",
        "tcp [::1]:0",
    ];
    assert_eq!(connector.given(), given);
    let line = "hmz-daemon serve: listening on tcp://of-the-double:7\n";
    eventually("the routes are said", 10, || {
        serving.out().matches(line).count() == 3
    });
    assert!(
        serving
            .out()
            .contains("listening on p2p://of-the-double:7\n")
    );

    let runner = going(&env);
    serving.stops();
    assert!(!runs(daemon) && connector.all_ended());
    assert_eq!(connector.starts().len(), 4);
    assert!(runs(runner), "the runner went with it");
    assert!(!env.sock().exists() && !env.daemon_json().exists());
}

/// REQ-DAEMON-080 (A daemon that runs already): no second one is started while the first runs, and
/// one is once it has ended, whether it was told to or killed.
#[test]
fn req_daemon_080_a_daemon_that_runs_already() {
    for (how, quiet) in [(libc::SIGTERM, false), (libc::SIGKILL, true)] {
        let env = IsolatedEnv::new();
        let connector = Double::named(&env, Double::LISTENS);
        let mut theirs = env.spawn_foreground();
        let first = i64::from(theirs.0.id());
        // It listens a moment before it writes down that it does, and one that serves meanwhile
        // takes it for none, and starts one that says why it ends.
        eventually("it is recorded", 30, || recorded(&env) == first);
        let listen = ["--listen", "p2p", "-q"];
        let mut serving = Serving::new(&env, &listen[..if quiet { 3 } else { 2 }]);
        connector.comes_up(1);
        std::thread::sleep(Duration::from_secs(2));
        assert!(serving.is_there());
        assert_eq!(recorded(&env), first);

        signals(first, how);
        theirs.0.wait().unwrap();
        let second = comes_up(&env, first);
        assert!(serving.is_there());
        assert_eq!(connector.starts().len(), 1, "its connector goes on");
        let said = serving.err();
        assert_eq!(said.contains(&first.to_string()), !quiet, "{said}");
        // Which is its own.
        serving.stops();
        assert!(!runs(second));
    }
}

/// REQ-DAEMON-080: of two that see one daemon end, one starts the next, and the other goes on
/// beside it.
#[test]
fn req_daemon_080_two_beside_one_daemon() {
    let env = IsolatedEnv::new();
    let mut theirs = env.spawn_foreground();
    let first = i64::from(theirs.0.id());
    let mut both = [Serving::new(&env, &[]), Serving::new(&env, &[])];
    std::thread::sleep(Duration::from_secs(1));
    signals(first, libc::SIGTERM);
    theirs.0.wait().unwrap();
    let next = comes_up(&env, first);
    std::thread::sleep(Duration::from_secs(7));
    assert!(both.iter_mut().all(Serving::is_there));
    assert_eq!(recorded(&env), next);
}

/// REQ-DAEMON-080 (A connector that exits): again after 1 second, and then after twice as long each
/// time; which `-q` does not say.
#[test]
fn req_daemon_080_a_connector_that_exits() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, "exit 3");
    let serving = Serving::new(&env, &["--listen", "p2p"]);
    let mut at = Vec::new();
    for times in 1..=4 {
        connector.comes_up(times);
        at.push(Instant::now());
    }
    for (gap, least) in at.windows(2).zip([1.0, 2.0, 4.0]) {
        let gap = (gap[1] - gap[0]).as_secs_f64();
        assert!(
            (least - 0.1..least + 0.9).contains(&gap),
            "{gap} of {least}"
        );
    }
    eventually("each is said", 5, || {
        serving.err().matches("p2p").count() == 4
    });
    serving.stops();

    let quiet = Serving::new(&env, &["--listen", "p2p", "-q"]);
    connector.comes_up(6);
    assert_eq!(quiet.err(), "");
    quiet.stops();
}

/// REQ-DAEMON-080, openrpc.json, `settings.set`: listeners are opened and closed as the setting
/// `listen` changes, but for those of the command line.
#[test]
fn req_daemon_080_the_listeners_of_the_settings_change() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let serving = Serving::new(&env, &["--listen", "p2p"]);
    comes_up(&env, 0);
    connector.comes_up(1);
    let mut client = local(&env);
    let mut sets = |listen: Value| {
        client.does("settings.set", json!({"listen": listen}));
    };
    sets(json!([
        "p2p",
        "tcp://127.0.0.1:7001",
        "tcp://127.0.0.1:7002"
    ]));
    connector.comes_up(3);
    sets(json!(["tcp://127.0.0.1:7002"]));
    let of = |spec: &str| {
        let mut all = connector.starts().into_iter();
        all.find(|one| one.1 == spec).unwrap().0
    };
    let closed = of("tcp 127.0.0.1:7001");
    eventually("it is closed", 10, || !runs(closed));
    // Nor does one that somebody is still writing.
    let whole = fs::read_to_string(env.settings_toml()).unwrap();
    fs::write(env.settings_toml(), "listen = [").unwrap();
    std::thread::sleep(Duration::from_secs(2));
    fs::write(env.settings_toml(), whole).unwrap();
    std::thread::sleep(Duration::from_secs(2));
    assert!(runs(of("p2p")) && runs(of("tcp 127.0.0.1:7002")));
    assert_eq!(connector.starts().len(), 3);
    serving.stops();
    assert!(connector.all_ended());
}

/// REQ-DAEMON-080: a connector whose program is not there as it is to be started again, as while it
/// is being replaced, ends neither the daemon nor another.
#[test]
fn req_daemon_080_a_connector_that_is_gone_for_a_while() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let mut serving = Serving::new(&env, &["--listen", "p2p"]);
    let daemon = comes_up(&env, 0);
    connector.comes_up(1);
    let aside = env.tmp.path().join("aside");
    fs::rename(&connector.0, &aside).unwrap();
    signals(connector.starts()[0].0, libc::SIGKILL);
    eventually("it is said", 10, || {
        serving.err().contains("cannot be started")
    });
    assert!(serving.is_there() && runs(daemon));
    fs::rename(&aside, &connector.0).unwrap();
    connector.comes_up(2);
    serving.stops();
}

/// REQ-DAEMON-080 (Its own daemon exits).
#[test]
fn req_daemon_080_its_own_daemon_exits() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let mut serving = Serving::new(&env, &["--listen", "p2p"]);
    let daemon = comes_up(&env, 0);
    connector.comes_up(1);
    // Long enough for it to have been seen to be this machine's.
    std::thread::sleep(Duration::from_secs(1));
    signals(daemon, libc::SIGTERM);
    assert_eq!(serving.ends().code(), Some(1));
    assert!(connector.all_ended());
    assert!(connector.beside("ended").exists(), "it was not told to");
    assert!(serving.err().contains("the daemon"), "{}", serving.err());
}

/// hmz-daemon(1), *serve*, REQ-DAEMON-080: SIGHUP is ignored, by its connectors too, and SIGINT ends
/// it cleanly.
#[test]
fn req_daemon_080_a_hangup_is_ignored() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let mut serving = Serving::new(&env, &["--listen", "p2p"]);
    let daemon = comes_up(&env, 0);
    connector.comes_up(1);
    let own = connector.starts()[0].0;
    for pid in [serving.pid(), daemon, own] {
        signals(pid, libc::SIGHUP);
    }
    std::thread::sleep(Duration::from_millis(700));
    assert!(serving.is_there() && runs(daemon) && runs(own));
    assert_eq!(connector.starts().len(), 1);
    signals(serving.pid(), libc::SIGINT);
    assert_eq!(serving.ends().code(), Some(0));
    assert!(!runs(daemon) && connector.all_ended());
}

/// REQ-DAEMON-080, effects.yaml, `signal://SIGKILL`: what does not end within 5 seconds of being
/// told to is killed.
#[test]
fn req_daemon_080_one_that_does_not_end_is_killed() {
    let env = IsolatedEnv::new();
    let deaf = Double::named(&env, "trap '' TERM\nwhile :; do sleep 0.05; done");
    let mut serving = Serving::new(&env, &["--listen", "p2p"]);
    comes_up(&env, 0);
    deaf.comes_up(1);
    let since = Instant::now();
    signals(serving.pid(), libc::SIGTERM);
    assert_eq!(serving.ends().code(), Some(0));
    assert!((4..12).contains(&since.elapsed().as_secs()));
    assert!(deaf.all_ended());
}

/// hmz-daemon(1), *serve*, EXIT STATUS: one whose connector or daemon cannot be run says why, and
/// leaves nothing running.
#[test]
fn req_daemon_080_what_cannot_be_run_is_said() {
    let env = IsolatedEnv::new();
    let at = env.tmp.path().join("no program");
    fs::write(&at, "#!/of/no/machine\n").unwrap();
    sets(&env, &format!("connector = {at:?}"));
    for mode in [0o644, 0o755] {
        fs::set_permissions(&at, fs::Permissions::from_mode(mode)).unwrap();
        let mut serving = Serving::new(&env, &["--listen", "p2p", "-q"]);
        assert_eq!(serving.ends().code(), Some(1), "{mode:o}");
        assert!(
            serving.err().contains(at.to_str().unwrap()),
            "{}",
            serving.err()
        );
        assert!(!env.is_up());
    }

    // What holds the machine and is no daemon: `run` does not start beside it.
    let lock = fs::File::create(machine(&env).join("daemon.lock")).unwrap();
    // SAFETY: a plain system call on a descriptor open here.
    assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) }, 0);
    let mut serving = Serving::new(&env, &[]);
    assert_eq!(serving.ends().code(), Some(1));
}

/// hmz-daemon(1), *serve*: connectors keep its environment, whatever the login shell exports, and
/// `PATH` as every process has it.
#[test]
#[cfg(target_os = "linux")]
fn req_daemon_080_a_connector_has_the_environment_of_serve() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let shell = env.tmp.path().join("shell");
    script(&shell, "export FROM=profile\nexec /bin/sh -c \"$2\"");
    let mut command = env.cmd();
    command.env("SHELL", &shell).env("FROM", "caller");
    command.env("HMZ_PYTHON_FOUND", "/of/the/caller");
    command.env("PATH", "relative:/usr/bin::/bin");
    let serving = Serving::by(&env, command, &["--listen", "p2p"]);
    comes_up(&env, 0);
    connector.comes_up(1);
    let all = processes::environ(connector.starts()[0].0 as i32);
    for (name, value) in [
        ("FROM", "caller"),
        ("HMZ_PYTHON_FOUND", "/of/the/caller"),
        ("PATH", "/usr/bin:/bin"),
    ] {
        // Nothing else it has is told where this fails.
        let mut held = all
            .iter()
            .filter_map(|one| one.strip_prefix(name)?.strip_prefix('='));
        assert_eq!(held.next(), Some(value), "{name}");
    }
    serving.stops();
}

/// `hmz-daemon` in a directory of its own, beside which there is no `hmz-connector`.
fn alone(env: &IsolatedEnv) -> PathBuf {
    let at = env.tmp.path().join("alone/hmz-daemon");
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    copied(Path::new(common::daemon_bin()), &at);
    at
}

fn by(env: &IsolatedEnv, program: &Path, path: &Path) -> Command {
    let mut command = Command::new(program);
    for (name, value) in env.cmd().get_envs() {
        command.env(name, value.unwrap());
    }
    command.env("PATH", format!("{}:/usr/bin:/bin", path.display()));
    command
}

/// REQ-DAEMON-081: none is there, so that a listener of `--listen` starts nothing, and one of the
/// settings is skipped. And hmz-daemon(1), *serve*: where one is looked for, in which order, and of
/// which version.
#[test]
fn req_daemon_081_where_a_connector_is_looked_for() {
    let env = IsolatedEnv::new();
    let program = alone(&env);
    let path = env.tmp.path().join("on-path");
    fs::create_dir(&path).unwrap();
    let command = || by(&env, &program, &path);
    // Of another version, and one that is a file of no name of its own.
    let says = |version: &str| {
        format!(
            "[ \"$1\" != --version ] || {{ echo hmz-connector {version}; exit; }}\n{}",
            Double::LISTENS
        )
    };
    script(&path.join("hmz-connector"), &says("9.9.9"));
    let listen: &[&str] = &["--listen", "p2p"];
    let mut serving = Serving::by(&env, command(), listen);
    assert_eq!(serving.ends().code(), Some(4));
    assert!(serving.err().contains("hmz-connector"), "{}", serving.err());
    assert!(serving.err().contains("hmz-daemon serve: "));
    assert!(
        !machine(&env).join("daemon.lock").exists(),
        "it started one"
    );

    let settings = fs::read_to_string(env.settings_toml()).unwrap();
    sets(&env, "listen = [\"p2p\", \"tcp://127.0.0.1:7\"]");
    for quiet in [false, true] {
        let args: &[&str] = if quiet { &["-q"] } else { &[] };
        let serving = Serving::by(&env, command(), args);
        comes_up(&env, 0);
        for one in ["p2p", "tcp://127.0.0.1:7"] {
            assert_eq!(serving.err().contains(one), !quiet, "{}", serving.err());
        }
        serving.stops();
    }
    fs::write(env.settings_toml(), settings).unwrap();

    // Each comes before those it is put beside.
    let version = env!("CARGO_PKG_VERSION");
    let later = env.tmp.path().join("later on the path");
    let places = [
        later.join("hmz-connector"),
        env.data
            .join(format!("hmz/programs/{version}/hmz-connector")),
        program.with_file_name("hmz-connector"),
        env.tmp.path().join("named"),
    ];
    for (nth, at) in places.into_iter().enumerate() {
        let connector = Double::new(at, &says(version));
        if nth == 3 {
            sets(&env, "connector = \"~/named\"");
        }
        let mut command = command();
        let both = format!("{}:{}:/usr/bin:/bin", path.display(), later.display());
        command.env("PATH", both);
        let serving = Serving::by(&env, command, listen);
        eventually("it is the one", 30, || {
            connector.given().iter().any(|one| one == "p2p")
        });
        serving.stops();
    }
}

/// REQ-DAEMON-082: a killed `serve` leaves its daemon, and no connector.
#[test]
#[cfg(target_os = "linux")]
fn req_daemon_082_connectors_end_with_a_killed_serve() {
    let env = IsolatedEnv::new();
    let connector = Double::named(&env, Double::LISTENS);
    let mut serving = Serving::new(&env, &["--listen", "p2p", "--listen", "tcp://127.0.0.1:0"]);
    let daemon = comes_up(&env, 0);
    connector.comes_up(2);
    signals(serving.pid(), libc::SIGKILL);
    serving.child.wait().unwrap();
    eventually("the connectors end", 10, || connector.all_ended());
    assert!(runs(daemon));
    signals(daemon, libc::SIGTERM);
}

/// REQ-DAEMON-015: every option the synopsis names is taken where it names it, a listener that is
/// none is a usage error, and nothing is started for one.
#[test]
fn req_daemon_015_the_options_of_each_command() {
    let env = IsolatedEnv::new();
    let bad: &[&[&str]] = &[
        &["serve", "--listen"],
        &["serve", "--listen", "tcp://127.0.0.1"],
        &["serve", "--listen", "tcp://127.0.0.1:65536"],
        &["serve", "--listen", "udp://127.0.0.1:1"],
        &["serve", "--json"],
        &["serve", "-v"],
        &["serve", "--verbose"],
        &["serve", "--no-color"],
        &["status", "extra"],
        &["stop", "--force"],
        &["run", "--json"],
        &["service"],
        &["service", "restart"],
        &["service", "install", "--listen", "p2p"],
    ];
    for args in bad {
        let said = asks(&env, args);
        assert_eq!(
            (code(&said), out(&said)),
            (Some(2), String::new()),
            "{args:?}"
        );
    }
    for args in ["status", "stop", "serve", "service"] {
        let said = asks(&env, &[args, "--help"]);
        assert_eq!(
            (code(&said), err(&said)),
            (Some(0), String::new()),
            "{args}"
        );
    }
    assert_eq!(fs::read_dir(env.runtime()).unwrap().count(), 0);

    let serving = Serving::new(&env, &["--quiet"]);
    comes_up(&env, 0);
    serving.stops();
    let said = asks(&env, &["serve", "-q", "--help"]);
    assert!(said.status.success() && out(&said).contains("--listen"));
}
