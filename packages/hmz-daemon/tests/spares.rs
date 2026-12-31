//! Black-box tests of the flow worker started ahead of any call (REQ-DAEMON-072, REQ-DAEMON-073):
//! by the daemon once it answered a question, and by a runner once an epic of its was over.

mod common;

use std::io::{Read, Write};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{hears, leaves, offered, tasked};
use common::processes::{directory, runs, those_of};
use common::pythons::{python_with, script};
use common::{DaemonGuard, IsolatedEnv, RpcClient, listener};

/// The command of a flow run by the worker Humanize brings, and of one that brings its own.
const OURS: &str = r#"["hmz-flowrt-worker", "--package", "."]"#;
const ITS_OWN: &str = r#"["python3", "flow_worker.py"]"#;

/// How long a worker that is not to be started is looked for.
const NONE_COMES: Duration = Duration::from_millis(700);

fn eventually(what: &str, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(30);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn lines(at: &Path) -> Vec<String> {
    let all = std::fs::read_to_string(at).unwrap_or_default();
    all.lines().map(str::to_owned).collect()
}

/// A daemon whose Python has its packages in a directory of the test's, and a flow run by it.
struct Home {
    env: IsolatedEnv,
    daemon: DaemonGuard,
    client: RpcClient,
    /// The module every worker runs.
    module: PathBuf,
    /// Where each worker writes down what it answered.
    answers: PathBuf,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        tasked(&env, &json!(null), "return");
        runs_by(&offered(&env), OURS);
        let within = |name: &str| env.tmp.path().join(name);
        let module = python_with(&within("bin"), &within("site"));
        let answers = within("answers");
        let mut command = env.cmd();
        command
            .env("HMZ_PYTHON", within("bin/python3"))
            .env("ANSWERS", &answers)
            .env("OF", "it");
        let daemon = env.spawns(command);
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        Self {
            env,
            daemon,
            client,
            module,
            answers,
        }
    }

    fn flow(&self) -> PathBuf {
        self.env.workspace.join(".hmz/flows/tasked")
    }

    /// Asks what a flow of the project declares.
    fn gets(&mut self, name: &str) -> Value {
        let asked = json!({"workspace": self.env.workspace, "name": format!("@local/{name}")});
        self.client.does("flows.get", asked)
    }

    fn checks(&mut self) -> Value {
        self.client.call(
            "flows.check",
            json!({
                "workspace": self.env.workspace, "flow": "@local/tasked",
                "agents": {"worker": "double/m"}, "budget": {"duration": 60},
            }),
        )
    }

    /// Every worker started in the directory of the flow, in the order they were.
    fn started(&self) -> Vec<i32> {
        let all = lines(&self.flow().join("workers"));
        all.iter().map(|one| one.parse().unwrap()).collect()
    }

    /// Waits until so many were started there, and answers the last.
    fn is_started(&self, count: usize) -> i32 {
        eventually(&format!("worker {count} is started"), || {
            self.started().len() >= count
        });
        self.started()[count - 1]
    }

    /// What each worker answered, once so many answers were given.
    fn answered(&self, count: usize) -> Vec<(String, i32)> {
        eventually("they are answered", || lines(&self.answers).len() >= count);
        let all = lines(&self.answers).into_iter().map(|one| {
            let (what, pid) = one.split_once(' ').unwrap();
            (what.replace("it-", ""), pid.parse().unwrap())
        });
        all.collect()
    }

    /// Asks what the flow declares by a connection of its own, which is not waited for.
    fn asks_another(&self) -> RpcClient {
        let params = json!({"workspace": self.env.workspace, "name": "@local/tasked"});
        let asked = json!({"jsonrpc": "2.0", "id": "g", "method": "flows.get", "params": params});
        let mut client = RpcClient::connect(&self.env.sock());
        client.hello();
        client.send_raw(&asked.to_string());
        client
    }

    fn declares(&self, description: &str) {
        let at = self.flow().join("spec.json");
        let said = std::fs::read_to_string(&at).unwrap();
        let mut said: Value = serde_json::from_str(&said).unwrap();
        said["description"] = json!(description);
        std::fs::write(at, said.to_string()).unwrap();
    }
}

