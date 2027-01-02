//! Black-box tests of epics that run: a flow of the project, through the daemon and its runner to
//! what is told of it and kept.

mod common;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{self, hears, leaves, offered, tasked, waits};
use common::processes::{children, runs};
use common::pythons::{
    as_this_one, checked_out, installed, makes, python, ran, script, started_as, works,
};
use common::{IsolatedEnv, RpcClient, built, listener};

/// Where an epic is kept, by its name.
fn kept(env: &IsolatedEnv, name: &str) -> PathBuf {
    let kept = std::fs::read_dir(env.data.join("hmz/epics")).unwrap();
    let mut kept = kept.map(|one| one.unwrap().path().join(name));
    kept.find(|one| one.join("epic.jsonl").is_file())
        .expect("it is recorded")
}

/// The lines of the record of an epic, by its name.
fn record(env: &IsolatedEnv, name: &str) -> Vec<Value> {
    let said = std::fs::read_to_string(kept(env, name).join("epic.jsonl")).unwrap();
    said.lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect()
}

/// An epic ends as its flow does, or as it is stopped, which each client is told
/// and its record says.
#[test]
fn an_epic_ends_as_its_flow_does() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    for (task, how, kept, why) in [
        ("return", "done", "done", ""),
        ("raise", "crashed", "failed", "no such thing"),
        ("fail", "failed", "failed", "it could not"),
        ("wait", "stopped", "stopped", ""),
    ] {
        let number = client.does("epic.start", tasked(&env, &sub, task))["run"].clone();
        let epic = loop {
            let run = hears(&mut client, "run");
            // What is told of the run before may still come.
            if run["run"] == number
                && let Some(name) = run["epic"].as_str().filter(|one| !one.is_empty())
            {
                break name.to_owned();
            }
        };
        if task == "wait" {
            waits(&env);
            client.does("epic.stop", json!({"sub": sub}));
        }
        let ended = hears(&mut client, "ended");
        assert_eq!(ended["how"], how, "{task}: {ended}");
        let said = ended["why"].as_str().unwrap_or("");
        assert!(said.contains(why), "{task}: {ended}");
        let all = record(&env, &epic);
        let (began, last) = (&all[0], all.last().unwrap());
        assert_eq!(
            (&began["event"], &last["event"]),
            (&json!("began"), &json!("ended"))
        );
        assert_eq!(
            (&began["flow"], &began["task"]),
            (&json!("./tasked"), &json!(task))
        );
        assert_eq!(last["how"], kept, "{task}: {last}");
        assert!(
            all.iter().any(|one| one["event"] == "opened"),
            "{task}: {all:?}"
        );
    }
    leaves(&env, &mut client);
}

/// `host.log` of hmz-daemon(1): an epic that neither returned nor was stopped says there why, all a
/// client is told of it, by when it is told: its record has the class alone, and nobody may be
/// attached. One refused before it has a record says so in `daemon.log`.
#[test]
fn why_an_epic_failed_is_in_its_log() {
    let env = IsolatedEnv::new();
    // What one kind of machine takes to be brought up.
    let python = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
    let mut command = started_as(built().as_ref(), &env.cmd());
    command.env("HMZ_PYTHON", python);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    client.does("hosts.open", at.clone());
    let sub = client.does("epic.attach", at)["sub"].clone();
    let (mut epic, mut wrong) = (String::new(), Vec::new());
    for (what, how, why) in [
        ("return", "done", ""),
        ("raise", "crashed", "no such thing"),
        ("fail", "failed", "FlowNotFound: it could not"),
        ("absent", "failed", "double is not installed here"),
        ("small", "refused", "100000"),
        ("spent", "budget", "duration"),
        ("dies", "failed", "ended with status 3 before"),
        ("killed", "failed", "ended by signal 9 before"),
        ("wait", "stopped", ""),
    ] {
        let _ = std::fs::remove_file(env.workspace.join("tasked/waiting"));
        let waiting = ["spent", "killed", "wait"].contains(&what);
        let mut start = tasked(&env, &sub, if waiting { "wait" } else { what });
        match what {
            "absent" => start["agents"] = json!({"worker": "double/absent"}),
            "spent" => start["budget"] = json!({"duration": 4}),
            "small" => {
                let spec = env.workspace.join("tasked/spec.json");
                let said = std::fs::read_to_string(&spec).unwrap();
                let mut said: Value = serde_json::from_str(&said).unwrap();
                said["envs"] = json!([{
                    "name": "one", "required": true, "local": false, "capabilities": [],
                    "amounts": {"cpu_count": 100_000},
                }]);
                std::fs::write(spec, said.to_string()).unwrap();
                start["envs"] = json!({"one": format!("local{}", env.workspace.display())});
            }
            _ => {}
        }
        client.does("epic.start", start);
        // Refused before it has a record, it says why where the runner of none does.
        let is_kept = what != "small";
        if is_kept {
            epic = begun(&mut client, &epic);
        }
        if waiting {
            waits(&env);
        }
        match what {
            // SAFETY: the worker is of this test's own daemon.
            "killed" => unsafe {
                libc::kill(flows::worker(&env, &[]), libc::SIGKILL);
            },
            "wait" => {
                client.does("epic.stop", json!({"sub": sub}));
            }
            _ => {}
        }
        let ended = hears(&mut client, "ended");
        let told = ended["why"].as_str().unwrap_or("");
        let at = match is_kept {
            true => kept(&env, &epic).join("host.log"),
            false => env.runtime().join("hmz/daemon.log"),
        };
        let line = format!("the epic ended {how}: {told}\n");
        let until = Instant::now() + Duration::from_secs(if is_kept { 0 } else { 10 });
        let log = loop {
            let log = std::fs::read_to_string(&at).unwrap_or_default();
            if log.contains(&line) || Instant::now() >= until {
                break log;
            }
            std::thread::sleep(Duration::from_millis(20));
        };
        let is_said = match why {
            "" => !log.contains("the epic ended"),
            why => told.contains(why) && log.matches(&line).count() == 1,
        };
        if ended["how"] != how || !is_said {
            wrong.push(format!("{what}: {ended}, and its log: {log}"));
        }
    }
    assert!(wrong.is_empty(), "{}", wrong.join("\n"));
    leaves(&env, &mut client);
}

/// Each client is told once how an epic ended: as one whose budget is used up, or
/// as one that is done where its flow returns as it is stopped.
#[test]
fn each_client_is_told_once_how_an_epic_ended() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let mut clients = [(); 2].map(|()| {
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
        (client, sub)
    });
    let caught = json!("caught");
    for (task, seconds, how, kept, result) in [
        ("wait", 4, "budget", "stopped", &json!(null)),
        ("catch", 60, "done", "done", &caught),
    ] {
        let (client, sub) = &mut clients[0];
        let mut start = tasked(&env, sub, task);
        let _ = std::fs::remove_file(env.workspace.join("tasked/waiting"));
        start["budget"] = json!({"duration": seconds});
        let number = client.does("epic.start", start)["run"].clone();
        if task == "catch" {
            waits(&env);
            client.does("epic.stop", json!({"sub": sub}));
        }
        for (client, _) in &mut clients {
            let ended = hears(client, "ended");
            // Told twice, the one before would be the next.
            assert_eq!(ended["run"], number, "{task}: {ended}");
            assert_eq!(ended["how"], how, "{task}: {ended}");
            assert_eq!(&ended["result"], result, "{task}: {ended}");
        }
        let epics = env.data.join("hmz/epics");
        let all = walkdir::WalkDir::new(epics).into_iter().flatten();
        let all = all.filter(|one| one.file_name() == "epic.jsonl");
        let ends = all.map(|one| {
            let all = std::fs::read_to_string(one.path()).unwrap();
            serde_json::from_str::<Value>(all.lines().last().unwrap()).unwrap()
        });
        let ends: Vec<_> = ends.filter(|one| one["how"] == kept).collect();
        assert_eq!(ends.len(), 1, "{task}: {ends:?}");
    }
    let (client, _) = &mut clients[0];
    let more = std::iter::from_fn(|| client.next_soon());
    let more = more.filter(|one| one["params"]["message"]["type"] == "ended");
    assert_eq!(more.count(), 0);
    leaves(&env, client);
}

