//! What an epic and a chat write down, held to `protocol/daemon`: every line to its schema, an
//! epic picked up once, and what a process that went leaves settled.

use std::collections::BTreeSet;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::{MetadataExt, PermissionsExt, symlink};
#[cfg(target_os = "linux")]
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, LazyLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use hmz_daemon::epic::{self, Check, Liveness, Making, Uncarried};
use hmz_daemon::places::Places;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::money::{Budget, Cap, Limit};
use hmz_daemon::seam::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use hmz_daemon::wire::harness::Strictness;
use jsonschema::Validator;
use proptest::prelude::*;
use serde_json::{Map, Value, json};

const HEADER: &str = "{\"t\":\"journal\",\"v\":1}\n";
const CALL: &str =
    "{\"t\":\"call\",\"id\":1,\"parent\":0,\"digest\":\"d\",\"seq\":0,\"ref\":\"local:f\"}\n";

static RECORD: LazyLock<Validator> = LazyLock::new(|| {
    schema(include_str!(
        "../../../protocol/daemon/schemas/epic-record.schema.json"
    ))
});
static JOURNAL: LazyLock<Validator> = LazyLock::new(|| {
    schema(include_str!(
        "../../../protocol/daemon/schemas/resume-journal.schema.json"
    ))
});

fn schema(said: &str) -> Validator {
    jsonschema::validator_for(&serde_json::from_str(said).unwrap()).unwrap()
}

/// A machine of a test's own, with one workspace.
struct Machine {
    root: PathBuf,
    /// Where it is this test's to take down.
    _made: Option<tempfile::TempDir>,
    places: Places,
    workspace: PathBuf,
}

impl Machine {
    fn new() -> Self {
        let made = tempfile::tempdir().unwrap();
        let mut machine = Self::at(&made.path().canonicalize().unwrap());
        machine._made = Some(made);
        machine
    }

    fn at(root: &Path) -> Self {
        let at = |name: &str| root.join(name).join("hmz");
        let places = Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        };
        let workspace = root.join("work");
        fs::create_dir_all(&workspace).unwrap();
        Self {
            root: root.to_owned(),
            _made: None,
            places,
            workspace,
        }
    }

    fn begins(&self) -> EpicBegins {
        EpicBegins {
            flow: "f".into(),
            task: "do it".into(),
            workspace: self.workspace.clone(),
            git_ref: "local:f".into(),
            params: json!({}),
            resumable: true,
            ..EpicBegins::default()
        }
    }

    fn epic(&self, begins: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        Making(self.places.clone()).epic(begins)
    }

    /// An epic that ended with its progress saved.
    fn saved(&self) -> PathBuf {
        let epic = self.epic(self.begins()).unwrap();
        fs::write(epic.path().join("resume.jsonl"), format!("{HEADER}{CALL}")).unwrap();
        epic.end(Ending::Stopped).unwrap();
        epic.path().to_owned()
    }

    fn resumes(&self, epic: &Path) -> Result<Arc<dyn Record>, Failure> {
        self.epic(EpicBegins {
            resumes: Some(epic.to_owned()),
            ..self.begins()
        })
    }

    /// Every file under it with what it holds, but the lock two pick-ups wait for one another at.
    fn files(&self) -> Vec<(PathBuf, Vec<u8>)> {
        let mut found = Vec::new();
        let mut left = vec![self.root.clone()];
        while let Some(at) = left.pop() {
            for one in fs::read_dir(at).unwrap() {
                let at = one.unwrap().path();
                if at.is_dir() {
                    left.push(at);
                } else if at.file_name().unwrap() != ".picking" {
                    found.push((at.clone(), fs::read(&at).unwrap()));
                }
            }
        }
        found.sort();
        found
    }
}

/// Every line of a file of JSON lines, each held to a schema. An empty one is none, as one that
/// was half written when another was added is set apart by.
fn lines(at: &Path, schema: &Validator) -> Vec<Value> {
    let said = fs::read_to_string(at).unwrap();
    assert!(said.is_ascii() && said.ends_with('\n'), "{said}");
    let lines = said.lines().filter(|line| !line.is_empty());
    let read = lines.map(|line| {
        let line: Value = serde_json::from_str(line).unwrap();
        let whys: Vec<String> = schema
            .iter_errors(&line)
            .map(|one| one.to_string())
            .collect();
        assert!(whys.is_empty(), "{line}: {whys:?}");
        line
    });
    read.collect()
}

fn recorded(epic: &Path) -> Vec<Value> {
    lines(&epic.join("epic.jsonl"), &RECORD)
}

fn name(epic: &Path) -> String {
    epic.file_name().unwrap().to_str().unwrap().to_owned()
}

fn refused(made: Result<Arc<dyn Record>, Failure>) -> Failure {
    made.err().expect("a refusal")
}

fn said(value: Value) -> Map<String, Value> {
    value.as_object().unwrap().clone()
}

/// INV-DAEMON-002: an epic, a flow it calls and what each writes, line by line.
#[test]
fn every_line_an_epic_writes_is_one_of_its_schema() {
    let machine = Machine::new();
    let epic = machine
        .epic(EpicBegins {
            attempt: "attempt-1".into(),
            agents: vec![json!({
                "agent": "coder", "backend": "claude", "model": "m", "effort": "auto",
                "provider": "", "name": "ada",
            })],
            envs: vec!["env=local".into()],
            used: Some(vec!["env=local/w".into()]),
            budget: Some(json!({"cost": 1.5, "duration": null})),
            profile_flow: true,
            backup: vec!["there".into()],
            ..machine.begins()
        })
        .unwrap();
    let session = SessionLine {
        agent: "ada".into(),
        backend: "claude".into(),
        ident: "s1".into(),
        parent: "s0".into(),
        harness: "env".into(),
        holder: Some(json!({"kind": "native", "limitations": []})),
        ..SessionLine::default()
    };
    epic.session(&session).unwrap();
    epic.held(&session).unwrap();
    let called = epic.called("local:g/é", "sub", false).unwrap();
    called.session(&session).unwrap();
    called.end(Ending::Failed("RuntimeError".into())).unwrap();
    let spent = json!({"cost": 0.25, "output_tokens": 3, "seconds": 1.5});
    epic.keep("spending", said(spent.clone())).unwrap();
    epic.keep("usage", said(spent)).unwrap();
    epic.end(Ending::Done).unwrap();
    epic.end(Ending::Stopped).unwrap();

    let own = recorded(epic.path());
    let events: Vec<&str> = own
        .iter()
        .map(|one| one["event"].as_str().unwrap())
        .collect();
    assert_eq!(
        events,
        [
            "began", "spending", "opened", "held", "called", "returned", "spending", "usage",
            "ended"
        ]
    );
    assert_eq!(own[0]["kind"], "flow");
    assert_eq!(own[0]["workspace"], json!(machine.workspace));
    assert_eq!(own[0]["cost_accounting"], 4);
    assert_eq!(own[0]["attempt"], "attempt-1");
    assert_eq!(own[1]["cost"], 0.0);
    assert_eq!(own[8]["how"], "done");
    let of_call = own[4]["epic"].as_str().unwrap();
    assert_eq!(own[5]["epic"], of_call);
    let sub = lines(&epic.path().join(of_call), &RECORD);
    assert_eq!(sub[0]["under"], "epic.jsonl");
    assert_eq!(sub[0]["flow"], "local:g/é");
    assert_eq!(sub.last().unwrap()["how"], "failed");
    assert_eq!(lines(&epic.path().join("resume.jsonl"), &JOURNAL).len(), 1);
}

