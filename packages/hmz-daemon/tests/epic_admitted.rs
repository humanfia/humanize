//! Black-box tests of a start that is cut short: whatever it runs on ends, at each step between
//! its call and the first turn of its epic, and what is then left of it.

mod common;

use std::collections::BTreeSet;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::drivers::settings;
use common::flows::{hears, tasked};
use common::processes::{children, runs, those_of};
use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

const ATTEMPT: &str = "attempt-cut";

/// What a daemon writes once a while after it came up.
const NOTICED: &str = "state/hmz/notices.last";
/// What the programs of an epic print. What its env driver says as it opens gets there only where
/// the record is made before that is read, so that one start leaves this and the next does not.
const LOGGED: &str = "data/hmz/epics/<workspace>/<epic>/host.log";

/// Where a start is held as something ends.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Step {
    /// The runner asks the flow what it declares.
    Asked,
    /// The runner asks the driver what it is, and knows what the flow declares.
    Driven,
    /// The flow has said what it is, and not yet what it makes of its params: the worker that was
    /// asked is held, so that this is a step for what ends that one alone.
    Answering,
    /// The epic is in place, and its environment is brought up.
    Brought,
    /// Its flow runs, and opens a session.
    Opened,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Ends {
    /// Killed.
    Daemon,
    /// Told to go, as when it is replaced.
    Replaced,
    Runner,
    Worker,
    Driver,
    Client,
}

const STEPS: [Step; 4] = [Step::Asked, Step::Driven, Step::Brought, Step::Opened];

/// A home whose flow, harness driver and env driver each hold where a step has them held.
struct Home {
    daemon: DaemonGuard,
    env: IsolatedEnv,
    start: Value,
}