/// What a flow prints is told as it is, a line at a time, and what it or a program
/// it starts writes straight to its standard error is only kept, in the log beside the record of
/// its epic.
#[test]
fn what_is_written_past_a_flows_printing_is_kept_beside_its_record() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    client.does("epic.start", tasked(&env, &sub, "print"));
    let mut printed = Vec::new();
    loop {
        let one = client.next().map(|said| said["params"]["message"].clone());
        match one.as_ref().and_then(|one| one["type"].as_str()) {
            Some("printed") => printed.push(one.unwrap()["text"].clone()),
            Some("ended") => break,
            _ => {}
        }
    }
    assert_eq!(printed.len(), 3);
    assert_eq!(printed[..2], [json!("  said \t"), json!("")]);
    assert_eq!(printed[2], json!("x".repeat(70_000)));
    let kept = std::fs::read_dir(env.data.join("hmz/epics")).unwrap();
    let mut kept =
        kept.flat_map(|one| std::fs::read_dir(one.unwrap().path()).into_iter().flatten());
    let log =
        kept.find_map(|one| std::fs::read_to_string(one.unwrap().path().join("host.log")).ok());
    let log = log.expect("there is a log beside the record");
    assert!(
        log.contains("written\n") && log.contains("by another\n"),
        "{log}"
    );
    assert!(!log.contains("said"), "{log}");
    leaves(&env, &mut client);
}

/// REQ-DAEMON-013: an epic runs on a CLI somebody added, given to its role by name.
/// Its records have that name, and its flow the harness of the protocol it speaks; and what it kept
/// is gone on with by the epic that picks it up.
#[test]
fn an_epic_runs_on_a_cli_somebody_added() {
    let env = IsolatedEnv::new();
    let clis = "[clis]\nmine = [\"mine\", \"--acp\"]\n";
    common::drivers::settings(&env, clis);
    let mut given = tasked(&env, &json!(null), "raise");
    given["agents"]["worker"] = json!("mine/m");
    let (at, drivers) = (
        env.workspace.join("tasked"),
        env.data.join("hmz/harnessdrivers"),
    );
    std::fs::rename(drivers.join("double"), drivers.join("acp")).unwrap();
    let manifest = drivers.join("acp/hmz.toml");
    let said = std::fs::read_to_string(&manifest).unwrap();
    std::fs::write(&manifest, said.replace("id = \"double\"", "id = \"acp\"")).unwrap();
    let reads = |at: PathBuf| std::fs::read_to_string(at).unwrap();
    let spec = reads(at.join("spec.json"));
    let spec = spec.replace("\"resumable\":false", "\"resumable\":true");
    std::fs::write(at.join("spec.json"), spec).unwrap();
    for mark in ["efforts", "keeps"] {
        std::fs::write(at.join(mark), "").unwrap();
    }
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    given["sub"] = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    let mut runs = |given: &Value| {
        let number = client.does("epic.start", given.clone())["run"].clone();
        let epic = loop {
            let run = hears(&mut client, "run");
            if run["run"] == number
                && let Some(name) = run["epic"].as_str().filter(|one| !one.is_empty())
            {
                break name.to_owned();
            }
        };
        (epic, hears(&mut client, "ended")["how"].clone())
    };
    let json = |text: &str| serde_json::from_str::<Value>(text).unwrap();
    let kept_under = |epic: &str, name: &str| {
        let all = std::fs::read_dir(env.data.join("hmz/epics")).unwrap();
        let mut all = all.map(|one| one.unwrap().path().join(epic).join(name));
        reads(all.find(|one| one.is_file()).unwrap())
    };

    let (first, how) = runs(&given);
    assert_eq!(how, "crashed");
    let journal = kept_under(&first, "resume.jsonl");
    let session = journal.lines().map(json);
    let mut session = session.filter(|one| one["t"] == "session");
    let session = session.next_back().unwrap();
    assert_eq!(session["harness"], "acp", "{session}");
    let began = &record(&env, &first)[0];
    assert_eq!(began["agents"][0]["backend"], "mine", "{began}");
    let agent = json(&reads(at.join("agent.json")));
    assert_eq!(agent["harness"], "acp", "{agent}");
    let refused = json(&reads(at.join("effort.json")));
    let why = "worker: no per-turn reasoning effort";
    assert_eq!(refused["error"]["message"], why, "{refused}");
    let kept = json(&reads(at.join("kept.json")));
    assert_eq!(kept["harness"], "acp", "{kept}");

    (given["task"], given["resume"]) = (json!("return"), json!(first));
    let (second, how) = runs(&given);
    assert_eq!(how, "done", "{:?}", record(&env, &second));
    let heard = reads(drivers.join("acp/heard.jsonl"));
    let opened = heard.lines().map(json);
    let mut opened = opened.filter(|one| one["method"] == "session.open");
    let opened = opened.next_back().unwrap()["params"].clone();
    assert_eq!(opened["agent"]["harness"], "mine");
    assert_eq!(
        (&opened["carry_on"]["harness"], &opened["carry_on"]["id"]),
        (&json!("mine"), &kept["id"])
    );
    leaves(&env, &mut client);
}

/// A flow is loaded once, by the runner, which runs it in the worker that said what
/// it declares; and once more by the daemon where its start is to be remembered.
#[test]
fn an_epic_runs_where_its_flow_was_asked() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    let mut start = tasked(&env, &sub, "return");
    // One elsewhere in the workspace, by its path.
    let offered = offered(&env);
    start["flow"] = json!("./flows/tasked");
    for (remember, loaded) in [(false, 1), (true, 2)] {
        start["remember"] = json!(remember);
        client.does("epic.start", start.clone());
        assert_eq!(hears(&mut client, "ended")["how"], "done");
        let started = std::fs::read_to_string(offered.join("workers")).unwrap();
        let count = started.lines().count();
        assert_eq!(count, loaded, "remember {remember}: {started}");
        for kept in ["workers", "heard.jsonl"] {
            std::fs::remove_file(offered.join(kept)).unwrap();
        }
    }
    leaves(&env, &mut client);
}

/// The name of the epic that begins after another, which is still said of its host.
fn begun(client: &mut RpcClient, after: &str) -> String {
    loop {
        let name = hears(client, "run")["epic"].clone();
        if let Some(name) = name.as_str().filter(|one| !one.is_empty() && *one != after) {
            return name.to_owned();
        }
    }
}

/// Puts text in the program of the installed harness double, before a line of it.
fn patches(env: &IsolatedEnv, before: &str, text: &str) {
    let program = env.data.join("hmz/harnessdrivers/double/harness_driver.py");
    let said = std::fs::read_to_string(&program).unwrap();
    assert_eq!(said.matches(before).count(), 1);
    let said = said.replace(before, &format!("{text}{before}"));
    std::fs::write(program, said).unwrap();
}

