//! What reading a long record holds in memory: as much as its longest line and what it says, never
//! the record. What an allocator was once given for it, it may keep for good.

use std::alloc::{GlobalAlloc, Layout, System};
use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Mutex, PoisonError};

use hmz_daemon::epic::{self, Had, Liveness};
use hmz_daemon::places::Places;
use serde_json::{Value, json};

/// Counts what is held, and the most that was since it was last asked.
struct Counts;

static HELD: AtomicUsize = AtomicUsize::new(0);
static MOST: AtomicUsize = AtomicUsize::new(0);

// SAFETY: the system's own allocator does all of it.
unsafe impl GlobalAlloc for Counts {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let held = HELD.fetch_add(layout.size(), Ordering::Relaxed) + layout.size();
        MOST.fetch_max(held, Ordering::Relaxed);
        unsafe { System.alloc(layout) }
    }

    unsafe fn dealloc(&self, at: *mut u8, layout: Layout) {
        HELD.fetch_sub(layout.size(), Ordering::Relaxed);
        unsafe { System.dealloc(at, layout) }
    }
}

#[global_allocator]
static COUNTS: Counts = Counts;

/// What is held is counted for the whole process, so that its tests go one after another.
static ALONE: Mutex<()> = Mutex::new(());

/// What was held at the most while something was done, and what still is of it, in bytes.
fn holds<T>(does: impl FnOnce() -> T) -> (T, usize, usize) {
    let before = HELD.load(Ordering::Relaxed);
    MOST.store(before, Ordering::Relaxed);
    let done = does();
    let most = MOST.load(Ordering::Relaxed) - before;
    (
        done,
        most,
        HELD.load(Ordering::Relaxed).saturating_sub(before),
    )
}

fn written(at: &Path, lines: impl Iterator<Item = Value>) -> usize {
    let mut to = BufWriter::new(File::create(at).unwrap());
    for line in lines {
        writeln!(to, "{line}").unwrap();
    }
    to.into_inner().unwrap().metadata().unwrap().len() as usize
}

const MB: usize = 1 << 20;
const AT: &str = "2026-01-01T00:00:00.000Z";