fn within<T>(what: &str, mut finds: impl FnMut() -> Option<T>) -> T {
    let until = Instant::now() + Duration::from_secs(40);
    loop {
        if let Some(found) = finds() {
            return found;
        }
        assert!(Instant::now() < until, "{what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn is_uncertain(state: &Value) -> bool {
    state == "pending" || state == "unknown"
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        // Asked whether it can answer the paths of a CLI, the machine keeps a coganchor for a while.
        settings(&env, "sessions_in_epic = false\n[machines.double.one]\n");
        let start = tasked(&env, &json!(null), "return");
        let box_at = env.data.join("hmz/envdrivers/double");
        std::fs::create_dir_all(&box_at).unwrap();
        for one in std::fs::read_dir(double("env")).unwrap() {
            let one = one.unwrap();
            std::fs::copy(one.path(), box_at.join(one.file_name())).unwrap();
        }
        let flow = env.workspace.join("tasked");
        let spec = std::fs::read_to_string(flow.join("spec.json")).unwrap();
        let mut spec: Value = serde_json::from_str(&spec).unwrap();
        spec["envs"] =
            json!([{"name": "box", "required": true, "local": false, "capabilities": []}]);
        std::fs::write(flow.join("spec.json"), spec.to_string()).unwrap();
        let daemon = env.spawn_foreground();
        let home = Self { daemon, env, start };
        for one in ["held", "box"] {
            std::fs::create_dir(home.env.tmp.path().join(one)).unwrap();
        }
        let harness = home.env.data.join("hmz/harnessdrivers/double");
        home.holds_as_it_starts(&flow, "worker", "flow_worker.py");
        home.holds_as_it_starts(&harness, "driver", "harness_driver.py");
        home
    }

    /// Has a program of a package say whose it is, and go no further while that one is held.
    fn holds_as_it_starts(&self, package: &std::path::Path, kind: &str, program: &str) {
        let root = self.env.tmp.path().display();
        let runs = format!(
            "of=runner; [ $PPID != {} ] || of=daemon\necho \"$of-{kind} $$\" >> '{root}/pids'\n\
             while [ -e '{root}/held/'$of-{kind} ]; do sleep 0.02; done\n\
             export ANSWERS='{root}/pids' OF=$of\nexec python3 {program}",
            self.daemon.0.id()
        );
        let manifest = package.join("hmz.toml");
        let text = std::fs::read_to_string(&manifest).unwrap();
        let line = text.lines().find(|one| one.starts_with("command = "));
        let runs = format!("command = {}", json!(["/bin/sh", "-c", runs]));
        std::fs::write(manifest, text.replace(line.unwrap(), &runs)).unwrap();
    }

    /// The file that holds a start at a step.
    fn holding(&self, step: Step) -> PathBuf {
        let held = self.env.tmp.path().join("held");
        match step {
            Step::Asked => held.join("runner-worker"),
            Step::Driven => held.join("runner-driver"),
            Step::Answering => held.join("runner-params"),
            Step::Brought => self.env.data.join("hmz/envdrivers/double/unopened"),
            Step::Opened => self.env.data.join("hmz/harnessdrivers/double/held"),
        }
    }

    /// The last process of a start of a kind, if there was one.
    fn noted(&self, kind: &str) -> Option<i32> {
        let all = std::fs::read_to_string(self.env.tmp.path().join("pids")).unwrap_or_default();
        let one = all.lines().rfind(|one| one.starts_with(kind))?;
        one.rsplit(' ').next()?.parse().ok()
    }

    /// Waits until a start is held at a step, and all goes on beside it that can.
    fn reaches(&self, step: Step) {
        let asked = |package: &str, method: &str| {
            let at = self.env.data.join("hmz").join(package).join("heard.jsonl");
            let heard = std::fs::read_to_string(at).unwrap_or_default();
            heard.contains(&format!("\"{method}\"")).then_some(())
        };
        let what = format!("{step:?} is not reached");
        match step {
            Step::Asked => _ = within(&what, || self.noted("runner-worker")),
            // Both are asked side by side, and a slow machine is long over what a flow declares.
            Step::Driven => {
                within(&what, || self.noted("runner-driver"));
                within("the flow does not answer", || self.noted("runner-params"));
            }
            Step::Answering => _ = within(&what, || self.noted("runner-describe")),
            Step::Brought => within(&what, || asked("envdrivers/double", "env.open")),
            Step::Opened => within(&what, || asked("harnessdrivers/double", "session.open")),
        }
        std::thread::sleep(Duration::from_millis(1500));
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        client.hello();
        client
    }

    fn at(&self) -> Value {
        json!({"workspace": self.env.workspace, "slot": ""})
    }

    fn attaches(&self, client: &mut RpcClient, attempt: Option<&str>) -> Value {
        let mut at = self.at();
        if let Some(attempt) = attempt {
            at["attempt"] = json!(attempt);
        }
        let mut start = self.start.clone();
        start["sub"] = client.attaches(&at)["sub"].clone();
        start["envs"] = json!({"box": "double@one/~/box"});
        start
    }

    fn runner(&self, client: &mut RpcClient) -> i32 {
        let held = client.does("hosts.list", json!({}))["held"].clone();
        i32::try_from(held[0]["pid"].as_i64().unwrap()).unwrap()
    }

    /// Every process there is that was started for this home, but its daemon, and but the coganchor
    /// that starts the workers of flows and the CLIs of harnesses on this machine: that stays ten
    /// minutes for whoever asks next, with nothing of a start.
    fn processes(&self) -> Vec<(i32, String)> {
        let mut all = those_of(&self.env.tmp.path().to_string_lossy());
        let stays = |line: &str| {
            let of = ["controller", "node", "attach node", "cog", "attach cog"];
            of.iter()
                .any(|one| format!("{line} ").contains(&format!("/coganchor {one} ")))
        };
        all.retain(|one| one.0 != self.daemon.0.id() as i32 && runs(one.0) && !stays(&one.1));
        all
    }

    /// What there is in the home beside what the test itself puts there, each name that is made
    /// up told as one.
    fn left(&self) -> BTreeSet<String> {
        let root = self.env.tmp.path();
        let all = walkdir::WalkDir::new(root).into_iter().flatten();
        let all = all.filter_map(|one| {
            let at = one.path().strip_prefix(root).ok()?.to_str()?;
            // First, since it holds what the home is called by chance.
            let at = at.replace(&self.workspace_key(), "<workspace>");
            let ours = ["held", "pids", "__pycache__", "heard.jsonl", "workers"];
            let named = |part: &str| {
                let is_epic = part.len() > 20 && part.contains("Z-") && part.contains('T');
                if part.starts_with("conversation-") {
                    return "<conversation>".to_owned();
                }
                match (is_epic, part.starts_with('.')) {
                    (true, true) => ".<epic>".to_owned(),
                    (true, false) => "<epic>".to_owned(),
                    _ => part.to_owned(),
                }
            };
            let at: Vec<String> = at.split('/').map(named).collect();
            let at = at.join("/");
            let at = match at.strip_prefix("runtime/hmz/hosts/") {
                Some(one) => format!("runtime/hmz/hosts/<host>{}", &one[one.find('.').unwrap()..]),
                None => at,
            };
            (!ours.iter().any(|one| at.contains(one))).then_some(at)
        });
        all.collect()
    }

    /// What the logs of its epics say.
    fn logged(&self) -> String {
        let all = walkdir::WalkDir::new(self.env.data.join("hmz/epics")).into_iter();
        let logs = all.flatten().filter(|one| one.file_name() == "host.log");
        logs.map(|one| std::fs::read_to_string(one.path()).unwrap())
            .collect()
    }

    /// What the directory of the epics of the workspace is called.
    fn workspace_key(&self) -> String {
        let at = self.env.workspace.to_string_lossy().into_owned();
        at.replace(|one: char| !one.is_ascii_alphanumeric(), "-")
    }

    fn runs(&self, client: &mut RpcClient) -> Vec<Value> {
        let said = client.does("runs.list", json!({"workspace": self.env.workspace}));
        assert_eq!(said["unreadable"], json!([]));
        said["runs"].as_array().unwrap().clone()
    }

    /// Has the host take a start and end, and then the daemon, which leaves no process. Answers what
    /// files are left.
    fn goes_on(&mut self, client: &mut RpcClient) -> BTreeSet<String> {
        let mut start = self.attaches(client, Some("attempt-next"));
        start["idem"] = json!("next");
        let run = client.does("epic.start", start)["run"].clone();
        // The one before it may be told of again first.
        let last = within("it does not end", || {
            Some(hears(client, "ended")).filter(|one| one["run"] == run)
        });
        assert_eq!(last["how"], "done", "{last}");
        self.stops(client);
        self.leaves("beside the daemon", |pid| !self.own().contains(&pid));
        within("the record of its host is left", || {
            (!self.left().contains("runtime/hmz/hosts/<host>.json")).then_some(())
        });
        let daemon = nix::unistd::Pid::from_raw(self.daemon.0.id() as i32);
        nix::sys::signal::kill(daemon, nix::sys::signal::Signal::SIGTERM).unwrap();
        self.daemon.ends();
        self.leaves("by the daemon", |_| true);
        self.left()
    }

    /// The processes the daemon has itself.
    fn own(&self) -> BTreeSet<i32> {
        let own = children(self.daemon.0.id() as i32).into_iter();
        own.map(|one| one.0).collect()
    }

    /// Waits until no process of this home is there that counts.
    fn leaves(&self, what: &str, counts: impl Fn(i32) -> bool) {
        let until = Instant::now() + Duration::from_secs(10);
        loop {
            let mut there = self.processes();
            there.retain(|one| counts(one.0));
            if there.is_empty() {
                return;
            }
            assert!(Instant::now() < until, "left {what}: {there:?}");
            std::thread::sleep(Duration::from_millis(100));
        }
    }

    fn stops(&self, client: &mut RpcClient) {
        client.does("hosts.stop", self.at());
        within("its host is held still", || {
            (client.does("hosts.list", json!({})) == json!({"held": []})).then_some(())
        });
    }
}

/// What becomes of a start that something ends at a step, in the words of `runs.list` or
/// "nowhere", and with what error it is answered, where it is with one.
fn comes_to(step: Step, ends: Ends) -> (&'static str, Option<i64>) {
    let is_asked = matches!(step, Step::Asked | Step::Driven | Step::Answering);
    match ends {
        // The subscription it was asked on went with the daemon, not what its host does.
        Ends::Daemon | Ends::Replaced => ("done", Some(410)),
        // He left while it could still be given up, or it goes on without him.
        Ends::Client if is_asked => ("nowhere", Some(409)),
        Ends::Client => ("done", None),
        // A run is answered before its environments are up, and recorded after.
        Ends::Runner if step == Step::Opened => ("failed", None),
        Ends::Runner if step == Step::Brought => ("nowhere", None),
        Ends::Runner => ("nowhere", Some(409)),
        Ends::Worker if matches!(step, Step::Asked | Step::Answering) => ("nowhere", Some(409)),
        Ends::Worker | Ends::Driver if step == Step::Opened => ("failed", None),
        // Another is started for the run itself.
        Ends::Worker | Ends::Driver => ("done", None),
    }
}

/// Cuts a start short, and holds what is left of it to what a start never cut short leaves.
fn cut(step: Step, ends: Ends, usual: &BTreeSet<String>) {
    let mut home = Home::new();
    let mut client = home.client();
    let mut start = home.attaches(&mut client, Some(ATTEMPT));
    start["idem"] = json!("once");
    let runner = home.runner(&mut client);
    let holding = home.holding(step);
    std::fs::write(&holding, "").unwrap();
    let call = json!({"jsonrpc": "2.0", "id": "start", "method": "epic.start", "params": start});
    client.send_raw(&call.to_string());
    home.reaches(step);

    let kills = |pid: i32| {
        let pid = nix::unistd::Pid::from_raw(pid);
        nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL).unwrap();
    };
    match ends {
        Ends::Daemon => {
            home.daemon.kill();
            home.daemon = home.env.spawn_foreground();
        }
        Ends::Replaced => {
            let pid = nix::unistd::Pid::from_raw(home.daemon.0.id() as i32);
            nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
            home.daemon.ends();
            home.daemon = home.env.spawn_foreground();
        }
        Ends::Runner => kills(runner),
        Ends::Worker => kills(home.noted("runner-worker").unwrap()),
        // Asked beside the flow, it may start after that.
        Ends::Driver => kills(within("no driver is asked", || home.noted("runner-driver"))),
        Ends::Client => {
            let end = client.reader.get_ref();
            end.shutdown(std::net::Shutdown::Both).unwrap();
        }
    }
    if matches!(ends, Ends::Daemon | Ends::Replaced) && matches!(step, Step::Asked | Step::Driven) {
        let named = json!({"workspace": home.env.workspace, "attempt": ATTEMPT});
        let mut next = home.client();
        within("the next daemon does not find it pending", || {
            (next.does("runs.attempt", named.clone())["state"] == "pending").then_some(())
        });
    }
    std::thread::sleep(Duration::from_millis(500));
    std::fs::remove_file(holding).unwrap();
    let is_left = matches!(ends, Ends::Daemon | Ends::Replaced | Ends::Client);
    let first = (!is_left).then(|| {
        within("it is not answered", || {
            Some(client.read_json()).filter(|one| one["id"] == "start")
        })
    });

    // The same write again is answered as it was, by the daemon that carried it out.
    let mut other = home.client();
    let again = [(); 2].map(|()| other.call("epic.start", start.clone()));
    for one in first.iter().chain(&again) {
        let told = |one: &Value| json!([one["result"], one["error"]]);
        assert_eq!(told(one), told(&again[0]));
    }
    let named = json!({"workspace": home.env.workspace, "attempt": ATTEMPT});
    let state = within("it is not known what became of it", || {
        let said = other.does("runs.attempt", named.clone());
        (!is_uncertain(&said["state"])).then_some(said)
    });
    // A runner that is gone leaves it unfinished until the daemon has settled it.
    let ended = within("its epic does not end", || {
        let runs = home.runs(&mut other);
        let is_open = |one: &Value| one["how"] == "running" || one["how"] == "unfinished";
        (!runs.iter().any(is_open)).then_some(runs)
    });
    let how: Vec<_> = ended
        .iter()
        .map(|one| one["how"].as_str().unwrap())
        .collect();
    let (came_to, code) = comes_to(step, ends);
    let expected = Vec::from_iter((came_to != "nowhere").then_some(came_to));
    assert_eq!(how, expected, "{state} {again:?}");
    let error = again[0].get("error").map(|why| why["code"].clone());
    assert_eq!(error, code.map(Value::from), "{again:?}");
    let is_present = if ended.is_empty() {
        "absent"
    } else {
        "present"
    };
    assert_eq!(state["state"], is_present, "{state} {ended:?}");

    // Its record says so a moment before its host does, which takes no other start until then.
    if matches!(ends, Ends::Worker | Ends::Driver) && came_to != "nowhere" {
        assert_eq!(hears(&mut client, "ended")["how"], came_to);
    }
    if is_left {
        // A host is kept for whoever comes to see how a run ended, and then goes by itself.
        // Who left before the host says so would not have seen it.
        if came_to != "nowhere" {
            let mut comes = home.client();
            home.attaches(&mut comes, None);
            assert_eq!(hears(&mut comes, "ended")["how"], came_to);
        }
        within("its host stays", || {
            (other.does("hosts.list", json!({})) == json!({"held": []})).then_some(())
        });
        home.leaves("beside the daemon", |pid| !home.own().contains(&pid));
    }
    within("a worker of its flow is left", || {
        let all = home.processes();
        (!all.iter().any(|one| one.1.contains("flow_worker"))).then_some(())
    });
    // The host takes another start, which ends as one never cut short does.
    drop(client);
    let mut left = home.goes_on(&mut other);
    // Why it failed, or what its env driver said.
    let has_log = left.remove(LOGGED);
    let logged = home.logged();
    if came_to == "failed" {
        assert!(has_log, "{left:?}");
    } else {
        let is_told = |line: &str| line.ends_with(": bringing up one");
        assert!(logged.lines().all(is_told), "{logged}");
    }
    left.remove(NOTICED);
    if matches!(ends, Ends::Runner) {
        // What the sessions of a runner that is killed had is there until one is opened that finds
        // it a minute old.
        left.retain(|one| {
            !(one.starts_with("hmz.s.") || one.starts_with("runtime/hmz/homes/hmz."))
        });
    }
    let more: Vec<_> = left.symmetric_difference(usual).collect();
    assert!(more.is_empty(), "{more:?}");
}