/// `host.log` of hmz-daemon(1): what a harness driver prints while an epic runs is
/// in the log of that epic alone, though one process serves every epic of the runner, and was
/// started before the first had a record.
#[test]
fn what_a_driver_prints_is_in_the_log_of_its_epic() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let sub = client.does("epic.attach", json!({"workspace": env.workspace}))["sub"].clone();
    let mut logs = Vec::new();
    let mut epic = String::new();
    let mut start = tasked(&env, &sub, "");
    let turn = "                turns[number] = whose =";
    let prints = "                print('heard', params['prompt'], os.getpid(), \
                  file=sys.stderr, flush=True)\n";
    patches(&env, turn, prints);
    for (task, how) in [("return", "done"), ("raise", "crashed")] {
        start["task"] = json!(task);
        client.does("epic.start", start.clone());
        epic = begun(&mut client, &epic);
        assert_eq!(hears(&mut client, "ended")["how"], how);
        logs.push(kept(&env, &epic).join("host.log"));
    }
    logs.push(env.runtime().join("hmz/daemon.log"));
    // Whose turn was heard, by which process, as each log says.
    let says = || -> Vec<Vec<(String, String)>> {
        let said = logs.iter().map(std::fs::read_to_string);
        let said = said.map(Result::unwrap_or_default);
        said.map(|said| {
            let heard = said.lines().filter(|one| one.starts_with("heard "));
            let words = heard.map(|one| one.rsplit_once(' ').unwrap());
            words
                .map(|(turn, pid)| (turn.to_owned(), pid.to_owned()))
                .collect()
        })
        .collect()
    };
    let until = Instant::now() + Duration::from_secs(10);
    while says().iter().flatten().count() < 2 && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(20));
    }
    let said = says();
    let turns: Vec<Vec<&str>> = said
        .iter()
        .map(|log| log.iter().map(|one| one.0.as_str()).collect())
        .collect();
    let own = [vec!["heard echo return"], vec!["heard echo raise"], vec![]];
    assert_eq!(turns, own);
    assert_eq!(said[0][0].1, said[1][0].1, "another process served each");
    leaves(&env, &mut client);
}

/// The flow of a repository, named by its id, which the daemon leaves to its runner to check: the
/// user's git is sent to a directory for it. Its worker finds a file by each of these names beside
/// it, and keeps its notes in [`flow_notes`], made empty.
fn fetched(env: &IsolatedEnv, marks: &[&str]) -> String {
    tasked(env, &json!(null), "return");
    let srv = env.tmp.path().canonicalize().unwrap().join("srv");
    let at = srv.join("team/tasked");
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::rename(env.workspace.join("tasked"), &at).unwrap();
    for mark in marks {
        std::fs::write(at.join(mark), "").unwrap();
    }
    let who = ["-c", "user.name=x", "-c", "user.email=x@example"];
    for said in [
        &["init", "--quiet"][..],
        &["add", "."],
        &["commit", "--quiet", "-m", "x"],
    ] {
        let mut git = Command::new("git");
        git.arg("-C").arg(&at).args(who).args(said);
        git.env("GIT_CONFIG_GLOBAL", "/dev/null");
        assert!(git.status().unwrap().success());
    }
    let settings = env.config.join("git/config");
    let mut said = std::fs::read_to_string(&settings).unwrap_or_default();
    said += &format!(
        "[url \"file://{}/\"]\n\tinsteadOf = https://git.example/\n",
        srv.display()
    );
    std::fs::write(settings, said).unwrap();
    let noted = flow_notes(env);
    let _ = std::fs::remove_dir_all(&noted);
    std::fs::create_dir_all(&noted).unwrap();
    "git.example/team/tasked".to_owned()
}

/// Where the worker of a flow named by an id keeps its notes, as its checkout is written by nobody.
fn flow_notes(env: &IsolatedEnv) -> PathBuf {
    env.tmp.path().join("notes")
}

/// A daemon whose workers keep their notes in [`flow_notes`].
fn noting(env: &IsolatedEnv) -> common::DaemonGuard {
    let mut command = env.cmd();
    command.env("FLOW_NOTES", flow_notes(env));
    env.spawns(command)
}

/// The worker started for the flow of a repository, once it is.
fn fetched_worker(env: &IsolatedEnv) -> i32 {
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        let all = walkdir::WalkDir::new(env.tmp.path());
        let mut all = all.into_iter().filter_map(Result::ok);
        let kept = all.find(|one| one.file_name() == "workers");
        let said = kept.and_then(|one| std::fs::read_to_string(one.path()).ok());
        if let Some(pid) = said.and_then(|said| said.trim().parse().ok()) {
            return pid;
        }
        assert!(Instant::now() < until, "no worker was started");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// Waits until a runner has gone, which is to leave no worker, nor to kill it before its time.
fn goes_after(runner: i32, worker: i32) {
    let began = Instant::now();
    while runs(runner) {
        assert!(began.elapsed().as_secs() < 45, "the runner did not go");
        std::thread::sleep(Duration::from_millis(20));
    }
    if runs(worker) {
        // SAFETY: it is what this test had started.
        unsafe { libc::kill(worker, libc::SIGKILL) };
        panic!("the worker is left behind");
    }
    let took = began.elapsed().as_secs();
    assert!(took >= 15, "the worker was not given its time: {took} s");
}

/// A runner that is told to go while it loads a flow with these marks, whose worker goes no further.
fn goes_as_it_loads(marks: &[&str]) {
    let env = IsolatedEnv::new();
    let flow = fetched(&env, marks);
    let _daemon = noting(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": "exec:a"});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = json!({"sub": sub, "flow": flow, "agents": {"worker": "double/m"},
        "budget": {"duration": 60}});
    let start = json!({"jsonrpc": "2.0", "id": 99, "method": "epic.start", "params": start});
    client.send_raw(&start.to_string());
    let worker = fetched_worker(&env);
    // SAFETY: the runner is of this test's own daemon.
    unsafe { libc::kill(runner, libc::SIGTERM) };
    goes_after(runner, worker);
}

/// A runner that closes ends the worker of a flow that goes no further as it is
/// loaded, and goes after it.
#[test]
fn a_runner_that_closes_leaves_no_worker_that_hangs() {
    goes_as_it_loads(&["hangs"]);
}

/// So it does where that takes long, as each is stopped before any is killed and
/// there is always another. One that is only stopped would stand there for good.
#[test]
fn a_runner_that_closes_leaves_no_worker_only_stopped() {
    goes_as_it_loads(&["crowds", "hangs"]);
}

/// The file a hanging driver is noted in by its line, `<parent> <driver> <what it started>`: all of
/// them end with the test, the daemon's own too, which a daemon that is killed cannot end.
struct Hanging(PathBuf);

impl Hanging {
    fn started(&self, is_of: impl Fn(i32) -> bool) -> Vec<i32> {
        let all = std::fs::read_to_string(&self.0).unwrap_or_default();
        let all = all.lines().map(|one| {
            let pids = one.split(' ').map(|one| one.parse().unwrap());
            pids.collect::<Vec<i32>>()
        });
        let all = all.filter(|one| is_of(one[0]));
        all.flat_map(|one| one[1..].to_vec()).collect()
    }
}

impl Drop for Hanging {
    fn drop(&mut self) {
        for one in self.started(|_| true) {
            // SAFETY: it is what this test had started.
            unsafe { libc::kill(one, libc::SIGKILL) };
        }
    }
}

