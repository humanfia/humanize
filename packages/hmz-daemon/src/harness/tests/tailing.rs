//! What a CLI keeps on another machine, copied here. The other machine is the double's, whose
//! commands are run by the shell of this one in a directory of the test's own.

use std::fs;
use std::io::Write;
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use proptest::prelude::*;
use serde_json::Value;

use super::callbacks::{Side, pair, started};
use super::programs::Pair;
use super::*;
use crate::coganchor::fake::{Asks, Does};
use crate::harness::process::{Afar, Route};

/// How soon after it was written something is to be here, with what a slow machine needs besides.
const SOON: Duration = Duration::from_secs(10);

/// The home of a CLI there, the copy of what it keeps here, and its session.
struct Far {
    at: tempfile::TempDir,
    side: Arc<Side>,
    pair: Pair,
    /// Whether the machine answers nothing.
    gone: Arc<AtomicBool>,
}

/// Does what is asked of the other machine as it would.
fn runs(asks: &Asks) -> Does {
    let ran = Command::new(&asks.argv[0])
        .args(&asks.argv[1..])
        .current_dir(&asks.cwd)
        .output();
    let ran = ran.unwrap();
    Does::Ends(ran.status.code().unwrap_or(-1), ran.stdout, ran.stderr)
}

impl Far {
    fn new() -> Self {
        let at = tempfile::tempdir().unwrap();
        fs::create_dir_all(at.path().join("home/sessions/a")).unwrap();
        fs::create_dir(at.path().join("kept")).unwrap();
        let side = Arc::new(Side::default());
        let text = |name: &str| at.path().join(name).to_str().unwrap().to_owned();
        *lock(&side.afar) = Some(Afar {
            // A machine each, as its failure is said once.
            target: format!("ssh://{}", uuid::Uuid::new_v4().simple()),
            home: text("home"),
            kept: at.path().join("kept"),
            conversation: Some("c-1".to_owned()),
        });
        let gone = Arc::new(AtomicBool::new(false));
        let is_gone = gone.clone();
        let does = move |asks: &Asks| match asks.method.as_str() {
            "turns.start" => Does::Echoes,
            _ if is_gone.load(Ordering::SeqCst) => Does::Fails(libc::EIO),
            _ => runs(asks),
        };
        let logs = json!({"logs": ["sessions/**/{ident}.jsonl", "{ident}.sqlite"]});
        let pair = pair(logs, &[("one", &side)], does);
        Self {
            at,
            side,
            pair,
            gone,
        }
    }

    fn there(&self, name: &str) -> PathBuf {
        self.at.path().join("home").join(name)
    }

    fn here(&self, name: &str) -> Option<Vec<u8>> {
        fs::read(self.at.path().join("kept").join(name)).ok()
    }

    async fn starts(&self) -> Value {
        started(&self.pair, "one").await.0
    }