fn cuts(ends: Ends, steps: &[Step]) {
    let mut home = Home::new();
    let mut client = home.client();
    let mut usual = home.goes_on(&mut client);
    usual.remove(NOTICED);
    usual.remove(LOGGED);
    for step in steps {
        eprintln!("{ends:?} at {step:?}");
        cut(*step, ends, &usual);
    }
}

#[test]
fn req_daemon_025_a_start_whose_daemon_is_killed_goes_on() {
    cuts(Ends::Daemon, &STEPS);
}

#[test]
fn req_daemon_025_a_start_whose_daemon_is_replaced_goes_on() {
    cuts(Ends::Replaced, &STEPS);
}

#[test]
fn a_start_whose_runner_is_killed_is_nowhere_or_has_failed() {
    cuts(Ends::Runner, &STEPS);
}

#[test]
fn a_start_whose_flow_worker_is_killed_asks_another_until_it_runs() {
    cuts(Ends::Worker, &STEPS);
}

/// A worker that goes before it said all a flow declares has the start refused.
#[test]
fn a_start_whose_flow_worker_is_killed_as_it_answers_is_refused() {
    cuts(Ends::Worker, &[Step::Answering]);
}

#[test]
fn a_start_whose_harness_driver_is_killed_asks_another_until_it_is_used() {
    cuts(Ends::Driver, &STEPS);
}