/// A runner whose host stays open lets go of the process of a harness driver that no
/// session has used for a minute, and the next epic starts another.
#[test]
fn a_runner_lets_go_of_a_driver_nobody_uses() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let drivers = || {
        let mut all = children(runner);
        all.retain(|one| one.1.contains("harness_driver.py"));
        all.into_iter().map(|one| one.0).collect::<Vec<_>>()
    };
    client.does("epic.start", start.clone());
    assert_eq!(hears(&mut client, "ended")["how"], "done");
    let first = drivers();
    assert_eq!(first.len(), 1, "{first:?}");
    let until = Instant::now() + Duration::from_secs(90);
    while !drivers().is_empty() {
        assert!(Instant::now() < until, "its process is kept");
        std::thread::sleep(Duration::from_millis(200));
    }
    assert!(runs(runner));
    client.does("epic.start", start);
    assert_eq!(hears(&mut client, "ended")["how"], "done");
    let next = drivers();
    assert!(next.len() == 1 && next != first, "{first:?} {next:?}");
    leaves(&env, &mut client);
}

/// REQ-DAEMON-026: a runner that goes leaves no harness driver, nor what that started in its
/// process group, though both the worker of a flow that is being loaded and the driver of an epic
/// before it hang: each is given its time beside the other.
#[test]
fn req_daemon_026_a_runner_that_closes_leaves_no_driver_that_hangs() {
    let env = IsolatedEnv::new();
    let hanging = Hanging(env.data.join("hmz/harnessdrivers/double/pids"));
    std::fs::create_dir_all(flow_notes(&env)).unwrap();
    let _daemon = noting(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let hangs = "    import subprocess\n    started = subprocess.Popen(['sleep', '600'])\n    \
                 with Path(__file__).with_name('pids').open('a') as pids:\n        \
                 pids.write(f'{os.getppid()} {os.getpid()} {started.pid}\\n')\n";
    patches(
        &env,
        "    with Path(__file__).with_name(\"heard.jsonl\")",
        hangs,
    );
    let ending = "    with contextlib.suppress(OSError):\n        \
                  lingers, last = Path(__file__).with_name(\"lingers\")";
    patches(&env, ending, "    time.sleep(600)\n");
    client.does("epic.start", start);
    hears(&mut client, "ended");
    let pids = hanging.started(|parent| parent == runner);
    assert!(!pids.is_empty() && pids.iter().all(|one| runs(*one)));

    std::fs::remove_dir_all(env.workspace.join("tasked")).unwrap();
    let flow = fetched(&env, &["hangs"]);
    let start = json!({"sub": sub, "flow": flow, "agents": {"worker": "double/m"},
        "budget": {"duration": 60}});
    let start = json!({"jsonrpc": "2.0", "id": 99, "method": "epic.start", "params": start});
    client.send_raw(&start.to_string());
    let worker = fetched_worker(&env);
    let mut other = RpcClient::connect(&env.sock());
    other.hello();
    other.does("hosts.stop", at);
    goes_after(runner, worker);
    let until = Instant::now() + Duration::from_secs(2);
    while pids.iter().any(|one| runs(*one)) && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(20));
    }
    let left: Vec<i32> = pids.into_iter().filter(|one| runs(*one)).collect();
    assert!(left.is_empty(), "left behind: {left:?}");
}

/// A runner whose start was refused goes by itself once nobody is there, after
/// the worker that was kept for it and does not go.
#[test]
fn a_runner_that_refused_a_start_leaves_no_worker() {
    let env = IsolatedEnv::new();
    let flow = fetched(&env, &["lingers"]);
    let _daemon = noting(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": "exec:a"});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = json!({"sub": sub, "flow": flow, "agents": {"nobody": "double/m"},
        "budget": {"duration": 60}});
    let began = Instant::now();
    let said = client.call("epic.start", start);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("nobody"), "{said}");
    assert!(began.elapsed().as_secs() < 15, "the answer waits for it");
    let worker = fetched_worker(&env);
    drop(client);
    goes_after(runner, worker);
}

/// INV-DAEMON-007: a flow runs in its worker, and none of it, nor of what runs it, is in the
/// memory of the runner or the daemon.
#[cfg(target_os = "linux")]
#[test]
fn inv_daemon_007_no_flow_runs_in_the_daemon() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"]
        .as_u64()
        .unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    client.does("epic.start", tasked(&env, &sub, "wait"));
    waits(&env);
    let worker = flows::worker(&env, &[]);
    let worker = u64::try_from(worker).unwrap();
    let maps = |pid: u64| std::fs::read_to_string(format!("/proc/{pid}/maps")).unwrap();
    assert!(maps(worker).contains("python"));
    for pid in [runner, u64::from(daemon.0.id())] {
        assert_ne!(pid, worker);
        for code in ["python", "tasked", ".py"] {
            assert!(!maps(pid).contains(code), "{pid} maps {code}");
        }
    }
    client.does("epic.stop", json!({"sub": sub}));
    hears(&mut client, "ended");
}

/// A runner told to go waits for the worker of a running epic,
/// and then for the epic to say in its record how it ended.
#[test]
fn a_runner_that_goes_has_its_epic_recorded_to_its_end() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "wait");
    std::fs::write(env.workspace.join("tasked/lingers"), "").unwrap();
    client.does("epic.start", start);
    waits(&env);
    let epic = begun(&mut client, "");
    let worker = flows::worker(&env, &[]);
    // SAFETY: the runner is of this test's own daemon.
    unsafe { libc::kill(runner, libc::SIGTERM) };
    goes_after(runner, worker);
    let last = record(&env, &epic).pop().unwrap();
    assert_eq!(
        (&last["event"], &last["how"]),
        (&json!("ended"), &json!("stopped"))
    );
}

/// openrpc.json, `hosts.status`: a slot no host holds is 404. The host of an epic stopped with nobody
/// attached goes in its own time once the epic has ended: until then it says that it is idle, and
/// from then on it is not found, while the epic is listed all along.
#[test]
fn a_host_nobody_is_attached_to_goes_once_its_epic_is_stopped() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    client.does("epic.start", tasked(&env, &sub, "wait"));
    waits(&env);
    let epic = begun(&mut client, "");
    client.does("epic.stop", json!({"sub": sub}));
    client.does("epic.detach", json!({"sub": sub}));

    let (mut seen, until) = (Vec::new(), Instant::now() + Duration::from_secs(60));
    while seen.last().is_none_or(|one| one != "gone") || runs(runner) {
        assert!(Instant::now() < until, "{seen:?}");
        let runs = client.does("runs.list", json!({"workspace": env.workspace}))["runs"].clone();
        assert_eq!(runs[0]["name"], json!(epic), "{seen:?}: {runs}");
        let said = client.call("hosts.status", at.clone());
        let state = if let Some(status) = said.get("result") {
            if status["state"] == "idle" {
                assert_eq!(status["ended"]["how"], "stopped", "{status}");
            }
            // One that is going says nothing of itself any more.
            status["state"].as_str().unwrap_or("silent").to_owned()
        } else {
            assert_eq!(said["error"]["code"], 404, "{said}");
            "gone".to_owned()
        };
        if seen.last() != Some(&state) {
            seen.push(state);
        }
    }
    let order = ["running", "stopping", "idle", "silent", "gone"];
    let met = seen.iter().map(|one| order.iter().position(|is| is == one));
    assert!(met.is_sorted(), "{seen:?}");
    assert_eq!(record(&env, &epic).pop().unwrap()["how"], "stopped");
}