/// INV-DAEMON-002: each call has a record of its own, however many one epic makes: two that shared
/// one would each be written into the other's.
#[test]
fn no_two_calls_of_an_epic_share_a_record() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    // As many as nearly always had two alike, while three random bytes alone told them apart.
    for _ in 0..10_000 {
        let called = epic.called("local:g", "", false).unwrap();
        called.called("local:g", "", false).unwrap();
    }
    let made = fs::read_dir(epic.path()).unwrap();
    let made = made.filter(|one| {
        let name = one.as_ref().unwrap().file_name();
        name.to_string_lossy().starts_with("epic.local-g_")
    });
    assert_eq!(made.count(), 20_000);
}

/// INV-DAEMON-002: nor does one share a record with a call of the epic it goes on from, whose
/// records stay where they are.
#[test]
fn an_epic_going_on_has_no_record_of_a_call_made_before() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    let called = epic.called("local:g", "", false).unwrap();
    called.end(Ending::Done).unwrap();
    fs::write(epic.path().join("resume.jsonl"), format!("{HEADER}{CALL}")).unwrap();
    epic.end(Ending::Stopped).unwrap();
    let held = |at: &Path| {
        let names = fs::read_dir(at).unwrap();
        names
            .map(|one| one.unwrap().file_name().into_string().unwrap())
            .filter(|name| name.starts_with("epic."))
            .collect::<Vec<_>>()
    };
    assert_eq!(held(epic.path()).len(), 2);
    let next = machine.resumes(epic.path()).unwrap();
    assert_ne!(next.path(), epic.path());
    assert_eq!(held(next.path()), ["epic.jsonl"]);
}

/// REQ-DAEMON-029, scenario "Two clients at once".
#[test]
fn one_epic_alone_goes_on_from_another() {
    let machine = Machine::new();
    let epic = machine.saved();
    let gate = std::sync::Barrier::new(8);
    let made: Vec<_> = std::thread::scope(|scope| {
        let each = |_| {
            scope.spawn(|| {
                gate.wait();
                machine.resumes(&epic)
            })
        };
        let all: Vec<_> = (0..8).map(each).collect();
        all.into_iter().map(|one| one.join().unwrap()).collect()
    });
    let (won, lost): (Vec<_>, Vec<_>) = made.into_iter().partition(Result::is_ok);
    assert_eq!(won.len(), 1);
    let won = won.into_iter().next().unwrap().unwrap();
    for why in lost.into_iter().map(refused) {
        assert_eq!(why.code, Some(409), "{why:?}");
        assert_eq!(why.fields.get("unsaved"), None);
        let (own, won) = (name(&epic), name(won.path()));
        let said = format!(
            "{own} cannot be resumed: it was picked up already by {won}; the newest epic of its \
             line is {won}"
        );
        assert_eq!(why.message, said);
    }
    let began = recorded(won.path()).remove(0);
    assert_eq!(began["picked_up"], json!(name(&epic)));
    assert_eq!(began["spent_before"], 0.0);
    let claim = fs::read_to_string(epic.join(".taken")).unwrap();
    assert_eq!(claim, format!("{}\n", name(won.path())));
    let journal = fs::read_to_string(won.path().join("resume.jsonl")).unwrap();
    assert_eq!(journal, format!("{HEADER}{CALL}"));
}

/// REQ-DAEMON-029: an epic going on is picked up by nothing.
#[test]
fn an_epic_that_goes_on_is_not_picked_up() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    fs::write(epic.path().join("resume.jsonl"), format!("{HEADER}{CALL}")).unwrap();
    assert_eq!(refused(machine.resumes(epic.path())).code, Some(409));
    epic.end(Ending::Stopped).unwrap();
    machine.resumes(epic.path()).unwrap();
}

/// REQ-DAEMON-029, scenario "Nothing was saved".
#[test]
fn an_epic_that_saved_nothing_is_left_as_it_was() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    epic.end(Ending::Stopped).unwrap();
    let before = machine.files();
    let why = refused(machine.resumes(epic.path()));
    assert_eq!(why.code, Some(409));
    assert_eq!(why.fields["unsaved"], true);
    assert!(before == machine.files());
}

/// REQ-DAEMON-029, scenario "Its record cannot be read".
#[test]
fn an_epic_whose_record_is_damaged_is_left_as_it_was() {
    for damage in ["{\"event\": \n", "", "{}\n", "[]\n"] {
        let machine = Machine::new();
        let epic = machine.saved();
        let record = epic.join("epic.jsonl");
        let mut whole = fs::read_to_string(&record).unwrap();
        if damage.is_empty() {
            whole = whole.split_once('\n').unwrap().1.to_owned();
        } else {
            whole.insert_str(0, damage);
        }
        fs::write(&record, whole).unwrap();
        let before = machine.files();
        let why = refused(machine.resumes(&epic));
        assert_eq!(why.code, Some(503), "{why:?}");
        assert_eq!(why.fields["unreadable"], true);
        assert!(before == machine.files());
    }
}

/// REQ-DAEMON-029: an epic beside it that cannot be read may be going on from it.
#[test]
fn an_epic_beside_one_that_cannot_be_read_stops_its_pick_up() {
    let machine = Machine::new();
    let epic = machine.saved();
    let torn = epic.with_file_name("20260101T000000.000Z-ffffff");
    fs::create_dir(&torn).unwrap();
    fs::write(torn.join("epic.jsonl"), "{\"event\": \"began\", \"picked_").unwrap();
    let before = machine.files();
    let why = refused(machine.resumes(&epic));
    assert!(why.message.contains("cannot be told"), "{why:?}");
    assert!(before == machine.files());
}

/// REQ-DAEMON-029: a claim cut short is somebody's, and never read as none.
#[test]
fn an_epic_is_unclaimed_only_where_no_claim_or_anothers_is_there() {
    let machine = Machine::new();
    let epic = machine.saved();
    assert!(epic::unclaimed(&epic, "b"));
    for (said, unclaimed) in [
        ("a\n", true),
        ("b\n", false),
        ("b", false),
        ("", false),
        ("a\0\n", false),
    ] {
        fs::write(epic.join(".taken"), said).unwrap();
        assert_eq!(epic::unclaimed(&epic, "b"), unclaimed, "{said:?}");
    }
}

/// REQ-DAEMON-029: whoever reads the epics of a workspace may hold them still meanwhile.
#[test]
fn an_epic_is_read_still_while_another_would_pick_it_up() {
    let machine = Machine::new();
    let epic = machine.saved();
    let still = epic::picking(epic.parent().unwrap()).unwrap();
    std::thread::scope(|scope| {
        let picks = scope.spawn(|| machine.resumes(&epic).map(|one| name(one.path())));
        std::thread::sleep(Duration::from_millis(200));
        assert!(!picks.is_finished());
        assert!(!epic.join(".taken").exists());
        assert!(epic::picks_up(&machine.places, &epic));
        drop(still);
        let made = picks.join().unwrap().unwrap();
        assert_eq!(
            fs::read_to_string(epic.join(".taken")).unwrap(),
            format!("{made}\n")
        );
    });
}