#[test]
fn a_start_whose_client_leaves_is_nowhere_or_goes_on_and_its_host_after_it() {
    cuts(Ends::Client, &STEPS);
}

/// A start asked for again is the one that goes: whoever asked again may leave it, and is answered
/// as it is where he stays, though whoever asked first has left.
#[test]
fn a_start_asked_for_again_is_left_by_who_asked_first() {
    for first_leaves in [false, true] {
        let mut home = Home::new();
        let mut clients = [home.client(), home.client()];
        let mut start = home.attaches(&mut clients[0], Some(ATTEMPT));
        start["idem"] = json!("once");
        let holding = home.holding(Step::Asked);
        std::fs::write(&holding, "").unwrap();
        let call =
            json!({"jsonrpc": "2.0", "id": "start", "method": "epic.start", "params": start});
        for client in &mut clients {
            client.send_raw(&call.to_string());
            home.reaches(Step::Asked);
        }
        let [first, again] = clients;
        let (leaves, mut stays) = if first_leaves {
            (first, again)
        } else {
            (again, first)
        };
        let end = leaves.reader.get_ref();
        end.shutdown(std::net::Shutdown::Both).unwrap();
        std::thread::sleep(Duration::from_millis(500));
        std::fs::remove_file(holding).unwrap();
        let said = within("it is not answered", || {
            Some(stays.read_json()).filter(|one| one["id"] == "start")
        });
        let mut other = home.client();
        let named = json!({"workspace": home.env.workspace, "attempt": ATTEMPT});
        if first_leaves {
            assert_eq!(said["error"]["code"], 409, "{said}");
            assert_eq!(other.does("runs.attempt", named)["state"], "absent");
            assert_eq!(home.runs(&mut other), Vec::<Value>::new());
        } else {
            assert_eq!(said["result"]["run"], 1, "{said}");
            assert_eq!(hears(&mut stays, "ended")["how"], "done");
            assert_eq!(home.runs(&mut other).len(), 1);
        }
        drop((leaves, stays));
        home.goes_on(&mut other);
    }
}