/// Stops a process of this test's, and waits until it stands still: every thread of it, where the
/// system says how each is.
fn halts(pid: i32) {
    // SAFETY: a plain system call, on what the daemon of this test started.
    unsafe { libc::kill(pid, libc::SIGSTOP) };
    let still = || match std::fs::read_dir(format!("/proc/{pid}/task")) {
        Ok(tasks) => tasks.flatten().all(|task| {
            // One that is not there any more does nothing either.
            let said = std::fs::read_to_string(task.path().join("stat"));
            said.map_or(true, |said| {
                said.rsplit(") ").next().unwrap().starts_with('T')
            })
        }),
        Err(_) => {
            let asked = ["-o", "state=", "-p", &pid.to_string()];
            let said = Command::new("ps").args(asked).output().unwrap();
            said.stdout.trim_ascii().starts_with(b"T")
        }
    };
    let until = Instant::now() + Duration::from_secs(20);
    while !still() {
        assert!(Instant::now() < until, "it was not stopped");
        std::thread::sleep(Duration::from_millis(1));
    }
}

/// A start is nowhere only where every host of the workspace has said so. While
/// one does not answer it is not known where the start is, or a client would make it again.
#[test]
fn a_start_is_not_absent_while_a_host_is_silent() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let runner = client.does(
        "hosts.open",
        json!({"workspace": env.workspace, "slot": ""}),
    );
    let runner = i32::try_from(runner["pid"].as_i64().unwrap()).unwrap();
    let mut find = || {
        let asked = json!({"workspace": env.workspace, "attempt": "attempt-one"});
        client.call("runs.attempt", asked)["result"].clone()
    };
    let absent = json!({"state": "absent", "epic": "", "why": ""});
    assert_eq!(find(), absent);
    halts(runner);
    let silent = find();
    // SAFETY: as above.
    unsafe { libc::kill(runner, libc::SIGCONT) };
    let why = "the host of the workspace does not answer";
    assert_eq!(silent, json!({"state": "unknown", "epic": "", "why": why}));
    assert_eq!(find(), absent);
}

/// Has a directory hold a `hmz-flowrt-worker`, which does as the worker double does.
fn worker(bin: &Path) {
    script(&bin.join("hmz-flowrt-worker"), &works(bin));
}

/// Starts an epic of a flow by a daemon whose `PATH` begins with a directory, and holds the Python
/// this test has: that of macOS itself is too old for the doubles. Answers how it ended, or why it
/// did not start.
fn ends(env: &IsolatedEnv, on_path: &Path, mut command: Command, runs: &str) -> Value {
    let pythons = env.tmp.path().join("pythons");
    script(&pythons.join("python3"), &as_this_one("python3 \"$@\""));
    let path = [on_path, &pythons].map(|one| one.display().to_string());
    let path = format!("{}:/usr/local/bin:/usr/bin:/bin", path.join(":"));
    // A shell that says nothing of the environment to take.
    command.env("PATH", path).env("SHELL", "/usr/bin/false");
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    let asked = tasked(env, &sub, "return");
    let manifest = env.workspace.join("tasked/hmz.toml");
    let text = std::fs::read_to_string(&manifest).unwrap();
    let before = r#"["python3", "flow_worker.py"]"#;
    assert!(text.contains(before));
    std::fs::write(manifest, text.replace(before, runs)).unwrap();
    let said = client.call("epic.start", asked);
    let ended = if said.get("error").is_some() {
        said
    } else {
        hears(&mut client, "ended")
    };
    leaves(env, &mut client);
    ended
}

/// The command of a flow run by the worker Humanize brings.
const OURS: &str = r#"["hmz-flowrt-worker", "--package", "."]"#;

/// A home, the directory of the interpreter `HMZ_PYTHON` is to name, the one `PATH` is to begin
/// with, and a daemon told the first.
fn homes() -> (IsolatedEnv, PathBuf, PathBuf, Command) {
    let env = IsolatedEnv::new();
    let (named, on_path) = (env.tmp.path().join("named"), env.tmp.path().join("other"));
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", named.join("python3"));
    (env, named, on_path, command)
}

/// Its command is started by the coganchor
/// controller, in its directory, and calls back on a socket of coganchor's. It has the daemon's
/// environment, and reads and writes the files of its user.
#[test]
fn a_flow_here_is_run_by_the_coganchor_controller() {
    let env = IsolatedEnv::new();
    let mut command = env.cmd();
    command.env("MINE", "of the daemon");
    let daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": ""});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "wait");
    std::fs::write(env.tmp.path().join("theirs"), "a file of theirs").unwrap();
    let flow = env.workspace.join("tasked");
    let before = "printf '%s\\n' \"$PWD\" \"$HMZ_FLOW_CALLBACK\" \"$MINE\" \"$(cat ~/theirs)\" \
                  > ~/seen.$$";
    runs_after(&flow, before, "python3 flow_worker.py");
    client.does("epic.start", start);
    waits(&env);
    let worker = flows::worker(&env, &[]);
    let seen = lines(&env.tmp.path().join(format!("seen.{worker}")));
    assert_eq!(seen[0], flow.canonicalize().unwrap().to_str().unwrap());
    let (_, socket) = seen[1].split_once(':').unwrap();
    let listens = listener(Path::new(socket)).unwrap();
    let anchor = listener(&env.runtime().join("hmz/coganchor.sock"));
    let of_ours = [runner.unwrap(), i64::from(daemon.0.id())];
    assert!(anchor.is_some() && !of_ours.contains(&i64::from(listens)));
    assert_eq!(seen[2..], ["of the daemon", "a file of theirs"]);
    client.does("epic.stop", json!({"sub": sub}));
    hears(&mut client, "ended");
    leaves(&env, &mut client);
    assert!(!runs(worker));
}

/// The worker Humanize brings, which a flow of format 1 names, is the interpreter
/// `HMZ_PYTHON` names, and no script of its name: which Python one would run on is not known.
#[test]
fn the_worker_of_humanize_is_the_python_named() {
    let (env, named, on_path, command) = homes();
    let bin = env.tmp.path().join("bin");
    python(&named);
    let scripts = [env.tmp.path().join("beside"), bin.clone(), on_path.clone()];
    for one in &scripts {
        worker(one);
    }
    // The one beside the interpreter writes elsewhere than that does.
    std::fs::rename(
        scripts[0].join("hmz-flowrt-worker"),
        named.join("hmz-flowrt-worker"),
    )
    .unwrap();
    let ended = ends(&env, &on_path, installed(&bin, &command), OURS);
    assert_eq!(ended["how"], "done", "{ended}");
    let with = "-Pm hmz.flows.worker --package .";
    assert_eq!(ran(&named).as_deref(), Some(with));
    for one in &scripts {
        assert_eq!(ran(one), None, "{}", one.display());
    }
}

/// Where none is named it runs in an environment the daemon makes, and on no Python that is here with
/// the package in it: neither that beside the daemon nor that beside the `hmz` on `PATH`.
#[test]
fn the_worker_of_humanize_has_an_environment_where_no_python_is_named() {
    let (env, _, on_path, command) = homes();
    let within = |name: &str| env.tmp.path().join(name);
    let (bin, tool, made) = (within("bin"), within("tool"), within("made"));
    python(&bin);
    python(&tool);
    script(&tool.join("hmz"), "");
    makes(&on_path, &made);
    std::os::unix::fs::symlink(tool.join("hmz"), on_path.join("hmz")).unwrap();
    let mut command = installed(&bin, &command);
    command.env_remove("HMZ_PYTHON");
    let ended = ends(&env, &on_path, command, OURS);
    assert_eq!(ended["how"], "done", "{ended}");
    let with = "-Pm hmz.flows.worker --package .";
    assert_eq!(ran(&made).as_deref(), Some(with));
    assert_eq!((ran(&bin), ran(&tool)), (None, None));
}