/// An epic that picked none up had nothing spent before it, whatever its record says of that.
#[test]
fn what_was_spent_before_an_epic_that_picked_none_up_is_nothing() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    let record = epic.path().join("epic.jsonl");
    let whole = fs::read_to_string(&record).unwrap();
    for (said, before) in [
        (r#""spent_before": null"#, Some(0.0)),
        (r#""spent_before": -1"#, Some(0.0)),
        (
            r#""spent_before": null, "spent_before_accounted": 2.0"#,
            Some(0.0),
        ),
        (r#""spent_before": 2.0"#, Some(2.0)),
        (r#""spent_before": null, "picked_up": "a""#, None),
        (r#""picked_up": "a""#, None),
    ] {
        fs::write(&record, whole.replacen('{', &format!("{{{said}, "), 1)).unwrap();
        let had = epic::read(&machine.places, epic.path()).unwrap().unwrap();
        assert_eq!(had.spent_before, before, "{said}");
    }
}

/// A search finds a sharp s, of either case, as the two letters it stands for, and as itself.
#[test]
fn a_search_finds_text_in_any_case() {
    let machine = Machine::new();
    for task in ["STRA\u{1e9e}E", "Stra\u{df}e", "strasse"] {
        let task = task.to_owned();
        let begins = machine.begins();
        let epic = machine.epic(EpicBegins { task, ..begins }).unwrap();
        let had = epic::read(&machine.places, epic.path()).unwrap().unwrap();
        for text in ["STRASSE", "stra\u{df}e", "STRA\u{1e9e}E"] {
            assert!(
                epic::found(&had, "", "", "", text),
                "{text} in {}",
                had.task
            );
        }
        assert!(!epic::found(&had, "", "", "", "strase"));
    }
}

/// A journal whose last call has the last id there is leaves none for another.
#[test]
fn a_journal_may_leave_no_id_for_another_call() {
    let of = |id: u64| {
        let call = CALL.replace("\"id\":1", &format!("\"id\":{id}"));
        epic::replayable(format!("{HEADER}{call}").as_bytes()).unwrap()
    };
    assert_eq!(of(7).next_id(), Some(8));
    assert_eq!(of(u64::MAX).next_id(), None);
}

// ------------------------------------------------------- in processes of their own

/// What a process of a test's own is to do, and on which machine.
const DOES: &str = "RECORDS_TEST_DOES";

/// The epic of a workspace that is none of `known`: what a process of its own made may sort before
/// them, as this process names what several tests make in one moment by moments to come.
fn other(machine: &Machine, known: &[&Path]) -> Option<PathBuf> {
    let mut all = epic::epics(&machine.places, &machine.workspace);
    all.retain(|one| !known.contains(&one.as_path()));
    assert!(all.len() <= 1, "{all:?}");
    all.pop()
}

/// Starts this test's program anew as a process that does one thing of [`does_as_told`].
fn told(machine: &Machine, does: &str) -> Child {
    Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "does_as_told", "--ignored", "--nocapture"])
        .env(DOES, format!("{does}\n{}", machine.root.display()))
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap()
}

/// The next thing a process of a test's own says of what it was told to do.
fn said_by(child: &mut Child) -> String {
    let mut said = BufReader::new(child.stdout.as_mut().unwrap()).lines();
    let said = said.find_map(|line| line.unwrap().split_once("said ").map(|one| one.1.into()));
    said.unwrap_or_default()
}

fn says(what: &str) {
    println!("\nsaid {what}");
    std::io::stdout().flush().unwrap();
}

/// What a process of a test's own runs, and no test by itself. A process is cut at one call of
/// many, or has that one fail, by seccomp: no other system has the like.
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const RENAMES: &[i64] = &[libc::SYS_rename, libc::SYS_renameat, libc::SYS_renameat2];
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const LINKS: &[i64] = &[libc::SYS_link, libc::SYS_linkat];
#[cfg(all(target_os = "linux", not(target_arch = "x86_64")))]
const RENAMES: &[i64] = &[libc::SYS_renameat, libc::SYS_renameat2];
#[cfg(all(target_os = "linux", not(target_arch = "x86_64")))]
const LINKS: &[i64] = &[libc::SYS_linkat];

/// Has the kernel kill this process as this thread first makes one of these calls, before the
/// call does anything.
#[cfg(target_os = "linux")]
fn goes_at(calls: &[i64]) {
    meets(calls, libc::SECCOMP_RET_KILL_PROCESS);
}

/// Has the kernel fail each of these calls this thread makes from now on, as a broken disk would.
#[cfg(target_os = "linux")]
fn fails_at(calls: &[i64]) {
    meets(calls, libc::SECCOMP_RET_ERRNO | libc::EIO as u32);
}

/// Has the kernel answer so whenever this thread makes one of these calls.
#[cfg(target_os = "linux")]
fn meets(calls: &[i64], answer: u32) {
    let does = |code: u32, jt: usize, k: u32| libc::sock_filter {
        code: code as u16,
        jt: jt as u8,
        jf: 0,
        k,
    };
    // Which call it is comes first of what a filter is given.
    let mut filter = vec![does(libc::BPF_LD | libc::BPF_W | libc::BPF_ABS, 0, 0)];
    for (at, call) in calls.iter().enumerate() {
        let equal = libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K;
        filter.push(does(equal, calls.len() - at, *call as u32));
    }
    for answer in [libc::SECCOMP_RET_ALLOW, answer] {
        filter.push(does(libc::BPF_RET | libc::BPF_K, 0, answer));
    }
    let program = libc::sock_fprog {
        len: filter.len() as u16,
        filter: filter.as_mut_ptr(),
    };
    let mode = libc::SECCOMP_MODE_FILTER;
    // SAFETY: the kernel copies the filter, which outlives both calls.
    let set = unsafe {
        libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0
            && libc::prctl(libc::PR_SET_SECCOMP, mode, &raw const program) == 0
    };
    assert!(set, "{}", std::io::Error::last_os_error());
}

#[test]
#[ignore = "what other tests start as processes of their own"]
fn does_as_told() {
    let Ok(told) = std::env::var(DOES) else {
        return;
    };
    let (does, root) = told.split_once('\n').unwrap();
    let machine = Machine::at(Path::new(root));
    let (does, of) = does.split_once(' ').unwrap_or((does, ""));
    let of = Path::new(of);
    match does {
        "go" => {
            let epic = machine.epic(machine.begins()).unwrap();
            fs::write(epic.path().join("resume.jsonl"), format!("{HEADER}{CALL}")).unwrap();
            let chat = Making(machine.places.clone()).chat(ChatBegins {
                workspace: machine.workspace.clone(),
                agent: json!({"agent": "assistant"}),
                ..ChatBegins::default()
            });
            says("going");
            std::thread::sleep(Duration::from_secs(60));
            drop((epic, chat));
        }
        "resume" => {
            says("ready");
            let made = machine.resumes(of);
            says(&made.map_or_else(|why| why.to_string(), |one| name(one.path())));
        }
        #[cfg(target_os = "linux")]
        "rename" | "link" => {
            goes_at(if does == "rename" { RENAMES } else { LINKS });
            let made = machine.resumes(of);
            says(&made.map_or_else(|why| why.to_string(), |one| name(one.path())));
        }
        #[cfg(target_os = "linux")]
        "unmoved" => {
            fails_at(RENAMES);
            says(&refused(machine.resumes(of)).to_string());
        }
        #[cfg(target_os = "linux")]
        "untold" => {
            fails_at(&[libc::SYS_name_to_handle_at]);
            let made = machine.epic(machine.begins()).unwrap();
            says(&name(made.path()));
            says(&refused(machine.resumes(of)).to_string());
        }
        "note" => {
            for at in 0..50 {
                let said = said(json!({"to": "a", "ok": false, "error": "x".repeat(at * 40)}));
                epic::note(of, "backed", said).unwrap();
            }
        }
        what => panic!("nothing is {what}"),
    }
}

/// REQ-DAEMON-026: what a runner that died held is ended as failed, saying so in its log, and
/// an epic of it can be carried on; what it did not hold is as it was.
#[test]
fn what_a_dead_runner_held_is_ended_as_failed() {
    let machine = Machine::new();
    let ended = machine.saved();
    let own = machine.epic(machine.begins()).unwrap();
    let mut runner = told(&machine, "go");
    assert_eq!(said_by(&mut runner), "going");
    let pid = runner.id();
    let started = SystemTime::now().duration_since(UNIX_EPOCH).unwrap();
    let started = started.as_secs_f64() - 5.0;
    let workspace = machine.workspace.to_str().unwrap();
    let settles = |pid: u32, started: f64| {
        epic::settles(&machine.places, workspace, pid, started, Some(137)).unwrap();
    };
    let theirs = other(&machine, &[&ended, own.path()]).unwrap();
    let chats = epic::chats(&machine.places, Some(&machine.workspace));
    let theirs = [&theirs, &chats[0]];

    // While it goes, none of it is ended, whoever says it died.
    let before = machine.files();
    settles(pid, started);
    assert!(
        theirs
            .iter()
            .all(|one| epic::liveness(one) == Liveness::Running)
    );
    assert!(before == machine.files());

    runner.kill().unwrap();
    runner.wait().unwrap();
    for one in theirs {
        assert_eq!(epic::liveness(one), Liveness::Stopped);
        let had = epic::read(&machine.places, one).unwrap().unwrap();
        assert_eq!(epic::ending(&had, false), epic::UNFINISHED);
    }
    // Nothing of a runner it was not, nor of what was not written to since that one started.
    settles(pid + 1, started);
    settles(pid, started + 1e6);
    assert!(before == machine.files());
    settles(pid, started);
    settles(pid, started);
    for one in theirs {
        let had = epic::read(&machine.places, one).unwrap().unwrap();
        assert_eq!((had.how.as_str(), had.error.as_str()), ("failed", ""));
        let log = fs::read_to_string(one.join("host.log")).unwrap();
        assert_eq!(log, "the runner running this died (status 137)\n");
    }
    recorded(theirs[0]);
    assert!(!own.path().join("host.log").exists() && !ended.join("host.log").exists());
    assert_eq!(epic::liveness(own.path()), Liveness::Running);
    machine.resumes(theirs[0]).unwrap();
}

/// REQ-DAEMON-026: a record that cannot be read just now may be the dead runner's, and is told of
/// so that it is tried again, once the others are ended; one that is broken is nobody's.
#[test]
fn what_cannot_be_read_is_not_taken_as_settled() {
    let machine = Machine::new();
    let made = || machine.epic(machine.begins()).unwrap().path().to_owned();
    let [unread, broken, free] = [made(), made(), made()];
    fs::write(epic::journal(&broken), "{\n{\"event\": \"noted\"}\n").unwrap();
    let settles = || {
        let workspace = machine.workspace.to_str().unwrap();
        epic::settles(&machine.places, workspace, std::process::id(), 0.0, None)
    };
    let how = |one: &Path| epic::read(&machine.places, one).unwrap().unwrap().how;
    let may = |at: &Path, mode| fs::set_permissions(at, fs::Permissions::from_mode(mode)).unwrap();
    let kept = unread.parent().unwrap();
    // Its record, its lock, itself and the directory of them all.
    let lock = unread.join(".held");
    for (at, mode) in [
        (&*epic::journal(&unread), 0o600),
        (&*lock, 0o600),
        (&*unread, 0o700),
        (kept, 0o700),
    ] {
        may(at, 0);
        let why = settles();
        may(at, mode);
        let why = why.expect_err(&at.display().to_string()).to_string();
        assert!(why.contains(at.to_str().unwrap()), "{why}");
        assert_eq!(how(&unread), "");
    }
    assert_eq!(how(&free), "failed");
    settles().unwrap();
    assert_eq!(how(&unread), "failed");
    assert!(!broken.join("host.log").exists());
}

/// REQ-DAEMON-029: of processes racing to pick one epic up, one does.
#[test]
fn of_processes_racing_to_pick_an_epic_up_one_does() {
    let machine = Machine::new();
    let epic = machine.saved();
    let does = format!("resume {}", epic.display());
    let mut racing: Vec<Child> = (0..6).map(|_| told(&machine, &does)).collect();
    let mut came = Vec::new();
    for one in &mut racing {
        let said = one.stdout.take().unwrap();
        let all = std::io::read_to_string(said).unwrap();
        let mut all = all.lines().filter_map(|one| one.split_once("said "));
        came.push(all.next_back().unwrap().1.to_owned());
        one.wait().unwrap();
    }
    let made = other(&machine, &[&epic]).unwrap();
    let won = came.iter().filter(|one| **one == name(&made));
    assert_eq!(won.count(), 1, "{came:?}");
    let lost = came
        .iter()
        .filter(|one| one.contains("was picked up already"));
    assert_eq!(lost.count(), 5, "{came:?}");
    assert_eq!(epic::line(&epic), [epic, made]);
}

/// REQ-DAEMON-029: a process that goes just before its epic is in place leaves none, and one that
/// goes just before it claims leaves the epic going on, which alone is picked up after.
#[cfg(target_os = "linux")]
#[test]
fn a_pick_up_cut_at_either_side_of_its_epic_in_place_leaves_it_or_none() {
    for cut in ["rename", "link"] {
        let machine = Machine::new();
        let epic = machine.saved();
        let mut going = told(&machine, &format!("{cut} {}", epic.display()));
        let went = going.wait().unwrap();
        assert_eq!(went.signal(), Some(libc::SIGSYS), "{cut}: {went}");
        assert!(!epic.join(".taken").exists(), "{cut}");

        // What it was made in is no epic, whatever is left in it.
        let beside = fs::read_dir(epic.parent().unwrap()).unwrap().flatten();
        let staged = beside.filter(|one| one.file_name().as_encoded_bytes()[0] == b'.');
        let staged: Vec<PathBuf> = staged
            .filter(|one| one.path().is_dir())
            .flat_map(|one| fs::read_dir(one.path()).unwrap().flatten())
            .map(|one| one.path().join("epic.jsonl"))
            .collect();
        let successor = other(&machine, &[&epic]);
        if cut == "rename" {
            assert!(staged.len() == 1 && staged[0].is_file(), "{staged:?}");
            assert_eq!(successor, None);
            machine.resumes(&epic).unwrap();
            continue;
        }
        assert!(staged.is_empty(), "{staged:?}");
        let successor = successor.unwrap();
        let why = refused(machine.resumes(&epic));
        let taken = format!("picked up already by {}", name(&successor));
        assert!(why.message.contains(&taken), "{why:?}");
        assert_eq!(epic::line(&epic), [epic, successor.clone()]);
        machine.resumes(&successor).unwrap();
    }
}

/// REQ-DAEMON-029: a process that goes as it picks an epic up, whenever that is, leaves an epic
/// going on from it, or that epic as it was; and one run at most goes on from it after.
#[test]
fn a_pick_up_cut_short_leaves_an_epic_in_place_or_none() {
    let machine = Machine::new();
    let (mut placed, mut none) = (0, 0);
    let mut waits = Duration::from_micros(200);
    let until = Instant::now() + Duration::from_secs(60);
    // Of each some, however fast this machine is: waiting less after one in place, else more.
    while placed + none < 100 || placed.min(none) < 10 {
        assert!(
            Instant::now() < until,
            "{placed} in place, {none} not, {waits:?}"
        );
        let epic = machine.saved();
        let kept = epic.parent().unwrap().to_owned();
        let mut going = told(&machine, &format!("resume {}", epic.display()));
        said_by(&mut going);
        std::thread::sleep(waits.mul_f64(rand::random_range(0.5..1.5)));
        going.kill().unwrap();
        going.wait().unwrap();
        let claim = fs::read_to_string(epic.join(".taken"));
        if let Some(successor) = &other(&machine, &[&epic]) {
            placed += 1;
            waits = waits.mul_f64(0.8);
            // Whether or not it had claimed it.
            assert!(claim.is_err() || claim.unwrap() == format!("{}\n", name(successor)));
            let why = epic::checked(&machine.places, &epic, &Check::default()).unwrap_err();
            let Uncarried::Stands(why) = why else {
                panic!("{why:?}");
            };
            assert!(why.contains(&name(successor)), "{why}");
            assert_eq!(epic::liveness(successor), Liveness::Stopped);
            machine.resumes(successor).unwrap();
        } else {
            none += 1;
            waits = (waits + Duration::from_micros(10)).mul_f64(1.25);
            assert!(claim.is_err());
            machine.resumes(&epic).unwrap();
        }
        assert!(recorded(epic.as_path()).len() == 3);
        fs::remove_dir_all(kept).unwrap();
    }
}

/// Lines written by the run itself and by several processes beside it are each whole.
#[test]
fn what_several_write_at_once_is_whole() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    let note = format!("note {}", epic.path().display());
    let mut beside: Vec<Child> = (0..3).map(|_| told(&machine, &note)).collect();
    std::thread::scope(|scope| {
        for _ in 0..4 {
            scope.spawn(|| {
                for _ in 0..50 {
                    let spent = said(json!({"cost": 0.5, "output_tokens": 1}));
                    epic.write("spending", spent).unwrap();
                }
            });
        }
    });
    for one in &mut beside {
        assert!(one.wait().unwrap().success());
    }
    epic.end(Ending::Done).unwrap();
    let whole = recorded(epic.path());
    let count = |event: &str| whole.iter().filter(|one| one["event"] == event).count();
    assert_eq!((count("backed"), count("spending")), (150, 201));
}

// ------------------------------------------------------------- what stands in the way

/// A copy of an epic made while it ran holds a lock nothing holds, which says nothing of the run.
#[test]
fn a_copy_of_an_epic_made_while_it_ran_is_not_known_to_have_stopped() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    let at = epic.path().to_owned();
    let aside = machine.root.join("aside");
    fs::create_dir(&aside).unwrap();
    for one in fs::read_dir(&at).unwrap() {
        let one = one.unwrap();
        fs::copy(one.path(), aside.join(one.file_name())).unwrap();
    }
    fs::rename(&at, machine.root.join("before")).unwrap();
    fs::rename(&aside, &at).unwrap();
    assert_eq!(epic::liveness(&at), Liveness::Unknown);
    let why = refused(machine.resumes(&at));
    assert_eq!(why.code, Some(409));
    // One whose lock cannot be asked is not known either, and one with none is as it says.
    fs::remove_file(at.join(".held")).unwrap();
    assert_eq!(epic::liveness(&at), Liveness::Unknown);
    symlink("epic.jsonl", at.join(".held")).unwrap();
    assert_eq!(epic::liveness(&at), Liveness::Unknown);
    epic.end(Ending::Done).unwrap();
}