    /// Waits until a copy is this.
    async fn has(&self, name: &str, want: &[u8]) {
        let since = Instant::now();
        while self.here(name).as_deref() != Some(want) {
            let has = self
                .here(name)
                .map(|one| String::from_utf8_lossy(&one).into_owned());
            assert!(since.elapsed() < SOON, "{name} is {has:?}");
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }

    /// Ends the CLI, and waits until its driver is told that it has.
    async fn ends(&self, process: &Value) {
        let before = lock(&self.pair.got).exited.len();
        let stops = json!({"process": process});
        self.pair.asks("process.stop", stops).await.unwrap();
        waited("its end", || lock(&self.pair.got).exited.len() > before).await;
    }
}

fn adds(path: &Path, more: &[u8]) {
    let mut file = fs::OpenOptions::new()
        .append(true)
        .create(true)
        .open(path)
        .unwrap();
    file.write_all(more).unwrap();
}

const LOG: &str = "sessions/a/c-1.jsonl";

/// REQ-DAEMON-105, REQ-HRNDRV-064: a log grows here by whole lines as its CLI runs, and is what
/// the other machine has before the driver is told of its end.
#[tokio::test]
async fn req_daemon_105_a_log_grows_by_whole_lines_and_is_whole_at_the_end() {
    let far = Far::new();
    let log = far.there(LOG);
    let process = far.starts().await;
    adds(&log, b"one\ntw");
    far.has(LOG, b"one\n").await;
    adds(&log, b"o\nthree\nfo");
    far.has(LOG, b"one\ntwo\nthree\n").await;
    // Whatever is not of the conversation stays there.
    adds(&far.there("sessions/a/c-2.jsonl"), b"other\n");
    adds(&far.there("auth.json"), b"secret");
    adds(&log, b"ur");
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo\nthree\nfour");
    let kept = far.at.path().join("kept");
    let all: Vec<_> = fs::read_dir(kept)
        .unwrap()
        .map(|one| one.unwrap().file_name())
        .collect();
    assert_eq!(all, ["sessions"]);
    assert_eq!(far.here("sessions/a/c-2.jsonl"), None);
}

/// REQ-DAEMON-105, REQ-HRNDRV-064: a database is not copied while its CLI runs, and is whole here
/// before the driver is told of its end.
#[tokio::test]
async fn req_hrndrv_064_a_database_is_copied_whole_at_the_end_alone() {
    let far = Far::new();
    let process = far.starts().await;
    let first: Vec<u8> = (0..100_000_u32).flat_map(u32::to_le_bytes).collect();
    fs::write(far.there("c-1.sqlite"), &first).unwrap();
    // One copy at least was made since, as this is here.
    adds(&far.there(LOG), b"a\n");
    far.has(LOG, b"a\n").await;
    assert_eq!(far.here("c-1.sqlite"), None);
    let last: Vec<u8> = first.iter().map(|one| !one).chain([7]).collect();
    fs::write(far.there("c-1.sqlite"), &last).unwrap();
    far.ends(&process).await;
    assert!(far.here("c-1.sqlite").unwrap() == last);
}

/// REQ-DAEMON-105: a log that is written anew, by another file or in place, is here as it is there.
#[tokio::test]
async fn req_daemon_105_a_log_that_is_written_anew_is_copied_anew() {
    let far = Far::new();
    let log = far.there(LOG);
    let process = far.starts().await;
    adds(&log, b"one\ntwo\nthree\n");
    far.has(LOG, b"one\ntwo\nthree\n").await;
    // Shorter, in place.
    fs::write(&log, b"1\n").unwrap();
    far.has(LOG, b"1\n").await;
    // Longer, by another file.
    let other = far.there("sessions/a/new");
    fs::write(&other, b"another\nof its\nown\n").unwrap();
    fs::rename(&other, &log).unwrap();
    far.has(LOG, b"another\nof its\nown\n").await;
    // As long, in place, and looked at once more at the end.
    fs::write(&log, b"another\nOF ITS\nown\n").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"another\nOF ITS\nown\n");
}

/// REQ-DAEMON-105: nothing is read through a link, of a log or of a directory on the way to it.
#[tokio::test]
async fn req_daemon_105_nothing_is_read_through_a_link() {
    let far = Far::new();
    let secrets = far.at.path().join("secrets");
    fs::create_dir(&secrets).unwrap();
    fs::write(secrets.join("c-1.jsonl"), b"secret\n").unwrap();
    fs::write(secrets.join("c-1.sqlite"), b"secret").unwrap();
    let link = |to: PathBuf, name: &str| std::os::unix::fs::symlink(to, far.there(name)).unwrap();
    link(secrets.join("c-1.jsonl"), LOG);
    link(secrets.join("c-1.sqlite"), "c-1.sqlite");
    link(secrets.clone(), "sessions/b");
    let process = far.starts().await;
    fs::create_dir(far.there("sessions/c")).unwrap();
    adds(&far.there("sessions/c/c-1.jsonl"), b"own\n");
    far.has("sessions/c/c-1.jsonl", b"own\n").await;
    far.ends(&process).await;
    for name in [LOG, "sessions/b/c-1.jsonl", "c-1.sqlite"] {
        assert_eq!(far.here(name), None, "{name}");
    }
}

/// A copy is written neither through a link nor to a file that has another name, whoever put it
/// there: an agent of this machine may write where the copies are.
#[tokio::test]
async fn nothing_is_written_through_a_link() {
    let far = Far::new();
    let mine = far.at.path().join("mine");
    fs::create_dir(&mine).unwrap();
    fs::write(mine.join("file"), b"mine").unwrap();
    let kept = far.at.path().join("kept");
    fs::create_dir_all(kept.join("sessions/a")).unwrap();
    std::os::unix::fs::symlink(mine.join("file"), kept.join(LOG)).unwrap();
    std::os::unix::fs::symlink(&mine, kept.join("sessions/b")).unwrap();
    fs::create_dir(kept.join("sessions/c")).unwrap();
    fs::hard_link(mine.join("file"), kept.join("sessions/c/c-1.jsonl")).unwrap();
    for name in ["a", "b", "c", "d"] {
        fs::create_dir_all(far.there("sessions").join(name)).unwrap();
        adds(
            &far.there("sessions").join(name).join("c-1.jsonl"),
            b"log\n",
        );
    }
    let process = far.starts().await;
    far.has("sessions/d/c-1.jsonl", b"log\n").await;
    far.ends(&process).await;
    assert_eq!(fs::read(mine.join("file")).unwrap(), b"mine");
    assert_eq!(fs::read_dir(&mine).unwrap().count(), 1);
}