/// Has a flow be run by a command.
fn runs_by(flow: &Path, command: &str) {
    let manifest = flow.join("hmz.toml");
    let text = std::fs::read_to_string(&manifest).unwrap();
    let line = text.lines().find(|one| one.starts_with("command = "));
    let text = text.replace(line.unwrap(), &format!("command = {command}"));
    std::fs::write(manifest, text).unwrap();
}

fn copies(from: &Path, to: &Path) {
    std::fs::create_dir(to).unwrap();
    for one in std::fs::read_dir(from).unwrap().map(Result::unwrap) {
        std::fs::copy(one.path(), to.join(one.file_name())).unwrap();
    }
}

/// REQ-DAEMON-072 (Asking again): a question is answered by the worker started ahead of it, by the
/// flow as it is then, and each worker answers one question.
#[test]
fn req_daemon_072_a_question_is_answered_by_the_worker_started_ahead() {
    let mut home = Home::new();
    let said = home.checks();
    assert!(said.get("result").is_some(), "{said}");
    let mut expected = Vec::new();
    for round in 1..=3 {
        // The one that waits was started before this is asked.
        let waits = home.is_started(round + 1);
        let answered = home.started()[round - 1];
        expected.extend([
            ("describe".to_owned(), answered),
            ("params".to_owned(), answered),
        ]);
        assert_eq!(home.answered(2 * round), expected);
        eventually("it is ended", || !runs(answered));
        assert!(runs(waits));

        if round == 2 {
            home.declares("Another now.");
            assert_eq!(home.gets("tasked")["description"], "Another now.");
            let next = home.is_started(4);
            expected.push(("describe".to_owned(), waits));
            assert_eq!(home.answered(5), expected);
            assert_ne!(next, waits);
            break;
        }
        let said = home.checks();
        assert!(said.get("result").is_some(), "{said}");
    }
    assert_eq!(home.started().len(), 4);
}

/// REQ-DAEMON-072: what the flow's params are held to is what it holds them to now.
#[test]
fn req_daemon_072_a_check_is_refused_for_what_the_flow_refuses_now() {
    let mut home = Home::new();
    home.checks();
    let waits = home.is_started(2);
    let gone = json!({"refused": [{"path": ["plan"], "message": "is no file"}]});
    std::fs::write(home.flow().join("params.json"), gone.to_string()).unwrap();
    let said = home.checks();
    assert_eq!(said["error"]["code"], 400, "{said}");
    assert_eq!(home.answered(4)[3], ("params".to_owned(), waits));
    // Nor is one started after a refusal.
    std::thread::sleep(NONE_COMES);
    assert_eq!(home.started().len(), 2);
}

/// REQ-DAEMON-072 (The installation changed): a worker started before the interpreter, its
/// packages or the directory changed is ended with no call handed to it, and another answers.
#[test]
fn req_daemon_072_one_started_before_something_changed_answers_nothing() {
    type Changes = fn(&Home);
    let changes: [(&str, Changes); 5] = [
        ("a package was installed", |home| {
            let site = home.env.tmp.path().join("site");
            std::fs::create_dir(site.join("other-1.dist-info")).unwrap();
        }),
        ("the module it runs was changed", |home| {
            std::fs::write(&home.module, "# Another worker.\n").unwrap();
        }),
        ("a module beside that was added", |home| {
            std::fs::write(home.module.with_file_name("more.py"), "").unwrap();
        }),
        ("the interpreter was replaced", |home| {
            let python = home.env.tmp.path().join("bin/python3");
            let text = std::fs::read_to_string(&python).unwrap();
            let text = text.replace("#!/bin/sh\n", "# Another.\n");
            std::fs::remove_file(&python).unwrap();
            script(&python, &text);
        }),
        ("the directory was made again", |home| {
            let (at, other) = (home.flow(), home.env.workspace.join("was"));
            std::fs::rename(&at, &other).unwrap();
            copies(&other, &at);
            std::fs::remove_dir_all(other).unwrap();
        }),
    ];
    for (what, change) in changes {
        let mut home = Home::new();
        home.gets("tasked");
        let waits = home.is_started(2);
        eventually("it stands where it was started", || {
            directory(waits).is_some()
        });
        change(&home);
        home.gets("tasked");
        let answered = home.answered(2);
        assert_eq!(answered[1].1, home.is_started(3), "{what}");
        eventually(what, || !runs(waits));
        assert!(!answered.iter().any(|one| one.1 == waits), "{what}");
    }
}