/// REQ-DAEMON-029: a pick-up that cannot claim its epic is taken back, and leaves it as it was.
#[test]
fn a_pick_up_that_cannot_claim_leaves_nothing() {
    let machine = Machine::new();
    let epic = machine.saved();
    fs::set_permissions(&epic, fs::Permissions::from_mode(0o555)).unwrap();
    if fs::write(epic.join("tried"), "").is_ok() {
        eprintln!("not asked: whoever runs this may write anywhere");
        return;
    }
    let before = machine.files();
    let why = refused(machine.resumes(&epic));
    assert_eq!(why.code, Some(409));
    let said = "the epic going on from it could not be made (Permission denied)";
    assert!(why.message.contains(said), "{why}");
    assert!(before == machine.files());
    let kept = fs::read_dir(epic.parent().unwrap()).unwrap();
    assert_eq!(kept.count(), 2, "the epic and the lock of the directory");
    fs::set_permissions(&epic, fs::Permissions::from_mode(0o755)).unwrap();
    machine.resumes(&epic).unwrap();
}

/// REQ-DAEMON-029: a pick-up that fails half way, its process living on, leaves no epic and that
/// one to another; or, where it was claimed already, the epic the claim names, and that alone.
#[test]
fn a_pick_up_that_fails_half_way_leaves_one_epic_to_go_on_from() {
    for claimed in [false, true] {
        let machine = Machine::new();
        let epic = machine.saved();
        let kept = epic.parent().unwrap().to_owned();
        let before = machine.files();
        let unsynced = if claimed { &epic } else { &kept };
        let may = |mode| fs::set_permissions(unsynced, fs::Permissions::from_mode(mode)).unwrap();
        let begins = EpicBegins {
            resumes: Some(epic.clone()),
            ..machine.begins()
        };
        let made = Making(machine.places.clone()).epic_where(begins, |_| {
            // Written in, and not opened to be put on disk.
            may(0o300);
            Ok(())
        });
        let opens = fs::read_dir(unsynced).is_ok();
        may(0o755);
        if opens {
            eprintln!("not asked: whoever runs this may read anywhere");
            return;
        }
        let why = refused(made);
        assert_eq!(why.code, Some(409), "{why:?}");
        let said = "the epic going on from it could not be made (Permission denied)";
        assert!(why.message.contains(said), "{why}");
        let beside = fs::read_dir(&kept).unwrap().count();
        if !claimed {
            assert!(before == machine.files());
            assert_eq!(beside, 2, "the epic and the lock of the directory");
            machine.resumes(&epic).unwrap();
            continue;
        }
        assert_eq!(beside, 3, "the epic that goes on from it too");
        let made = other(&machine, &[&epic]).unwrap();
        let claim = fs::read_to_string(epic.join(".taken")).unwrap();
        assert_eq!(claim, format!("{}\n", name(&made)));
        let why = refused(machine.resumes(&epic));
        assert!(why.message.contains("picked up already by"), "{why}");
        machine.resumes(&made).unwrap();
    }
}