/// An epic that ran for days is told of, what its flow kept along with it, and little is held for
/// it meanwhile and nothing after.
#[test]
fn a_long_record_is_never_held_whole() {
    let _alone = ALONE.lock().unwrap_or_else(PoisonError::into_inner);
    let root = tempfile::tempdir().unwrap();
    let own = |name: &str| root.path().join(name).join("hmz");
    let places = Places {
        config: own("config"),
        data: own("data"),
        state: own("state"),
        cache: own("cache"),
        machine: own("run"),
    };
    let workspace = root.path().join("w");
    fs::create_dir(&workspace).unwrap();
    let kept = epic::under(&places.epics_dir(), &workspace);
    let at = kept.join("20260101T000000.000Z-abcdef");
    fs::create_dir_all(&at).unwrap();
    let began = |flow: &str| {
        json!({"event": "began", "at": AT, "flow": flow, "ref": flow, "kind": "flow", "task": "t",
            "workspace": workspace, "agents": [], "resumable": true, "cost_accounting": 4})
    };
    let spends = |k: u32| json!({"event": "spending", "at": AT, "cost": k, "output_tokens": k, "seconds": k});
    let called = "epic.local-g_1.jsonl";
    let ended = json!({"event": "ended", "at": AT, "how": "done"});
    let lines = || (0..15_000).map(spends);
    let tells =
        json!({"event": "called", "at": AT, "flow": "local:g", "task": "u", "epic": called});
    let own = [began("local:f"), tells].into_iter().chain(lines());
    let size = written(&at.join("epic.jsonl"), own.chain([ended.clone()]));
    let its = [began("local:g")]
        .into_iter()
        .chain(lines())
        .chain([ended.clone()]);
    written(&at.join(called), its);
    let call =
        json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": "local:f"});
    let keeps = |k: usize| json!({"t": "set", "id": 1, "key": format!("k{}", k % 4), "value": "v".repeat(500) + &k.to_string()});
    let journal = [json!({"t": "journal", "v": 1}), call];
    let journal = journal.into_iter().chain((0..3_000).map(keeps));
    let saved = written(&at.join("resume.jsonl"), journal);
    assert!(size > MB && saved > MB, "{size} and {saved} bytes");

    // Whatever is made once and kept, as a pattern is, is made before anything is counted.
    let short = kept.join("20260101T000001.000Z-abcdef");
    fs::create_dir(&short).unwrap();
    let lines = [began("local:f"), spends(1), ended.clone()];
    written(&short.join("epic.jsonl"), lines.into_iter());
    let journal = fs::read_to_string(at.join("resume.jsonl")).unwrap();
    let journal: Vec<&str> = journal.lines().take(3).collect();
    fs::write(short.join("resume.jsonl"), journal.join("\n") + "\n").unwrap();
    let reads = |at: &Path| {
        // Each with what it held at the most and what is held after, less what it is to give.
        let mut told: Vec<(&str, usize, usize)> = Vec::new();
        let mut tells = |name, given: usize, does: &dyn Fn() -> bool| {
            let (there, most, after) = holds(does);
            assert!(there, "{name} of {}", at.display());
            told.push((name, most.saturating_sub(given), after));
        };
        tells("read", 0, &|| epic::read(&places, at).unwrap().is_some());
        tells("read_some", 0, &|| epic::read_some(&places, at).is_some());
        tells("sessions", 0, &|| epic::sessions(at).0.is_empty());
        tells("tree", 0, &|| epic::tree(at).len() < 2);
        tells("foreign", 0, &|| epic::foreign(at).is_empty());
        tells("historical", 0, &|| !epic::historical(at));
        tells("liveness", 0, &|| epic::liveness(at) != Liveness::Running);
        tells("outlay", 0, &|| {
            epic::outlay(at).is_none_or(|one| one.cost > 0.0)
        });
        tells("state", 0, &|| {
            epic::state(at, "").is_ok_and(|one| !one.is_empty())
        });
        tells("state_some", 0, &|| !epic::state_some(at, "").is_empty());
        // A run that picks it up is given the journal itself.
        tells("picks_up", saved, &|| epic::picks_up(&places, at));
        told
    };
    reads(&short);
    let told = reads(&at);
    // What is held after was held by the allocator alone, if by anybody.
    let kept: Vec<_> = told.iter().filter(|one| one.2 > MB / 16).collect();
    assert!(kept.is_empty(), "still held, in bytes: {kept:?}");
    let much: Vec<_> = told.iter().filter(|one| one.1 > MB / 2).collect();
    assert!(much.is_empty(), "held at the most, in bytes: {much:?}");

    // And it says what it says.
    let ran = epic::read(&places, &at).unwrap().unwrap();
    assert_eq!(ran.how, "done");
    assert_eq!(ran.spent.unwrap()["cost"].as_f64(), Some(14_999.0));
    assert_eq!(epic::tree(&at)[0].how, "done");
    let state = epic::state(&at, "").unwrap().read();
    let last = state["k3"].as_str().unwrap();
    assert!(last.ends_with("v2999"), "{last}");
    assert_eq!(state.len(), 4);
}

/// A list nobody searches goes over no task: one can be as long as whoever wrote it liked.
#[test]
fn a_task_nobody_searches_is_not_gone_over() {
    let _alone = ALONE.lock().unwrap_or_else(PoisonError::into_inner);
    let had = Had {
        flow: "local:f".into(),
        task: "Sweep ".repeat(MB / 6 + 1),
        ..Had::default()
    };
    for (how, flow, is_found) in [
        ("", "", true),
        ("done", "local:f", true),
        ("failed", "", false),
        ("", "local:g", false),
    ] {
        let (found, most, _) = holds(|| epic::found(&had, "done", how, flow, ""));
        assert_eq!(found, is_found, "{how} {flow}");
        assert!(most < MB / 16, "{how} {flow}: {most} bytes at the most");
    }
    // Nor is one of another ending or flow, whatever is searched for.
    let (found, most, _) = holds(|| epic::found(&had, "done", "failed", "", "sweep"));
    assert!(!found && most < MB / 16, "{most} bytes at the most");
    assert!(epic::found(&had, "done", "", "", "sWEEP"));
}