/// REQ-DAEMON-072, REQ-DAEMON-073: one started for a directory answers no question of another, and
/// goes as one is started for that: there is never more than one.
#[test]
fn req_daemon_073_there_is_one_at_the_most() {
    let mut home = Home::new();
    let other = home.flow().with_file_name("other");
    copies(&home.flow(), &other);
    let manifest = std::fs::read_to_string(other.join("hmz.toml")).unwrap();
    let manifest = manifest.replace("id = \"tasked\"", "id = \"other\"");
    std::fs::write(other.join("hmz.toml"), manifest).unwrap();
    let of_other = |count: usize| {
        let all = || lines(&other.join("workers"));
        eventually("one is started for the other", || all().len() >= count);
        all()[count - 1].parse::<i32>().unwrap()
    };
    home.gets("tasked");
    let waits = home.is_started(2);
    home.gets("other");
    let next = of_other(2);
    assert!(!runs(waits), "the one before is there beside the next");
    assert!(runs(next));
    let answered = home.answered(2);
    assert_eq!(answered[1].1, of_other(1));
}

/// REQ-DAEMON-072: one that went before it was asked anything is not missed.
#[test]
fn req_daemon_072_one_that_went_is_not_missed() {
    let mut home = Home::new();
    home.gets("tasked");
    let waits = home.is_started(2);
    // SAFETY: it is of this test's own daemon.
    unsafe { libc::kill(waits, libc::SIGKILL) };
    home.gets("tasked");
    assert_eq!(home.answered(2)[1].1, home.is_started(3));
}

/// REQ-DAEMON-072: one that goes once it was asked is asked again of another, once: what it went for
/// may be nothing of the flow's, and where it is, that is said.
#[test]
fn req_daemon_072_a_flow_that_ends_its_worker_is_told_of() {
    let mut home = Home::new();
    home.gets("tasked");
    home.is_started(2);
    // The double fails without it as it is asked.
    std::fs::remove_file(home.flow().join("spec.json")).unwrap();
    let asked = json!({"workspace": home.env.workspace, "name": "@local/tasked"});
    let said = home.client.call("flows.get", asked);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert!(why.contains("ended with status 1"), "{said}");
    std::thread::sleep(NONE_COMES);
    assert_eq!(home.started().len(), 3);
}

/// REQ-DAEMON-072: only the worker Humanize brings is started ahead, and not that of a flow of its
/// own, which may do anything as it starts.
#[test]
fn req_daemon_072_a_worker_of_the_flow_itself_is_not_started_ahead() {
    let mut home = Home::new();
    runs_by(&home.flow(), ITS_OWN);
    home.gets("tasked");
    std::thread::sleep(NONE_COMES);
    assert_eq!(home.started().len(), 1);
}

/// REQ-DAEMON-073: a daemon that is stopped leaves none.
#[test]
fn req_daemon_073_a_daemon_that_stops_leaves_none() {
    let mut home = Home::new();
    home.gets("tasked");
    let waits = home.is_started(2);
    // SAFETY: it is this test's own daemon.
    unsafe { libc::kill(home.daemon.0.id() as i32, libc::SIGTERM) };
    assert_eq!(home.daemon.ends().code(), Some(0));
    assert!(!runs(waits));
}