/// REQ-DAEMON-029: one whose epic cannot be moved into its place claims nothing and leaves none.
#[cfg(target_os = "linux")]
#[test]
fn a_pick_up_not_put_in_place_leaves_nothing() {
    let machine = Machine::new();
    let epic = machine.saved();
    let before = machine.files();
    let mut going = told(&machine, &format!("unmoved {}", epic.display()));
    let why = said_by(&mut going);
    assert!(why.contains("(Input/output error)"), "{why}");
    assert!(going.wait().unwrap().success());
    assert!(before == machine.files());
    let kept = fs::read_dir(epic.parent().unwrap()).unwrap();
    assert_eq!(kept.count(), 2, "the epic and the lock of the directory");
    machine.resumes(&epic).unwrap();
}

/// REQ-DAEMON-029: an epic made where nothing says which file its lock is, by the handle that
/// Linux alone gives one, has none, and says so;
/// one that would go on from another is refused, and that one is left to be picked up.
#[cfg(target_os = "linux")]
#[test]
fn an_epic_whose_lock_cannot_be_told_goes_on_from_none() {
    let machine = Machine::new();
    let epic = machine.saved();
    // Its own lock is told by its number alone, so that what is refused is not of that one.
    began_again(&epic, |began| {
        began["held"].as_object_mut().unwrap().remove("handle");
    });
    let mut going = told(&machine, &format!("untold {}", epic.display()));
    let said = std::io::read_to_string(going.stdout.take().unwrap()).unwrap();
    going.wait().unwrap();
    let said = said.lines().filter_map(|one| one.split_once("said "));
    let said: Vec<&str> = said.map(|one| one.1).collect();
    let [made, why] = said[..] else {
        panic!("{said:?}");
    };
    let made = epic.with_file_name(made);
    assert!(!made.join(".held").exists());
    assert_eq!(recorded(&made)[0].get("held"), None);
    assert!(why.contains("cannot hold its lock"), "{why}");
    assert_eq!(other(&machine, &[&epic, &made]), None);
    assert!(!epic.join(".taken").exists());
    machine.resumes(&epic).unwrap();
}