/// A file of that name in the flow's own directory is the flow's own worker.
#[test]
fn a_worker_of_the_flow_itself_is_its_own() {
    let (env, named, on_path, command) = homes();
    python(&named);
    let own = env.workspace.join("tasked");
    worker(&own);
    let ended = ends(&env, &on_path, command, OURS);
    assert_eq!(ended["how"], "done", "{ended}");
    assert_eq!(ran(&own).as_deref(), Some("--package ."));
    assert_eq!(ran(&named), None);
}

/// With no usable interpreter such a flow is refused, saying which were tried, and
/// is run by no worker beside the daemon or on `PATH`.
#[test]
fn no_worker_with_no_python_found() {
    let (env, named, on_path, command) = homes();
    let bin = env.tmp.path().join("bin");
    worker(&bin);
    worker(&on_path);
    let ended = ends(&env, &on_path, installed(&bin, &command), OURS);
    let why = ended["error"]["message"].as_str().unwrap_or_default();
    let tried = named.join("python3").display().to_string();
    assert!(why.contains(&tried), "{ended}");
    assert_eq!((ran(&bin), ran(&on_path)), (None, None));
}

/// Any other program a flow names is its own or on `PATH`: the `python3` beside the daemon is
/// Humanize's.
#[test]
fn a_flow_that_names_python_is_not_run_on_that_of_humanize() {
    let (env, _, on_path, command) = homes();
    let bin = env.tmp.path().join("bin");
    script(&bin.join("python3"), "exit 1");
    let runs = r#"["python3", "flow_worker.py"]"#;
    let ended = ends(&env, &on_path, installed(&bin, &command), runs);
    assert_eq!(ended["how"], "done", "{ended}");
}

/// Has the worker of the flow of a test, and what it keeps, be outside the flow's directory, which
/// is then as it was. `before` is run in a shell first. Answers where that is.
fn apart(env: &IsolatedEnv, before: &str) -> PathBuf {
    let (flow, own) = (env.workspace.join("tasked"), env.tmp.path().join("own"));
    std::fs::create_dir(&own).unwrap();
    for one in ["flow_worker.py", "spec.json", "params.json"] {
        std::fs::rename(flow.join(one), own.join(one)).unwrap();
    }
    let worker = own.join("flow_worker.py");
    runs_after(&flow, before, &format!("python3 '{}'", worker.display()));
    own
}

/// Has a package run some lines of shell, and then its program.
fn runs_after(package: &Path, before: &str, program: &str) {
    let manifest = package.join("hmz.toml");
    let text = std::fs::read_to_string(&manifest).unwrap();
    let line = text.lines().find(|one| one.starts_with("command = "));
    let runs = json!(["/bin/sh", "-c", format!("{before}\nexec {program}")]);
    let text = text.replace(line.unwrap(), &format!("command = {runs}"));
    std::fs::write(manifest, text).unwrap();
}

/// What `flows.check` is asked for a start.
fn checking(env: &IsolatedEnv, start: &Value) -> Value {
    let mut asked = start.clone();
    let check = asked.as_object_mut().unwrap();
    check.retain(|name, _| name != "sub" && name != "task");
    check.insert("workspace".into(), json!(env.workspace));
    asked
}

fn lines(at: &Path) -> Vec<String> {
    let all = std::fs::read_to_string(at).unwrap_or_default();
    all.lines().map(str::to_owned).collect()
}

/// How many epics are recorded.
fn recorded(env: &IsolatedEnv) -> usize {
    let all = walkdir::WalkDir::new(env.data.join("hmz/epics")).into_iter();
    let all = all.filter_map(Result::ok);
    all.filter(|one| one.file_name() == "epic.jsonl").count()
}

/// A start asks its flow what it declares once, in the worker it runs in, though a check was just
/// before it. What has changed since is seen, and a start refused for it leaves no record.
#[test]
fn a_start_after_its_check_starts_the_worker_it_runs_in_alone() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let asked = checking(&env, &start);
    let asking = env.tmp.path().join("asking");
    let own = apart(&env, &notes("worker", &asking));
    let started = || lines(&own.join("workers")).len();
    client.does("flows.check", asked.clone());
    assert_eq!(started(), 1);
    client.does("epic.start", start.clone());
    assert_eq!(hears(&mut client, "ended")["how"], "done");
    let own_daemon = daemon.0.id();
    let all = lines(&asking);
    assert_eq!((started(), recorded(&env)), (2, 1), "{own_daemon} {all:?}");

    let was = std::fs::read_to_string(own.join("spec.json")).unwrap();
    let now = was.replace("\"name\":\"worker\"", "\"name\":\"other\"");
    assert_ne!(was, now);
    for in_the_flow in [false, true] {
        std::fs::write(own.join("spec.json"), &was).unwrap();
        client.does("flows.check", asked.clone());
        let before = started();
        std::fs::write(own.join("spec.json"), &now).unwrap();
        if in_the_flow {
            std::fs::write(env.workspace.join("tasked/new.py"), "").unwrap();
        }
        let said = client.call("epic.start", start.clone());
        assert_eq!(said["error"]["code"], 409, "{in_the_flow}: {said}");
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains("worker"), "{in_the_flow}: {said}");
        let all = lines(&asking);
        let checking = format!("worker {own_daemon} ");
        let of = &all[before..];
        assert!(
            of.len() == 1 && !of[0].starts_with(&checking),
            "{own_daemon} {all:?}"
        );
        assert_eq!(recorded(&env), 1);
    }

    // Nor is a start refused for what was declared then, where that has changed unseen.
    std::fs::write(own.join("spec.json"), &was).unwrap();
    client.does("flows.check", asked.clone());
    std::fs::write(own.join("spec.json"), &now).unwrap();
    let mut start = start.clone();
    start["agents"] = json!({"other": start["agents"]["worker"]});
    client.does("epic.start", start);
}

/// A check says what a start would be told now: its flow is asked each time, as what it answers may
/// have changed where none of its files has. So is a start.
#[test]
fn a_flow_that_stands_as_it_was_is_asked_again() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let asked = checking(&env, &start);
    let own = apart(&env, "");
    client.does("flows.check", asked.clone());

    let kept = |name: &str| std::fs::read_to_string(own.join(name)).unwrap();
    let (params, spec) = (kept("params.json"), kept("spec.json"));
    let gone = json!({"refused": [{"path": ["plan"], "message": "is no file"}]});
    let other = spec.replace("\"name\":\"worker\"", "\"name\":\"other\"");
    for (name, was, now, why) in [
        ("params.json", &params, &gone.to_string(), "refused"),
        ("spec.json", &spec, &other, "worker"),
    ] {
        std::fs::write(own.join(name), now).unwrap();
        for (method, given, code) in [("epic.start", &start, 409), ("flows.check", &asked, 400)] {
            let said = client.call(method, given.clone());
            assert_eq!(said["error"]["code"], code, "{method} {name}: {said}");
            let told = said["error"]["message"].as_str().unwrap();
            assert!(told.contains(why), "{method} {name}: {said}");
        }
        assert_eq!(recorded(&env), 0);
        std::fs::write(own.join(name), was).unwrap();
        client.does("flows.check", asked.clone());
    }
}

/// A flow of the worker Humanize brings, that returns its task.
const RETURNS: &str = "\
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    pass


class Envs(EnvCollection):
    pass


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def main(task, *, agents, envs, params, ctx):
    return task
";