/// REQ-DAEMON-073: nor does one that is killed: coganchor ends what it had started for it, the
/// worker that waits and one whose flow does not load among it.
#[test]
fn req_daemon_073_a_daemon_that_is_killed_leaves_none() {
    let mut home = Home::new();
    home.gets("tasked");
    let waits = home.is_started(2);
    std::fs::write(home.flow().join("hangs"), "").unwrap();
    let other = home.asks_another();
    let hangs = home.is_started(3);
    assert!(runs(waits) || runs(hangs));
    home.daemon.kill();
    eventually("they are ended", || !runs(waits) && !runs(hangs));
    drop(other);
}

/// REQ-DAEMON-072, REQ-DAEMON-014 (Asking what a flow declares): a flow that hangs as it is
/// loaded holds no other call up, one about another flow included, and one that crashes neither.
#[test]
fn req_daemon_014_a_flow_that_hangs_holds_no_other_call_up() {
    let mut home = Home::new();
    let other = home.flow().with_file_name("other");
    copies(&home.flow(), &other);
    let manifest = std::fs::read_to_string(other.join("hmz.toml")).unwrap();
    let manifest = manifest.replace("id = \"tasked\"", "id = \"other\"");
    std::fs::write(other.join("hmz.toml"), manifest).unwrap();
    std::fs::write(home.flow().join("hangs"), "").unwrap();
    let mut asking = home.asks_another();
    let hangs = home.is_started(1);
    let began = Instant::now();
    for _ in 0..3 {
        assert_eq!(home.gets("other")["name"], "@local/other");
        home.client.does("hosts.list", json!({}));
    }
    assert!(began.elapsed() < Duration::from_secs(20));
    assert!(runs(hangs), "it is waited for all the while");
    // SAFETY: it is of this test's own daemon.
    unsafe { libc::kill(hangs, libc::SIGKILL) };
    let said = asking.read_json();
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert!(why.contains("ended by signal 9"), "{said}");
}

/// REQ-DAEMON-014, REQ-DAEMON-072: coganchor's controller killed takes the worker that waits with
/// it, and the next question is answered by one that another controller starts.
#[test]
fn req_daemon_072_a_controller_that_went_is_not_missed() {
    let mut home = Home::new();
    let controller = home.env.runtime().join("hmz/coganchor.sock");
    for round in 0..2 {
        home.gets("tasked");
        let waits = home.is_started(2 * round + 2);
        let listens = listener(&controller).expect("one runs");
        assert_ne!(listens, home.daemon.0.id());
        // SAFETY: it is of this test's own home.
        unsafe { libc::kill(listens as i32, libc::SIGKILL) };
        eventually("the one that waits goes", || !runs(waits));
    }
    home.gets("tasked");
    assert_eq!(home.answered(3)[2].1, home.is_started(5));
}