/// REQ-DAEMON-029: progress that is there and cannot be read now is not progress there is none
/// of: the epic is left for when it can be.
#[test]
fn an_epic_whose_progress_cannot_be_read_now_is_picked_up_later() {
    let machine = Machine::new();
    let epic = machine.saved();
    let progress = epic.join("resume.jsonl");
    let before = machine.files();
    let may = |mode| fs::set_permissions(&progress, fs::Permissions::from_mode(mode)).unwrap();
    may(0o000);
    if fs::read(&progress).is_ok() {
        eprintln!("not asked: whoever runs this may read anywhere");
        return;
    }
    let why = refused(machine.resumes(&epic));
    may(0o644);
    assert_eq!((why.code, why.fields.get("unsaved")), (Some(409), None));
    let said = "its saved progress cannot be read (Permission denied)";
    assert!(why.message.contains(said), "{why}");
    assert!(before == machine.files());
    machine.resumes(&epic).unwrap();
}

/// REQ-DAEMON-029: an epic says its line's spend is counted by the rule only where that of every
/// epic before it is.
#[test]
fn a_line_is_counted_by_the_rule_only_where_all_of_it_is() {
    let machine = Machine::new();
    let (ruled, old) = (machine.saved(), machine.saved());
    began_again(&old, |began| {
        began.as_object_mut().unwrap().remove("cost_accounting");
    });
    let says = |from: &Path| {
        let made = machine.resumes(from).unwrap();
        recorded(made.path())[0].get("cost_accounting").cloned()
    };
    assert!(says(&ruled).is_some());
    assert_eq!(says(&old), None);
}

/// Writes an epic's first line again, changed.
fn began_again(epic: &Path, changes: impl FnOnce(&mut Value)) {
    let record = epic.join("epic.jsonl");
    let said = fs::read_to_string(&record).unwrap();
    let (began, rest) = said.split_once('\n').unwrap();
    let mut began: Value = serde_json::from_str(began).unwrap();
    changes(&mut began);
    fs::write(&record, format!("{began}\n{rest}")).unwrap();
}

/// A machine an epic cannot be written down on turned nothing down: its epic did not go wrong as
/// it was given, and is not told of as refused.
#[test]
fn an_epic_nobody_can_write_down_is_no_refusal() {
    let machine = Machine::new();
    fs::write(machine.places.data.parent().unwrap(), "in the way").unwrap();
    let why = refused(machine.epic(machine.begins()));
    assert_eq!((&*why.kind, why.code), ("InternalError", None), "{why}");
    let said = "The record cannot be made: ";
    assert!(why.message.starts_with(said), "{why}");
}

/// REQ-DAEMON-029: what refuses a pick-up under its lock leaves the epic to another.
#[test]
fn a_pick_up_refused_as_it_is_made_leaves_the_epic_to_another() {
    let machine = Machine::new();
    let epic = machine.saved();
    let making = Making(machine.places.clone());
    let begins = || EpicBegins {
        resumes: Some(epic.clone()),
        ..machine.begins()
    };
    let before = machine.files();
    let made = making.epic_where(begins(), |taking| {
        assert_eq!(taking.spent.unwrap().cost, 0.0);
        assert!(taking.certified);
        Err(Failure::refused(409, "its budget is spent"))
    });
    assert_eq!(refused(made).message, "its budget is spent");
    assert!(before == machine.files());
    making.epic(begins()).unwrap();
}

/// REQ-DAEMON-029: what an epic may cost is its line's: looked at again as it is picked up, by
/// what the line has spent by then, whatever was left of it as the run was admitted.
#[test]
fn a_pick_up_is_held_to_what_its_line_spent_by_then() {
    let machine = Machine::new();
    let epic = machine.saved();
    // What a record says last is all it spent.
    let spends = |cost: f64| {
        let at = epic.join("epic.jsonl");
        let mut record = fs::OpenOptions::new().append(true).open(at).unwrap();
        let said = json!({"event": "usage", "at": "2026-01-01T00:00:00.000Z", "cost": cost});
        writeln!(record, "{said}").unwrap();
    };
    let limit = |most| {
        Some(Limit {
            most,
            graceful: true,
        })
    };
    let budget = |most| Budget {
        cost: limit(most),
        duration: limit(60.0),
        ..Budget::default()
    };
    let begins = |cap: &Cap| EpicBegins {
        resumes: Some(epic.clone()),
        cap: cap.clone(),
        ..machine.begins()
    };
    spends(1.25);
    let cap = Cap::new(budget(2.0), Strictness::Exact);
    let admitted = cap.over(epic::outlay(&epic), epic::certified(&epic), &epic);
    assert_eq!(admitted.unwrap(), budget(0.75));
    spends(2.25);
    let before = machine.files();
    let why = refused(machine.epic(begins(&cap)));
    let own = name(&epic);
    let said = format!(
        "{own} cannot be resumed: its line has spent $2.25 of cost=2 already; raise budget.cost \
         to go on"
    );
    assert_eq!((why.code, why.message), (Some(409), said));
    assert!(before == machine.files() && cap.left.get().is_none());

    // One that holds takes what is left by now, and that is what the run goes on by.
    let cap = Cap::new(budget(5.0), Strictness::Exact);
    let made = machine.epic(begins(&cap)).unwrap();
    assert_eq!(cap.left.get(), Some(&budget(2.75)));
    assert_eq!(recorded(made.path())[0]["spent_before"], 2.25);
}

/// REQ-DAEMON-029: a commit a partial clone left out is looked for here alone.
#[test]
fn a_commit_is_never_fetched_from_another_machine() {
    let machine = Machine::new();
    let (fetched, reach) = (machine.root.join("fetched"), machine.root.join("reach"));
    let script = format!("#!/bin/sh\ntouch '{}'\nexit 1\n", fetched.display());
    fs::write(&reach, script).unwrap();
    fs::set_permissions(&reach, fs::Permissions::from_mode(0o755)).unwrap();
    let git = |said: &[&str]| {
        let mut git = Command::new("git");
        git.current_dir(&machine.workspace)
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .args(["-c", "user.name=x", "-c", "user.email=x"])
            .args(said)
            .stderr(Stdio::null());
        git.status().unwrap().success()
    };
    assert!(git(&["init", "-q"]));
    assert!(git(&["commit", "-q", "--allow-empty", "-m", "one"]));
    for (key, value) in [
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.url", "ssh://example.invalid/r.git"),
        ("remote.origin.promisor", "true"),
        ("core.sshCommand", reach.to_str().unwrap()),
    ] {
        assert!(git(&["config", key, value]));
    }
    let missing = "0123456789abcdef0123456789abcdef01234567";
    git(&["cat-file", "-e", &format!("{missing}^{{commit}}")]);
    assert!(fetched.exists(), "the git here tries to fetch no commit");
    fs::remove_file(&fetched).unwrap();

    let epic = machine.saved();
    epic::note(&epic, "imported", said(json!({"head": missing}))).unwrap();
    assert!(epic::foreign(&epic).ends_with("has no commit 0123456789ab"));
    assert!(!fetched.exists());
}

// ------------------------------------------------------------------ files and logs