/// REQ-DAEMON-105: a machine that does not answer fails nothing, and what was missed is copied
/// once it does.
#[tokio::test]
async fn req_daemon_105_a_machine_that_is_gone_fails_no_turn() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.has(LOG, b"one\n").await;
    far.gone.store(true, Ordering::SeqCst);
    adds(&far.there(LOG), b"two\n");
    tokio::time::sleep(Duration::from_secs(2)).await;
    far.gone.store(false, Ordering::SeqCst);
    far.has(LOG, b"one\ntwo\n").await;
    far.gone.store(true, Ordering::SeqCst);
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo\n");
}

/// REQ-HRNDRV-064: a conversation that is named only once its CLI has ended is here before the
/// driver is answered.
#[tokio::test]
async fn req_hrndrv_064_a_conversation_named_late_is_copied_then() {
    let far = Far::new();
    lock(&far.side.afar).as_mut().unwrap().conversation = None;
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG), None);
    let record = json!({"session_id": "one", "conversation": "c-1", "holder": null});
    far.pair.asks("session.record", record).await.unwrap();
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");
}

/// REQ-HRNDRV-064: a database is not copied as another program of the session ends beside its CLI.
#[tokio::test]
async fn req_hrndrv_064_a_database_is_not_copied_beside_its_cli() {
    let far = Far::new();
    let process = far.starts().await;
    let beside = far.starts().await;
    fs::write(far.there("c-1.sqlite"), b"half").unwrap();
    adds(&far.there(LOG), b"one\ntw");
    far.ends(&beside).await;
    assert_eq!(far.here("c-1.sqlite"), None);
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");
}

/// REQ-DAEMON-105: what a CLI kept is copied though its driver is gone, or its session was closed
/// or moved before the first copy was made.
#[tokio::test]
async fn req_daemon_105_all_is_copied_however_its_cli_ends() {
    let far = Far::new();
    far.starts().await;
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.pair.goes().await;
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");

    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.pair.owning.routes.drops("one");
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\n");

    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    let elsewhere = far.at.path().join("elsewhere").display().to_string();
    lock(&far.side.afar).as_mut().unwrap().home = elsewhere;
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
}

/// REQ-HRNDRV-064: a last copy that fails for a moment is made again before the end is told.
#[tokio::test]
async fn req_hrndrv_064_a_last_copy_that_fails_is_tried_again() {
    let far = Far::new();
    let process = far.starts().await;
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.gone.store(true, Ordering::SeqCst);
    let gone = far.gone.clone();
    let back = async {
        tokio::time::sleep(Duration::from_secs(1)).await;
        gone.store(false, Ordering::SeqCst);
    };
    tokio::join!(far.ends(&process), back);
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");
}

/// A session of this machine has nothing to copy, and one that is closed has what it had copied.
#[tokio::test]
async fn the_last_of_a_closed_session_is_copied() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.has(LOG, b"one\n").await;
    adds(&far.there(LOG), b"two\n");
    far.pair.owning.routes.drops("one");
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo\n");

    let far = Far::new();
    *lock(&far.side.afar) = None;
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.ends(&process).await;
    assert_eq!(far.pair.far.called("exec.start"), 0);
    let _: &dyn Route = &*far.side;
}

/// What a CLI does to its log between two copies.
#[derive(Debug, Clone)]
enum Step {
    Adds(Vec<u8>),
    Rewrites(Vec<u8>),
    Replaces(Vec<u8>),
}

fn steps() -> impl Strategy<Value = Vec<Step>> {
    let some =
        || proptest::collection::vec(prop_oneof![3 => 97_u8..100, 1 => Just(b'\n')], 0..3000);
    let step = prop_oneof![
        4 => some().prop_map(Step::Adds),
        1 => some().prop_map(Step::Rewrites),
        1 => some().prop_map(Step::Replaces),
    ];
    proptest::collection::vec(step, 1..6)
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(24))]

    /// REQ-HRNDRV-064: whatever a CLI does to its log, the copy is that as the driver is told of
    /// the end, and one program of the session goes on from another.
    #[test]
    fn req_hrndrv_064_the_copy_is_what_the_log_is_at_each_end(steps in steps()) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
        runtime.unwrap().block_on(async move {
            let far = Far::new();
            let log = far.there(LOG);
            for step in steps {
                let process = far.starts().await;
                match step {
                    Step::Adds(more) => adds(&log, &more),
                    Step::Rewrites(all) => fs::write(&log, all).unwrap(),
                    Step::Replaces(all) => {
                        let other = far.there("other");
                        fs::write(&other, all).unwrap();
                        fs::rename(&other, &log).unwrap();
                    }
                }
                far.ends(&process).await;
                let want = fs::read(&log).unwrap();
                prop_assert!(far.here(LOG).unwrap_or_default() == want);
            }
            Ok(())
        })?;
    }
}