/// INV-DAEMON-006, REQ-FLOW-013 (Worker on this machine), REQ-FLOW-014: a worker that is asked
/// what its flow declares calls back on a socket of coganchor's, which answers nobody without its
/// token. The daemon has none for it, and answers nothing of a worker that comes to its own.
#[test]
fn inv_daemon_006_a_worker_reaches_the_daemon_through_coganchor_alone() {
    let home = Home::new();
    let seen = home.env.tmp.path().join("seen");
    // Written whole, as whoever reads it does so as soon as it is there.
    let keeps = "printf %s \"$HMZ_FLOW_CALLBACK\" > ~/said; mv ~/said ~/seen";
    let runs_it = ["/bin/sh", "-c", &format!("{keeps}; exec sleep 600")];
    runs_by(&home.flow(), &json!(runs_it).to_string());
    let _asks = home.asks_another();
    eventually("the worker is up", || seen.exists());
    let said = std::fs::read_to_string(&seen).unwrap();
    let (token, socket) = said.split_once(':').unwrap();
    let machine = home.env.runtime().join("hmz");
    assert!(Path::new(socket).starts_with(machine.join("tmp")), "{said}");
    let listens = listener(Path::new(socket)).unwrap();
    assert_ne!(listens, home.daemon.0.id());
    let own = std::fs::read_dir(&machine).unwrap().flatten();
    let own = own.map(|one| one.file_name().into_string().unwrap());
    let own: Vec<_> = own.filter(|one| one.starts_with("flow-")).collect();
    assert!(own.is_empty(), "{own:?}");

    let greets = |token: &str| {
        let params = json!({"token": token});
        json!({"jsonrpc": "2.0", "method": "callback.hello", "params": params}).to_string()
    };
    let takes = |id: &str| {
        // What it is asked may come after this.
        let params = json!({"protocol": "1", "wait": 10});
        json!({"jsonrpc": "2.0", "id": id, "method": "worker.take", "params": params}).to_string()
    };
    // All a worker that says this first is answered on a socket.
    let answered = |at: &Path, token: &str| {
        let mut line = UnixStream::connect(at).unwrap();
        line.set_read_timeout(Some(Duration::from_secs(20)))
            .unwrap();
        let said = format!("{}\n{}\n", greets(token), takes("t"));
        // Closed as soon as the first is read, it takes no more.
        let _ = line.write_all(said.as_bytes());
        let _ = line.shutdown(Shutdown::Write);
        let mut said = Vec::new();
        let _ = line.read_to_end(&mut said);
        String::from_utf8(said).unwrap()
    };
    assert_eq!(answered(Path::new(socket), &"0".repeat(token.len())), "");
    // Its token is nothing to the daemon, on either of its sockets.
    for one in [home.env.sock(), home.env.ingress_sock()] {
        let said = answered(&one, token);
        assert!(
            !said.contains("\"result\"") && !said.contains("flow.describe"),
            "{said}"
        );
    }
    let mut own = RpcClient::connect(Path::new(socket));
    own.send_raw(&greets(token));
    own.send_raw(&takes("t"));
    let took = own.read_json();
    let asked = &took["result"]["calls"][0]["method"];
    assert_eq!(asked, "flow.describe", "{took}");
}

/// REQ-DAEMON-072: an epic runs in the worker its runner started once the one before was over, and
/// in no other; and its host leaves none.
#[test]
fn req_daemon_072_the_next_epic_runs_in_the_worker_started_ahead() {
    let mut home = Home::new();
    let at = json!({"workspace": home.env.workspace});
    let sub = home.client.does("epic.attach", at)["sub"].clone();
    let start = json!({
        "sub": sub, "flow": "@local/tasked", "task": "return", "agents": {"worker": "double/m"},
        "budget": {"duration": 60},
    });
    for round in 1..=2 {
        home.client.does("epic.start", start.clone());
        assert_eq!(hears(&mut home.client, "ended")["how"], "done");
        let waits = home.is_started(round + 1);
        let answered = home.answered(3 * round);
        let ran: Vec<_> = answered.iter().filter(|one| one.0 == "run").collect();
        assert_eq!(ran.len(), round, "{answered:?}");
        assert_eq!(ran[round - 1].1, home.started()[round - 1]);
        assert!(runs(waits));
    }
    leaves(&home.env, &mut home.client);
    assert_eq!(home.started().len(), 3);
    assert!(!home.started().into_iter().any(runs));
}

/// REQ-DAEMON-072: the runner of a slot that takes one epic starts none for another.
#[test]
fn req_daemon_072_a_runner_of_one_epic_starts_none_ahead() {
    let mut home = Home::new();
    let at = json!({"workspace": home.env.workspace, "slot": "exec:"});
    let sub = home.client.does("epic.attach", at)["sub"].clone();
    let start = json!({
        "sub": sub, "flow": "@local/tasked", "task": "return", "agents": {"worker": "double/m"},
        "budget": {"duration": 60},
    });
    home.client.does("epic.start", start);
    assert_eq!(hears(&mut home.client, "ended")["how"], "done");
    std::thread::sleep(NONE_COMES);
    assert_eq!(home.started().len(), 1);
}