/// Of a file made whole: its mode as given, one there already as it was, and nothing left.
#[test]
fn a_file_is_made_whole_or_not_at_all() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().join("claim");
    epic::creates(&at, b"one\n", 0o600).unwrap();
    assert_eq!(fs::metadata(&at).unwrap().mode() & 0o7777, 0o600);
    let why = epic::creates(&at, b"two\n", 0o600).unwrap_err();
    assert_eq!(why.kind(), std::io::ErrorKind::AlreadyExists);
    let link = root.path().join("link");
    symlink("nowhere", &link).unwrap();
    let why = epic::creates(&link, b"two\n", 0o644).unwrap_err();
    assert_eq!(why.kind(), std::io::ErrorKind::AlreadyExists);
    assert_eq!(fs::read_link(&link).unwrap(), Path::new("nowhere"));
    epic::creates(&root.path().join("gone/claim"), b"", 0o600).unwrap_err();
    assert_eq!(fs::read(&at).unwrap(), b"one\n");
    assert_eq!(fs::read_dir(root.path()).unwrap().count(), 2);
}

/// One cut off as it is written, put on disk or put in its place is not there, nor is anything
/// beside it.
#[cfg(target_os = "linux")]
#[test]
fn a_file_not_made_leaves_nothing() {
    for calls in [&[libc::SYS_write][..], &[libc::SYS_fsync], LINKS] {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("claim");
        let made = std::thread::spawn(move || {
            fails_at(calls);
            epic::creates(&at, b"one\n", 0o600).map_err(|why| why.raw_os_error())
        });
        assert_eq!(made.join().unwrap(), Err(Some(libc::EIO)));
        assert_eq!(fs::read_dir(root.path()).unwrap().count(), 0, "{calls:?}");
    }
}

/// A link put in the place of the file written beside, before that is given its name, is named
/// itself: what it leads to gets no other name.
#[test]
fn a_link_put_in_the_way_of_a_file_being_made_is_not_followed() {
    let said = vec![b'x'; 8 << 20];
    for _ in 0..50 {
        let root = tempfile::tempdir().unwrap();
        let (under, secret) = (root.path().join("in"), root.path().join("secret"));
        fs::create_dir(&under).unwrap();
        fs::write(&secret, "secret\n").unwrap();
        let (at, lead, within) = (under.join("copy"), secret.clone(), under.clone());
        let swaps = std::thread::spawn(move || {
            let until = Instant::now() + Duration::from_secs(10);
            while Instant::now() < until {
                if let Some(one) = fs::read_dir(&within).unwrap().flatten().next() {
                    return one.file_name() != "copy"
                        && fs::remove_file(one.path()).is_ok()
                        && symlink(&lead, one.path()).is_ok();
                }
            }
            false
        });
        let _ = epic::creates(&at, &said, 0o600);
        swaps.join().unwrap();
        assert_eq!(fs::metadata(&secret).unwrap().nlink(), 1);
        assert_eq!(fs::read(&secret).unwrap(), b"secret\n");
        // Otherwise it was in its place, or gone, before it could be put in the way.
        if fs::symlink_metadata(&at).is_ok_and(|one| one.is_symlink()) {
            return;
        }
    }
    panic!("none was put in the way in time");
}

/// The logs of a session are those of its own, as its CLI lays them out, through no link.
#[test]
fn a_sessions_logs_are_found_through_no_link() {
    let root = tempfile::tempdir().unwrap();
    let (epic, home) = (root.path().join("epic"), root.path().join("cli"));
    let kept = epic.join("sessions/claude/projects/p");
    fs::create_dir_all(&kept).unwrap();
    fs::create_dir_all(kept.join("s[1]/subagents/deep")).unwrap();
    fs::create_dir_all(&home).unwrap();
    for one in ["s[1].jsonl", "s1.jsonl", "s[1]/subagents/deep/a.jsonl"] {
        fs::write(kept.join(one), "{}").unwrap();
    }
    fs::write(epic.join("epic.jsonl"), "{\"event\": \"began\"}\n").unwrap();
    let elsewhere = root.path().join("s[1].jsonl");
    fs::write(&elsewhere, "{}").unwrap();
    fs::create_dir(epic.join("sessions/claude/projects/q")).unwrap();
    symlink(
        &elsewhere,
        epic.join("sessions/claude/projects/q/s[1].jsonl"),
    )
    .unwrap();
    symlink(root.path(), epic.join("sessions/claude/projects/r")).unwrap();
    let profile = hmz_daemon::wire::harness::Profile {
        logs: vec![
            "projects/*/{ident}.jsonl".into(),
            "projects/*/{ident}/subagents/**/*.jsonl".into(),
        ],
        ..hmz_daemon::wire::harness::Profile::default()
    };
    let mut session = epic::Kept {
        backend: "claude".into(),
        ident: "s[1]".into(),
        at: "sessions/claude".into(),
        name: "ada-claude@local-s-1".into(),
        ..epic::Kept::default()
    };
    let logs = |session: &epic::Kept| {
        let logs = epic::logs(&epic, session, &profile, &home).into_iter();
        logs.map(|one| one.0).collect::<Vec<_>>()
    };
    let own = [
        "projects/p/s[1].jsonl",
        "projects/p/s[1]/subagents/deep/a.jsonl",
    ];
    assert_eq!(logs(&session), own);
    for ident in ["", "..", "a/b", "gone"] {
        session.ident = ident.into();
        assert!(logs(&session).is_empty(), "{ident}");
    }

    // The links an early release kept: into the epic, or into the CLI's home of a run of here.
    session.at = String::new();
    let links = epic.join("sessions").join(&session.name);
    fs::create_dir(&links).unwrap();
    fs::write(home.join("own.jsonl"), "{}").unwrap();
    symlink(home.join("own.jsonl"), links.join("own.jsonl")).unwrap();
    symlink(kept.join("s1.jsonl"), links.join("within.jsonl")).unwrap();
    symlink(&elsewhere, links.join("secret.jsonl")).unwrap();
    symlink("gone", links.join("dangling.jsonl")).unwrap();
    assert_eq!(logs(&session), ["own.jsonl", "within.jsonl"]);
    fs::write(epic.join("manifest.json"), "{}").unwrap();
    assert_eq!(logs(&session), ["within.jsonl"]);
}

/// A session of a harness's own is copied into a chat through no link.
#[test]
fn a_session_adopted_is_copied_through_no_link() {
    let machine = Machine::new();
    let home = machine.root.join("cli");
    fs::create_dir_all(home.join("p")).unwrap();
    fs::write(home.join("p/x.jsonl"), "x").unwrap();
    fs::write(machine.root.join("secret"), "s").unwrap();
    symlink("../../secret", home.join("p/linked")).unwrap();
    symlink(&machine.root, home.join("out")).unwrap();
    let agent = epic::Agent {
        backend: "claude".into(),
        name: "ada".into(),
        ..epic::Agent::default()
    };
    let adopts = |under: &str| {
        let files = [
            ("p/x.jsonl".to_owned(), home.join("p/x.jsonl")),
            (under.to_owned(), home.join(under)),
        ];
        epic::adopted(
            &machine.places,
            &machine.workspace,
            &agent,
            "s",
            &files,
            "t",
        )
    };
    for under in ["p/linked", "out/secret", "../secret", "p/gone", "p"] {
        let why = adopts(under).unwrap_err();
        assert!(why.starts_with("s cannot be continued: "), "{why}");
    }
    assert!(epic::chats(&machine.places, None).is_empty());
    fs::write(home.join("p/y"), "y").unwrap();
    let chat = adopts("p/y").unwrap();
    assert_eq!(fs::read(chat.join("sessions/claude/p/y")).unwrap(), b"y");
    assert_eq!(epic::chats(&machine.places, None), [chat]);
}

/// A holder that cannot be said is not written, since a `held` line says one.
#[test]
fn a_holder_not_known_is_not_written() {
    let machine = Machine::new();
    let epic = machine.epic(machine.begins()).unwrap();
    let mut session = SessionLine {
        agent: "ada".into(),
        backend: "claude".into(),
        ident: "s1".into(),
        holder: Some(json!({"kind": "native", "limitations": []})),
        ..SessionLine::default()
    };
    epic.session(&session).unwrap();
    session.holder = None;
    epic.held(&session).unwrap();
    epic.end(Ending::Done).unwrap();
    let own = recorded(epic.path());
    assert!(own.iter().all(|one| one["event"] != "held"), "{own:?}");
}