/// How many interpreters it takes to check a flow and to start it, again and again:
/// one to say what it is, once in the daemon and once in the runner, one that waits in each, and one
/// for each check or start. Those of the drivers, which last, are not counted.
#[test]
fn each_check_and_each_start_costs_one_interpreter() {
    let env = IsolatedEnv::new();
    let (python, log) = (env.tmp.path().join("python3"), env.tmp.path().join("log"));
    let own = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
    let notes = "case \"$1\" in -Pm) what=$2 ;; *) what=asks ;; esac";
    let text = format!(
        "{notes}\necho \"$what\" >> '{}'\nexec '{own}' \"$@\"",
        log.display()
    );
    script(&python, &text);
    let flow = env.workspace.join("returns");
    std::fs::create_dir(&flow).unwrap();
    let manifest = "format = \"0\"\ntype = \"flow\"\nid = \"returns\"\nname = \"returns\"\n\
                    [entries.main]\nfunction = \"__init__:main\"\n";
    std::fs::write(flow.join("hmz.toml"), manifest).unwrap();
    std::fs::write(flow.join("__init__.py"), RETURNS).unwrap();
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", &python);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();

    let started = || {
        let mut all = lines(&log);
        all.retain(|one| one != "hmz.drivers");
        all.sort_unstable();
        all
    };
    let costs = |processes: usize, workers: usize| {
        let mut expected = vec!["asks"; processes];
        expected.extend(vec!["hmz.flows.worker"; workers]);
        let until = Instant::now() + Duration::from_secs(60);
        while started().len() < expected.len() {
            assert!(Instant::now() < until, "{:?}", started());
            std::thread::sleep(Duration::from_millis(20));
        }
        // One more would be there soon.
        std::thread::sleep(Duration::from_millis(300));
        assert_eq!(started(), expected);
    };
    for count in 1..=3 {
        let asked = json!({
            "workspace": env.workspace, "flow": "./returns", "agents": {},
            "budget": {"duration": 60},
        });
        client.does("flows.check", asked);
        costs(1, count + 1);
    }
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    // Nor does a start cost the daemon any.
    for count in 1..=3 {
        let start = json!({
            "sub": sub, "flow": "./returns", "task": "it", "agents": {},
            "budget": {"duration": 60},
        });
        client.does("epic.start", start);
        let ended = hears(&mut client, "ended");
        assert_eq!(
            (&ended["how"], &ended["result"]),
            (&json!("done"), &json!("it"))
        );
        costs(2, 4 + count + 1);
    }
    leaves(&env, &mut client);
}

/// What a process of a start writes down of itself as it starts: what it is, whose it is, and its
/// number.
fn notes(kind: &str, at: &Path) -> String {
    format!("echo \"{kind} $PPID $$\" >> '{}'", at.display())
}

/// Waits until there is a process of a start of some kind, its `daemon`'s own or its runner's, and
/// answers its number.
fn noted(at: &Path, kind: &str, daemon: u32, of_daemon: bool) -> i32 {
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        for one in lines(at) {
            let one: Vec<&str> = one.split(' ').collect();
            if one[0] == kind && (one[1] == daemon.to_string()) == of_daemon {
                return one[2].parse().unwrap();
            }
        }
        assert!(Instant::now() < until, "no {kind}: {:?}", lines(at));
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn goes(pid: i32, what: &str) {
    let until = Instant::now() + Duration::from_secs(30);
    while runs(pid) {
        assert!(Instant::now() < until, "{what} is left behind");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// What a start asks of a flow and of a harness driver is asked once, side by side and by the runner
/// that is to run it: each goes on once both are there.
#[test]
fn a_start_asks_its_flow_and_its_driver_side_by_side() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let started = env.tmp.path().join("started");
    // The daemon's own would not be: the worker's parent is coganchor's, and the driver's the runner.
    let asking = format!(" {} ", daemon.0.id());
    let meets = |kind: &str| {
        let (notes, at) = (notes(kind, &started), started.display());
        format!(
            "{notes}; n=0\n\
             until [ $(grep -vc '{asking}' '{at}') -ge 2 ]; do\n\
             n=$((n + 1)); [ $n -lt 400 ] || exit 3; sleep 0.05; done"
        )
    };
    apart(&env, &meets("worker"));
    let driver = env.data.join("hmz/harnessdrivers/double");
    runs_after(&driver, &meets("driver"), "python3 harness_driver.py");
    client.does("epic.start", start);
    assert_eq!(hears(&mut client, "ended")["how"], "done");
    let all = lines(&started);
    let mut kinds: Vec<&str> = all.iter().map(|one| &one[..6]).collect();
    kinds.sort_unstable();
    assert_eq!(kinds, ["driver", "worker"], "{all:?}");
    assert!(!all.iter().any(|one| one.contains(&asking)), "{all:?}");
}

/// So is what `flows.check` asks of them.
#[test]
fn a_check_asks_its_flow_and_its_driver_side_by_side() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let asked = checking(&env, &tasked(&env, &json!(""), "return"));
    let started = env.tmp.path().join("started");
    let meets = |kind: &str| {
        let (notes, at) = (notes(kind, &started), started.display());
        format!(
            "{notes}; n=0\n\
             until [ $(wc -l < '{at}') -ge 2 ]; do\n\
             n=$((n + 1)); [ $n -lt 400 ] || exit 3; sleep 0.05; done"
        )
    };
    apart(&env, &meets("worker"));
    let driver = env.data.join("hmz/harnessdrivers/double");
    runs_after(&driver, &meets("driver"), "python3 harness_driver.py");
    client.does("flows.check", asked);
    assert_eq!(lines(&started).len(), 2, "{:?}", lines(&started));
}

/// A runner has asked which Python there is before anything is started in it.
#[test]
fn a_runner_asks_for_python_as_it_comes_up() {
    let env = IsolatedEnv::new();
    let (python, asked) = (env.tmp.path().join("python3"), env.tmp.path().join("asked"));
    script(&python, &format!("{}\nexit 1", notes("python", &asked)));
    let checkout = env.tmp.path().join("checkout");
    let (mut command, _) = checked_out(&checkout, &env.cmd());
    command.env("HMZ_PYTHON", &python);
    let daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    client.does("epic.attach", json!({"workspace": env.workspace}));
    assert!(noted(&asked, "python", daemon.0.id(), false) > 0);
}

/// What a flow refuses is told before anything of the driver, and without waiting for it; and the
/// start leaves no process behind that is still to say hello.
#[test]
fn a_start_its_flow_refuses_leaves_no_process() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let pids = env.tmp.path().join("pids");
    let both = format!(
        "{}; until grep -q driver '{}'; do sleep 0.05; done",
        notes("worker", &pids),
        pids.display()
    );
    let own = apart(&env, &both);
    let driver = env.data.join("hmz/harnessdrivers/double");
    runs_after(&driver, &notes("driver", &pids), "sleep 600");
    std::fs::write(own.join("spec.json"), "{}").unwrap();
    let began = Instant::now();
    let said = client.call("epic.start", start);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("flow.describe"), "{said}");
    assert!(began.elapsed().as_secs() < 30, "it waits for the driver");
    assert!(noted(&pids, "driver", daemon.0.id(), false) > 0);
    for one in lines(&pids) {
        goes(one.rsplit(' ').next().unwrap().parse().unwrap(), &one);
    }
    assert_eq!(recorded(&env), 0);
}