/// The interpreter of this repository without its environment: what that has is found by `PYTHONPATH`,
/// which `more` is of too, and its user's own packages are looked for in a directory.
fn bare(at: &Path, base: &Path, more: &str) {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let dirs = |at: &Path| {
        let all = std::fs::read_dir(at).unwrap().map(Result::unwrap);
        all.map(|one| one.path()).collect::<Vec<_>>()
    };
    let mut path: Vec<_> = dirs(&root.join("packages"))
        .iter()
        .map(|one| one.join("src/hmz"))
        .filter(|one| one.is_dir())
        .map(|one| one.parent().unwrap().to_owned())
        .collect();
    let of_python = dirs(&root.join(".venv/lib"));
    path.extend(of_python.iter().map(|one| one.join("site-packages")));
    let path: Vec<_> = path.iter().map(|one| one.display().to_string()).collect();
    let python = root.join(".venv/bin/python").canonicalize().unwrap();
    let text = format!(
        "export PYTHONUSERBASE='{}' PYTHONPATH=\"{}{more}\"\nexec '{}' \"$@\"",
        base.display(),
        path.join(":"),
        python.display()
    );
    script(at, &text);
}

/// Puts a flow of format 0 that agents have no part in among those of the project.
fn declares(env: &IsolatedEnv, name: &str, first: &str) {
    let at = env.workspace.join(".hmz/flows").join(name);
    std::fs::create_dir_all(&at).unwrap();
    let manifest = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{name}\"\nname = \"{name}\"\n\
         [entries.main]\nfunction = \"__init__:main\"\n"
    );
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let text = format!(
        "{first}\nfrom hmz.flows import AgentCollection, EnvCollection, FlowParams, flow\n\n\
         @flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)\n\
         async def main(task, *, agents, envs, params, ctx):\n    return task\n"
    );
    std::fs::write(at.join("__init__.py"), text).unwrap();
}

/// REQ-DAEMON-072 (The installation changed): the first package its user installs for themself is in
/// a directory that was not there before, which a worker started before never looks in.
#[test]
fn req_daemon_072_the_first_package_of_a_user_is_found() {
    let env = IsolatedEnv::new();
    let (python, base) = (env.tmp.path().join("python3"), env.tmp.path().join("base"));
    bare(&python, &base, "");
    declares(&env, "plain", "");
    declares(&env, "needs", "import brought");
    let asks = ["-c", "import site; print(site.getusersitepackages())"];
    let said = std::process::Command::new(&python).args(asks).output();
    let own = PathBuf::from(String::from_utf8(said.unwrap().stdout).unwrap().trim());
    assert!(own.starts_with(&base) && !own.exists(), "{own:?}");
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", &python);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let asked = |name: &str| json!({"workspace": env.workspace, "name": name});
    client.does("flows.get", asked("@local/plain"));
    // The worker is no child of the daemon's: each names the home in its environment.
    let waits = || {
        let mut all = those_of(&env.tmp.path().to_string_lossy()).into_iter();
        all.any(|one| one.1.contains("hmz.flows.worker"))
    };
    // The one that answered may be going yet.
    std::thread::sleep(NONE_COMES);
    eventually("one is started ahead", waits);
    std::fs::create_dir_all(&own).unwrap();
    std::fs::write(own.join("brought.py"), "").unwrap();
    client.does("flows.get", asked("@local/needs"));
}

/// REQ-DAEMON-018: an interpreter that looks for packages where no text names it is one all the
/// same.
#[test]
fn req_daemon_018_a_python_that_looks_where_no_text_names_is_used() {
    let env = IsolatedEnv::new();
    let python = env.tmp.path().join("python3");
    bare(
        &python,
        &env.tmp.path().join("base"),
        ":$(printf '/caf\\351')",
    );
    declares(&env, "plain", "");
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", &python);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let asked = json!({"workspace": env.workspace, "name": "@local/plain"});
    for _ in 0..2 {
        client.does("flows.get", asked.clone());
    }
}
