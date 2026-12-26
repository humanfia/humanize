//! Black-box tests of hosts as they start and of the frontends attached to them, which each host
//! counts and lets go of.

mod chatting;
mod common;

use std::collections::HashSet;
use std::fs::OpenOptions;
use std::time::Duration;

use serde_json::{Value, json};
use sha2::Digest;

use chatting::{Home, eventually, refused};
use common::played::{Answers, Played, hello, idle};

/// Every process a daemon started as the runner of a host, by its number.
fn runners(home: &Home) -> HashSet<u32> {
    let daemon = home.daemon.as_ref().unwrap().0.id();
    let started = |pid: u32| {
        let read = |name: &str| std::fs::read(format!("/proc/{pid}/{name}")).ok();
        let said = String::from_utf8_lossy(&read("stat")?).into_owned();
        let parent = said.rsplit_once(") ")?.1.split(' ').nth(1)?.to_owned();
        let line = read("cmdline")?;
        let runner = line.split(|one| *one == 0).nth(1)? == b"runner";
        (runner && parent == daemon.to_string()).then_some(pid)
    };
    let there = std::fs::read_dir("/proc").unwrap().flatten();
    let pids = there.filter_map(|one| one.file_name().to_str()?.parse().ok());
    pids.filter_map(started).collect()
}

/// REQ-DAEMON-025: `chat:` and `exec:` alone are each a host of its own, however often asked for.
#[test]
fn req_daemon_025_each_new_slot_is_its_own() {
    let home = Home::new();
    let mut client = home.client();
    for kind in ["chat:", "exec:"] {
        let opened = [(); 2].map(|()| {
            let new = json!({"workspace": home.workspace(), "slot": kind});
            client.does("hosts.open", new)
        });
        let slots = opened.each_ref().map(|one| one["slot"].as_str().unwrap());
        assert!(slots.iter().all(|one| one.starts_with(kind)), "{slots:?}");
        assert_ne!(slots[0], slots[1]);
        assert_ne!(opened[0]["pid"], opened[1]["pid"]);
    }
}

/// REQ-DAEMON-025: a runner that finds its record held by one on its way out is started again, and
/// whoever opened the host is answered once one has it.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_025_a_runner_that_found_its_record_held_is_started_again() {
    let home = Home::new();
    let workspace = home.env.workspace.canonicalize().unwrap();
    let workspace = workspace.to_str().unwrap();
    // The lock is this test's between the daemon's look at it and the runner's: where the runner
    // was quicker, another slot is tried.
    let started_again = (0..20).any(|at| {
        let slot = format!("chat:{at:02x}");
        let key = sha2::Sha256::digest(format!("{workspace}\0{slot}"));
        let key: String = key.iter().take(8).map(|one| format!("{one:02x}")).collect();
        let lock = home
            .env
            .runtime()
            .join(format!("hmz/hosts/{key}.json.lock"));
        let before = runners(&home);
        let new = |seen: &HashSet<u32>| runners(&home).difference(seen).next().copied();
        std::thread::scope(|scope| {
            let opening = scope.spawn(|| {
                let mut client = home.client();
                let patient = Some(Duration::from_secs(30));
                client.reader.get_ref().set_read_timeout(patient).unwrap();
                client.does("hosts.open", json!({"workspace": workspace, "slot": slot}))
            });
            let first = loop {
                if let Some(first) = new(&before) {
                    break first;
                }
                assert!(!opening.is_finished(), "no runner was started");
            };
            let made = OpenOptions::new().create(true).append(true).open(&lock);
            let held = made.is_ok_and(|lock| {
                let held = lock.try_lock_shared().is_ok();
                if held {
                    let seen = &before | &HashSet::from([first]);
                    eventually("another", || new(&seen));
                    assert!(!opening.is_finished(), "it was answered with none");
                }
                held
            });
            let pid = opening.join().unwrap()["pid"].as_u64().unwrap() as u32;
            assert_eq!(held, pid != first);
            held
        })
    });
    assert!(started_again, "every runner was quicker than this test");
}

/// REQ-DAEMON-019: the host is asked to let go of the frontend of a session that closed, which it
/// would else go on counting.
#[test]
fn req_daemon_019_a_closed_sessions_frontend_is_let_go() {
    let home = Home::new();
    let said = hello(&home.env, "", json!({}));
    let runner = Played::dials(&home.env, "runner", said, idle(json!({}))).unwrap();
    let mut client = home.client();
    client.does("epic.attach", json!({"workspace": home.workspace()}));
    assert_eq!(runner.every("detach"), Vec::<Value>::new());
    drop(client);
    eventually("let go", || runner.was_asked("detach"));
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(runner.every("detach"), [json!({"client": "c1"})]);
}

/// REQ-DAEMON-019: a frontend that ended as it attached is refused, and the one its host made for
/// it is let go of.
#[test]
fn req_daemon_019_one_that_ended_as_it_attached_is_let_go() {
    let home = Home::new();
    let ends: Answers = Box::new(|played, method, params| {
        if method == "attach" {
            played.tells(&params["tag"], json!({"type": "gone", "why": "let go"}));
            return Some(json!({"client": "c1"}));
        }
        Some(json!({}))
    });
    let said = hello(&home.env, "", json!({}));
    let runner = Played::dials(&home.env, "runner", said, ends).unwrap();
    let at = json!({"workspace": home.workspace()});
    let why = refused(&home.client().call("epic.attach", at));
    assert_eq!(why, (409, "This frontend has gone.".to_owned()));
    eventually("let go", || runner.was_asked("detach"));
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(runner.every("detach"), [json!({"client": "c1"})]);
}

/// REQ-DAEMON-025: a frontend whose host closed before it answered may have been made, which its
/// client is told.
#[test]
fn req_daemon_025_an_attach_whose_answer_was_lost_says_so() {
    let home = Home::new();
    let goes: Answers = Box::new(|played, method, _| {
        if method == "attach" {
            played.hangs_up();
        }
        None
    });
    let said = hello(&home.env, "", json!({}));
    let _runner = Played::dials(&home.env, "runner", said, goes).unwrap();
    let at = json!({"workspace": home.workspace()});
    let said = home.client().call("epic.attach", at);
    assert_eq!(refused(&said), (409, "this host has closed".to_owned()));
    assert_eq!(said["error"]["data"], json!({"lost": true}));
}