/// A start its runner refuses leaves it with neither a worker nor a driver, though
/// it goes on, somebody being attached to it.
#[test]
fn a_runner_that_refuses_a_start_keeps_no_driver() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let pids = env.tmp.path().join("pids");
    let ready = env.tmp.path().join("ready");
    // Refused once the driver has said hello, and what it is.
    let refuses = format!(
        "{}\n[ $PPID = {} ] || {{ until [ -e '{}' ] || [ ! -d \"$PWD\" ]; do sleep 0.05; done; exit 3; }}",
        notes("worker", &pids),
        daemon.0.id(),
        ready.display()
    );
    apart(&env, &refuses);
    let driver = env.data.join("hmz/harnessdrivers/double");
    runs_after(
        &driver,
        &notes("driver", &pids),
        "python3 harness_driver.py",
    );
    client.send_raw(&asks("epic.start", start));
    let held = noted(&pids, "driver", daemon.0.id(), false);
    std::thread::sleep(Duration::from_secs(3));
    assert!(runs(held), "it is kept while it is wanted");
    std::fs::write(&ready, "").unwrap();
    let said = std::iter::repeat_with(|| client.read_json());
    let said = said.take(50).find(|one| one["id"] == "start").unwrap();
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("ended with status 3"), "{said}");
    goes(held, "the driver");
    goes(noted(&pids, "worker", daemon.0.id(), false), "the worker");
    assert_eq!(recorded(&env), 0);
}

/// A host is stopped at once though the driver a start waits for hangs, and none
/// of it is left behind.
#[test]
fn a_host_stops_while_a_start_waits_for_a_driver_that_hangs() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at.clone())["sub"].clone();
    let start = tasked(&env, &sub, "return");
    let pids = env.tmp.path().join("pids");
    let hangs = format!(
        "{}\n[ $PPID = {} ] || exec sleep 600",
        notes("driver", &pids),
        daemon.0.id()
    );
    let driver = env.data.join("hmz/harnessdrivers/double");
    runs_after(&driver, &hangs, "python3 harness_driver.py");
    client.send_raw(&asks("epic.start", start));
    let held = noted(&pids, "driver", daemon.0.id(), false);
    let mut other = RpcClient::connect(&env.sock());
    other.hello();
    let began = Instant::now();
    other.does("hosts.stop", at);
    assert!(began.elapsed().as_secs() < 10, "it waits for the driver");
    goes(held, "the driver");
    assert_eq!(recorded(&env), 0);
}

/// What is wrong with a start is told in the words of a check of it, whatever stands in the way of
/// any start; and what that is, of one nothing is wrong with.
#[test]
fn what_is_wrong_with_a_start_is_told_before_that_its_host_takes_none() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace});
    let sub = client.does("epic.attach", at)["sub"].clone();
    let good = tasked(&env, &sub, "wait");
    let wrong = [
        ("flow", json!("./nowhere")),
        ("agents", json!({})),
        ("agents", json!({"worker": "nobody/m"})),
        ("budget", json!({})),
        ("envs", json!({"box": "local"})),
        ("backup", json!(["nowhere"])),
    ];
    let refused = |client: &mut RpcClient| {
        wrong.clone().map(|(name, said)| {
            let mut start = good.clone();
            start[name] = said;
            let checked = client.call("flows.check", checking(&env, &start));
            let started = client.call("epic.start", start);
            let error = &started["error"];
            assert_eq!(checked["error"]["message"], error["message"], "{name}");
            assert_eq!(checked["error"]["data"], error["data"], "{name}");
            assert_eq!(
                (&checked["error"]["code"], &error["code"]),
                (&json!(400), &json!(409))
            );
            error.clone()
        })
    };
    let free = refused(&mut client);
    client.does("epic.start", good.clone());
    assert_eq!(refused(&mut client), free);
    let said = client.call("epic.start", good.clone());
    let why = said["error"]["message"].as_str().unwrap();
    assert_eq!(
        (&said["error"]["code"], why),
        (&json!(409), "a flow is already running")
    );
}

/// openrpc.json, `flows.check`: it checks all that a start checks. What a flow in Python reads by a
/// relative path, as it is imported and of its params, is in the workspace for either, and for a
/// start that is remembered.
#[test]
fn a_flow_reads_in_the_workspace_whoever_asks_it() {
    let env = IsolatedEnv::new();
    let python = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", python);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = env.workspace.join("flows/reads");
    std::fs::create_dir_all(&at).unwrap();
    let manifest = "format = \"0\"\ntype = \"flow\"\nid = \"reads\"\nname = \"reads\"\n\
                    [entries.reads]\nfunction = \"__init__:reads\"\n";
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let source = "from pathlib import Path\nimport pydantic\n\
                  from hmz.flows import FlowParams, flow\n\n\
                  Path(\"notes.md\").read_text()\n\n\
                  class Params(FlowParams):\n    notes: pydantic.FilePath\n\n\
                  @flow(params=Params)\nasync def reads(task, *, params, ctx):\n\
                  \x20   \"\"\"Reads a file.\"\"\"\n    return params.notes.read_text()\n";
    std::fs::write(at.join("__init__.py"), source).unwrap();
    std::fs::write(env.workspace.join("notes.md"), "noted").unwrap();
    let sub = client.does("epic.attach", json!({"workspace": env.workspace}))["sub"].clone();
    let start = |notes: &str, remember: bool| {
        json!({
            "sub": sub, "flow": "./flows/reads:reads", "task": "it", "params": {"notes": notes},
            "budget": {"duration": 60}, "remember": remember,
        })
    };
    let check = |notes: &str| {
        let mut asked = checking(&env, &start(notes, false));
        asked.as_object_mut().unwrap().remove("remember");
        asked
    };
    client.does("flows.check", check("notes.md"));
    for remember in [false, true] {
        client.does("epic.start", start("notes.md", remember));
        let ended = hears(&mut client, "ended");
        assert_eq!(ended["how"], "done", "remember {remember}: {ended}");
        let checked = client.call("flows.check", check("none.md"));
        let started = client.call("epic.start", start("none.md", remember));
        let why = checked["error"]["message"].as_str().unwrap();
        assert!(why.contains("notes"), "{checked}");
        assert_eq!(started["error"]["message"], why, "remember {remember}");
    }
    leaves(&env, &mut client);
}

/// A call as it is sent, its answer not waited for.
fn asks(method: &str, params: Value) -> String {
    json!({"jsonrpc": "2.0", "id": "start", "method": method, "params": params}).to_string()
}

/// While an epic goes, the host it runs on is listed with the flow calls going in it: its own
/// flow's alone, by the flow's place and entry.
#[test]
fn a_running_host_lists_the_calls_going_in_its_epic() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    client.does("epic.start", tasked(&env, &sub, "wait"));
    waits(&env);
    let running = client.does("hosts.running", json!({}))["running"].clone();
    let [host] = running.as_array().unwrap().as_slice() else {
        panic!("{running}");
    };
    let calls = host["calls"].as_array().unwrap();
    let [call] = calls.as_slice() else {
        panic!("{host}");
    };
    let place = call["ref"].as_str().unwrap_or_default();
    assert!(place.ends_with("tasked:main"), "{call}");
    assert_eq!(
        (&call["depth"], &call["parent"], &call["task"]),
        (&json!(1), &Value::Null, &json!("wait")),
        "{call}"
    );
    assert!(call["since"].is_number() && call["id"].is_u64(), "{call}");
    assert!(
        call["resumable"].is_boolean() && call["name"].is_string(),
        "{call}"
    );
    client.does("epic.stop", json!({"sub": sub}));
    hears(&mut client, "ended");
    let running = client.does("hosts.running", json!({}))["running"].clone();
    let going = running
        .as_array()
        .unwrap()
        .iter()
        .filter(|one| one["state"] == "going");
    assert!(
        going
            .flat_map(|one| one["calls"].as_array().unwrap())
            .count()
            == 0,
        "{running}"
    );
}