/// A directory on the way that may be searched and not read stops nothing.
#[test]
fn a_session_is_reached_through_a_directory_that_cannot_be_read() {
    let machine = Machine::new();
    let passed = machine.root.join("passed");
    let home = passed.join("cli");
    fs::create_dir_all(&home).unwrap();
    fs::write(home.join("x.jsonl"), "x").unwrap();
    fs::set_permissions(&passed, fs::Permissions::from_mode(0o311)).unwrap();
    let agent = epic::Agent {
        backend: "claude".into(),
        name: "ada".into(),
        ..epic::Agent::default()
    };
    let files = [("x.jsonl".to_owned(), home.join("x.jsonl"))];
    let (places, at) = (&machine.places, &machine.workspace);
    let chat = epic::adopted(places, at, &agent, "s", &files, "t");
    let seen = epic::reached(&home.join("x.jsonl"));
    fs::set_permissions(&passed, fs::Permissions::from_mode(0o755)).unwrap();
    assert!(seen);
    let kept = chat.unwrap().join("sessions/claude/x.jsonl");
    assert_eq!(fs::read(kept).unwrap(), b"x");
}

fn chatting(machine: &Machine) -> ChatBegins {
    ChatBegins {
        task: "hello".into(),
        workspace: machine.workspace.clone(),
        agent: json!({"agent": "chat", "backend": "claude", "name": "ada"}),
        ..ChatBegins::default()
    }
}

fn chats(machine: &Machine) -> Arc<dyn Record> {
    let making = Making(machine.places.clone());
    making.chat(chatting(machine)).unwrap()
}

/// A fork has sessions of its own, wherever the chat it is of keeps them, and is held and titled
/// as that chat is.
#[test]
fn a_fork_shares_no_session_with_its_chat() {
    let machine = Machine::new();
    let begins = ChatBegins {
        prefer: Some("quality".into()),
        permission: Some("read-only".into()),
        workdir: "sub".into(),
        env: "local".into(),
        backup: vec!["own".into()],
        ..chatting(&machine)
    };
    let chat = Making(machine.places.clone()).chat(begins).unwrap();
    let session = SessionLine {
        agent: "ada".into(),
        backend: "claude".into(),
        ident: "s1".into(),
        ..SessionLine::default()
    };
    chat.session(&session).unwrap();
    chat.end(Ending::Stopped).unwrap();
    let moved = machine.root.join("moved");
    fs::create_dir_all(moved.join("claude")).unwrap();
    fs::write(moved.join("claude/s1.jsonl"), "one\n").unwrap();
    let sessions = chat.path().join("sessions");
    let _ = fs::remove_dir_all(&sessions);
    symlink(&moved, &sessions).unwrap();

    let title = said(json!({"title": "Greeting"}));
    epic::note(chat.path(), "set", title).unwrap();
    let fork = epic::forked(chat.path()).unwrap();
    let title = epic::read_chat(&fork).unwrap().unwrap().title;
    assert_eq!(title, "Greeting", "and not its first line");
    fs::write(fork.join("sessions/claude/s1.jsonl"), "two\n").unwrap();
    assert_eq!(fs::read(moved.join("claude/s1.jsonl")).unwrap(), b"one\n");
    let began = |at: &Path| -> Value {
        let said = fs::read_to_string(at.join("chat.jsonl")).unwrap();
        serde_json::from_str(said.lines().next().unwrap()).unwrap()
    };
    let (was, is) = (began(chat.path()), began(&fork));
    for held in ["prefer", "permission", "workdir", "env", "backup"] {
        assert!(!is[held].is_null() && is[held] == was[held], "{held}: {is}");
    }
    for said in ["agent", "backend", "name"] {
        assert_eq!(is["agents"][0][said], was["agents"][0][said], "{is}");
    }
}

/// Asking whether a chat goes, and adding to it from outside, keep nobody from going on in it.
#[test]
fn a_chat_being_read_is_carried_on() {
    let machine = Machine::new();
    let chat = chats(&machine);
    chat.end(Ending::Stopped).unwrap();
    let at = chat.path();
    let done = std::sync::atomic::AtomicBool::new(false);
    let asked = std::sync::atomic::Ordering::Relaxed;
    std::thread::scope(|scope| {
        for _ in 0..2 {
            scope.spawn(|| {
                while !done.load(asked) {
                    epic::liveness(at);
                    std::thread::yield_now();
                }
            });
        }
        let goes: Vec<_> = (0..200)
            .map(|_| {
                let again = Making(machine.places.clone()).reopen(at, "more")?;
                let other = Making(machine.places.clone()).reopen(at, "more");
                let refused = other.is_err();
                again.end(Ending::Stopped).unwrap();
                Ok::<_, Failure>(refused)
            })
            .collect();
        done.store(true, asked);
        for one in goes {
            assert!(
                one.expect("a chat only read is carried on"),
                "carried on twice"
            );
        }
    });
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// INV-DAEMON-002: whatever an epic is given to say, what it writes is its schema's.
    #[test]
    fn what_an_epic_is_given_is_written_as_its_schema_has_it(
        flow in ".{0,12}", task in ".{0,40}", attempt in "[A-Za-z0-9_-]{8,32}",
        envs in prop::collection::vec("[a-z]{1,4}=.{0,8}", 0..3),
        param in ".{0,8}", resumable: bool, ai: bool,
        sessions in prop::collection::vec((".{1,8}", ".{0,6}", ".{1,10}"), 0..4),
        calls in prop::collection::vec((".{0,10}", ".{0,10}", 0..3), 0..4),
        spent in prop::option::of(0.0..1e6),
    ) {
        let machine = Machine::new();
        let epic = machine.epic(EpicBegins {
            flow: flow.clone(), task: task.clone(), attempt: attempt.clone(),
            envs: envs.clone(), params: json!({param.as_str(): [param.as_str(), 1.5, null]}),
            resumable, ai, ..machine.begins()
        }).unwrap();
        for (agent, provider, ident) in &sessions {
            epic.session(&SessionLine {
                agent: agent.clone(), backend: "codex".into(), provider: provider.clone(),
                ident: ident.clone(), ..SessionLine::default()
            }).unwrap();
        }
        let mut records = BTreeSet::new();
        for (flow, task, how) in &calls {
            let call = epic.called(flow, task, resumable).unwrap();
            call.end(match how {
                0 => Ending::Done,
                1 => Ending::Stopped,
                _ => Ending::Failed(String::new()),
            }).unwrap();
        }
        if let Some(cost) = spent {
            epic.keep("spending", said(json!({"cost": cost}))).unwrap();
        }
        epic.end(Ending::Done).unwrap();
        let own = recorded(epic.path());
        prop_assert_eq!(&own[0]["flow"], &json!(flow));
        prop_assert_eq!(&own[0]["task"], &json!(task));
        prop_assert_eq!(&own[0]["envs"], &json!(envs));
        prop_assert_eq!(own.last().unwrap()["event"].as_str(), Some("ended"));
        for one in own.iter().filter(|one| one["event"] == "called") {
            let record = one["epic"].as_str().unwrap();
            prop_assert!(records.insert(record.to_owned()));
            prop_assert_eq!(lines(&epic.path().join(record), &RECORD).len(), 2);
        }
        prop_assert_eq!(records.len(), calls.len());
        prop_assert_eq!(epic.path().join("resume.jsonl").exists(), resumable);
    }
}
