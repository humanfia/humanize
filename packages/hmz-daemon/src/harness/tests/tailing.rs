//! What a CLI keeps on another machine, copied here. The other machine is the double's, whose
//! commands are run by the shell of this one in a directory of the test's own.

use std::fs;
use std::io::Write;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use proptest::prelude::*;
use serde_json::Value;
use tokio_util::sync::CancellationToken;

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
    /// Another session of the driver's on that machine, whose CLI has a home of its own there.
    _other: Arc<Side>,
    pair: Pair,
    /// Whether the machine answers nothing.
    gone: Arc<AtomicBool>,
    /// Whether only what is asked of the first home fails.
    broken: Arc<AtomicBool>,
    fated: Arc<Mutex<Option<Fated>>>,
    /// What is answered for which logs there are, instead of those there are.
    lists: Arc<Mutex<Option<String>>>,
}

/// What becomes of reading a file, by its name and from where to where: nothing else than it would
/// where this says nothing.
type Fated = Box<dyn FnMut(&str, u64, u64) -> Option<Fate> + Send>;

enum Fate {
    /// It is not answered before this is cancelled.
    Late(CancellationToken),
    /// It fails after so long.
    Fails(Duration),
}

fn after(some: Duration) -> CancellationToken {
    let until = CancellationToken::new();
    let cancels = until.clone();
    tokio::spawn(async move {
        tokio::time::sleep(some).await;
        cancels.cancel();
    });
    until
}

/// The file a command reads first, and from where to where, where it reads any.
fn reading(asks: &Asks) -> Option<(&str, u64, u64)> {
    let [_, _, script, _, _, _, _, path, _, from, to, ..] = &*asks.argv else {
        return None;
    };
    let reads = script.contains("tail -c");
    let path = path.strip_prefix("./").unwrap_or(path);
    reads.then(|| (path, from.parse().unwrap(), to.parse().unwrap()))
}

/// Does what is asked of the other machine as it would, with its own programs before all others.
pub(super) fn runs(asks: &Asks, own: &Path) -> Does {
    let mut path = std::ffi::OsString::from(own);
    path.push(":");
    path.push(std::env::var_os("PATH").unwrap());
    let ran = Command::new(&asks.argv[0])
        .args(&asks.argv[1..])
        .env("PATH", path)
        .current_dir(&asks.cwd)
        .output();
    let ran = ran.unwrap();
    Does::Ends(ran.status.code().unwrap_or(-1), ran.stdout, ran.stderr)
}

impl Far {
    fn new() -> Self {
        let at = tempfile::tempdir().unwrap();
        fs::create_dir_all(at.path().join("home/sessions/a")).unwrap();
        for name in ["kept", "bin", "other"] {
            fs::create_dir(at.path().join(name)).unwrap();
        }
        let (side, other) = (Arc::new(Side::in_turn()), Arc::new(Side::in_turn()));
        let text = |name: &str| at.path().join(name).to_str().unwrap().to_owned();
        for (side, home, conversation) in [(&side, "home", "c-1"), (&other, "other", "c-2")] {
            *lock(&side.afar) = Some(Afar {
                target: "ssh://box".to_owned(),
                home: text(home),
                kept: at.path().join("kept"),
                conversation: Some(conversation.to_owned()),
            });
        }
        let (gone, broken) = (Arc::<AtomicBool>::default(), Arc::<AtomicBool>::default());
        let (is_gone, is_broken) = (gone.clone(), broken.clone());
        let (own, home) = (at.path().join("bin"), text("home"));
        let fated = Arc::<Mutex<Option<Fated>>>::default();
        let fates = fated.clone();
        let lists = Arc::<Mutex<Option<String>>>::default();
        let listed = lists.clone();
        let does = move |asks: &Asks| match asks.method.as_str() {
            "turns.start" => Does::Echoes,
            _ if is_gone.load(Ordering::SeqCst) => Does::Fails(libc::EIO),
            _ if is_broken.load(Ordering::SeqCst) && asks.argv.contains(&home) => {
                Does::Ends(1, Vec::new(), b"broken".to_vec())
            }
            _ if asks.argv.iter().any(|one| one.contains("find \"$@\""))
                && lock(&listed).is_some() =>
            {
                Does::ends(0, lock(&listed).as_deref().unwrap_or_default())
            }
            _ => {
                let said = reading(asks);
                let fate = said.and_then(|(path, from, to)| {
                    lock(&fates).as_mut().and_then(|one| one(path, from, to))
                });
                match (fate, runs(asks, &own)) {
                    (Some(Fate::Late(until)), Does::Ends(code, out, _)) => {
                        Does::Late(until, code, out)
                    }
                    (Some(Fate::Fails(some)), _) => Does::Late(after(some), 1, Vec::new()),
                    (_, does) => does,
                }
            }
        };
        let logs = [
            "sessions/**/{ident}.jsonl",
            "{ident}.sqlite",
            "{ident}.sqlite-wal",
        ];
        let pair = pair(
            json!({"logs": logs}),
            &[("one", &side), ("two", &other)],
            does,
        );
        Self {
            at,
            side,
            _other: other,
            pair,
            gone,
            broken,
            fated,
            lists,
        }
    }

    fn fates(&self, fated: impl FnMut(&str, u64, u64) -> Option<Fate> + Send + 'static) {
        *lock(&self.fated) = Some(Box::new(fated));
    }

    /// Has so much be free where the copies are, on a file system of their own.
    fn has_free(&self, free: u64) {
        let on = uuid::Uuid::new_v4().as_u64_pair().0;
        lock(&crate::harness::programs::FREE).insert(self.kept(), (on, free));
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

    fn kept(&self) -> PathBuf {
        self.at.path().join("kept")
    }

    /// How often it was said that something could not be copied to there.
    fn said(&self, kept: &Path) -> usize {
        let said = crate::harness::programs::SAYS.lock().unwrap();
        said.iter().filter(|one| one.0 == kept).count()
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

/// A log grows here by whole lines as its CLI runs, and is what
/// the other machine has before the driver is told of its end.
#[tokio::test]
async fn a_log_grows_by_whole_lines_and_is_whole_at_the_end() {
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

/// A database is not copied while its CLI runs, and is whole here
/// before the driver is told of its end.
#[tokio::test]
async fn a_database_is_copied_whole_at_the_end_alone() {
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

/// A log that is written anew, by another file or in place, is here as it is there.
#[tokio::test]
async fn a_log_that_is_written_anew_is_copied_anew() {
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

/// Nothing is read through a link, of a log or of a directory on the way to it.
#[tokio::test]
async fn nothing_is_read_through_a_link() {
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

/// Nor through one that the CLI puts there once its log was listed.
#[tokio::test]
async fn a_log_swapped_for_a_link_once_listed_is_not_read() {
    let far = Far::new();
    let secrets = far.at.path().join("secrets");
    fs::create_dir(&secrets).unwrap();
    fs::write(secrets.join("c-1.jsonl"), b"secret\n").unwrap();
    fs::create_dir(far.there("sessions/b")).unwrap();
    for log in [LOG, "sessions/b/c-1.jsonl"] {
        adds(&far.there(log), b"own\n");
    }
    // A log is now a link to another file, and the directory of another one to that one's.
    let (log, beside) = (far.there(LOG), far.there("sessions/b"));
    let (secret, at, was) = (
        secrets.join("c-1.jsonl"),
        secrets.display(),
        far.there("was"),
    );
    let swaps = format!(
        "#!/bin/sh\nlisted=$(PATH=${{PATH#*:}} && find \"$@\")\n\
         ln -sfn '{}' '{}'\n\
         [ -h '{beside}' ] || {{ mv '{beside}' '{}' && ln -s '{at}' '{beside}'; }}\n\
         printf '%s\\n' \"$listed\"\n",
        secret.display(),
        log.display(),
        was.display(),
        beside = beside.display(),
    );
    let find = far.at.path().join("bin/find");
    fs::write(&find, swaps).unwrap();
    fs::set_permissions(&find, fs::Permissions::from_mode(0o755)).unwrap();
    let process = far.starts().await;
    far.ends(&process).await;
    assert!(log.is_symlink() && beside.is_symlink());
    for name in [LOG, "sessions/b/c-1.jsonl"] {
        assert_ne!(far.here(name).as_deref(), Some(&b"secret\n"[..]), "{name}");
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

/// A copy is its user's alone to read, whatever else makes files here; and one whose user has let
/// others read it goes on as they left it.
#[tokio::test]
async fn a_copy_is_its_users_alone() {
    let far = Far::new();
    let theirs = "sessions/b/c-1.jsonl";
    fs::create_dir_all(far.kept().join("sessions/b")).unwrap();
    fs::write(far.kept().join(theirs), b"one\n").unwrap();
    let mode = fs::Permissions::from_mode(0o640);
    fs::set_permissions(far.kept().join(theirs), mode).unwrap();
    fs::create_dir(far.there("sessions/b")).unwrap();
    let process = far.starts().await;
    for log in [LOG, theirs] {
        adds(&far.there(log), b"one\ntwo\n");
    }
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.ends(&process).await;
    for (name, want, mode) in [
        (LOG, &b"one\ntwo\n"[..], 0o600),
        ("c-1.sqlite", b"whole", 0o600),
        (theirs, b"one\ntwo\n", 0o640),
    ] {
        assert_eq!(far.here(name).as_deref(), Some(want), "{name}");
        let found = fs::metadata(far.kept().join(name)).unwrap();
        assert_eq!(found.permissions().mode() & 0o777, mode, "{name}");
    }
}

/// A machine may say that it has more than it was asked for: what is not of the conversation, or
/// is not in the home, is neither asked for nor written anywhere.
#[tokio::test]
async fn what_a_machine_says_besides_is_not_copied() {
    let far = Far::new();
    let process = far.starts().await;
    let all = [
        LOG,
        "sessions/../../escaped/c-1.jsonl",
        "sessions/../c-1.jsonl",
        "../c-1.jsonl",
        "/sessions/c-1.jsonl",
        ".credentials.json",
        "sessions/a/c-2.jsonl",
    ];
    for name in [".credentials.json", "sessions/a/c-2.jsonl", "c-1.jsonl"] {
        fs::write(far.there(name), b"secret\n").unwrap();
    }
    fs::write(far.at.path().join("c-1.jsonl"), b"secret\n").unwrap();
    fs::create_dir(far.at.path().join("escaped")).unwrap();
    fs::write(far.at.path().join("escaped/c-1.jsonl"), b"secret\n").unwrap();
    fs::write(far.there(LOG), b"own\n").unwrap();
    let asked = Arc::<Mutex<Vec<String>>>::default();
    let asks = asked.clone();
    far.fates(move |path, _, _| {
        lock(&asks).push(path.to_owned());
        None
    });
    let said = all.map(|name| {
        // One whose name leads to no file is said to be another's.
        let found = fs::metadata(far.at.path().join("home").join(name));
        let (size, dev, ino) = found.map_or((7, 1, 1), |one| (one.len(), one.dev(), one.ino()));
        format!("{size} {dev}:{ino} {name}\n")
    });
    *lock(&far.lists) = Some(said.concat());
    far.ends(&process).await;
    assert_eq!(far.here(LOG).as_deref(), Some(&b"own\n"[..]));
    let mut asked = lock(&asked).clone();
    asked.dedup();
    assert_eq!(asked, [LOG]);
    // Of what is here, nothing but that.
    let mut left = vec![far.kept()];
    let mut files = Vec::new();
    while let Some(at) = left.pop() {
        for one in fs::read_dir(at).unwrap() {
            let one = one.unwrap().path();
            if one.is_dir() { &mut left } else { &mut files }.push(one);
        }
    }
    assert_eq!(files, [far.kept().join(LOG)]);
}

/// A machine that does not answer fails nothing, and what was missed is copied
/// once it does.
#[tokio::test]
async fn a_machine_that_is_gone_fails_no_turn() {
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
    assert_eq!(far.said(&far.kept()), 1);
}

/// A conversation that is named only once its CLI has ended is here before the
/// driver is answered.
#[tokio::test]
async fn a_conversation_named_late_is_copied_then() {
    let far = Far::new();
    lock(&far.side.afar).as_mut().unwrap().conversation = None;
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG), None);
    let record = json!({"session_id": "one", "conversation": "c-1"});
    far.pair.asks("session.record", record).await.unwrap();
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");
}

/// A database is not copied as another program of the session ends beside its CLI.
#[tokio::test]
async fn a_database_is_not_copied_beside_its_cli() {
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

/// What a CLI kept is copied though its driver is gone, or its session was closed
/// or moved before the first copy was made.
#[tokio::test]
async fn all_is_copied_however_its_cli_ends() {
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

/// What a database had beside it goes with the one that had it: an
/// older log of writes would have the newer database read as the older.
#[tokio::test]
async fn a_database_has_nothing_beside_it_of_an_older_one() {
    let far = Far::new();
    let (db, wal) = (far.there("c-1.sqlite"), far.there("c-1.sqlite-wal"));
    let process = far.starts().await;
    fs::write(&db, b"first").unwrap();
    fs::write(&wal, b"beside").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"first");
    assert_eq!(far.here("c-1.sqlite-wal").unwrap(), b"beside");

    let process = far.starts().await;
    fs::write(&db, b"second").unwrap();
    fs::remove_file(&wal).unwrap();
    far.ends(&process).await;
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"second");
    assert_eq!(far.here("c-1.sqlite-wal"), None);

    // Whatever is there in its place is not followed as it goes.
    let mine = far.at.path().join("mine");
    fs::write(&mine, b"mine").unwrap();
    let beside = far.kept().join("c-1.sqlite-wal");
    std::os::unix::fs::symlink(&mine, &beside).unwrap();
    let process = far.starts().await;
    far.ends(&process).await;
    assert!(beside.symlink_metadata().is_err());
    assert_eq!(fs::read(&mine).unwrap(), b"mine");

    // Nothing over there says nothing of what is here.
    fs::write(&beside, b"beside").unwrap();
    let process = far.starts().await;
    fs::remove_file(&db).unwrap();
    far.ends(&process).await;
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"second");
    assert_eq!(far.here("c-1.sqlite-wal").unwrap(), b"beside");
}

/// A file there is no room for here fails as one that cannot be read does: that is
/// said once, nothing of it is here, and all else is.
#[tokio::test]
async fn what_there_is_no_room_for_is_left_alone() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\ntwo");
    let long = fs::File::create(far.there("c-1.sqlite")).unwrap();
    long.set_len(8 << 40).unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo");
    let all: Vec<_> = fs::read_dir(far.kept()).unwrap().collect();
    assert_eq!(all.len(), 1, "{all:?}");
    assert_eq!(far.said(&far.kept()), 1);
}

/// One copy leaves as much room here as it takes, for all others to go on.
#[tokio::test]
async fn a_copy_takes_no_more_than_half_of_the_room() {
    let far = Far::new();
    far.has_free(3 << 20);
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\ntwo");
    fs::write(far.there("c-1.sqlite"), vec![1; 2 << 20]).unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo");
    assert_eq!(far.here("c-1.sqlite"), None);
    assert_eq!(far.said(&far.kept()), 1);
}

/// What one copy is yet to write is no room for another, until it is here.
#[tokio::test]
async fn copies_that_go_on_together_share_the_room() {
    let far = Far::new();
    far.has_free(3 << 20);
    let (first, second) = (vec![1; 5 << 18], vec![2; 1 << 20]);
    let there = far.at.path().join("other/c-2.sqlite");
    let one = far.starts().await;
    let (two, _) = started(&far.pair, "two").await;
    fs::write(far.there("c-1.sqlite"), &first).unwrap();
    fs::write(&there, &second).unwrap();
    let until = CancellationToken::new();
    let (waits, begun) = (until.clone(), Arc::<AtomicBool>::default());
    let begins = begun.clone();
    far.fates(move |path, _, _| {
        (path == "c-1.sqlite").then(|| {
            begins.store(true, Ordering::SeqCst);
            Fate::Late(waits.clone())
        })
    });
    let beside = async {
        waited("the copy of the first", || begun.load(Ordering::SeqCst)).await;
        let stops = json!({"process": two});
        far.pair.asks("process.stop", stops).await.unwrap();
        waited("the end of the second", || {
            far.said(&far.kept()) == 1 && !lock(&far.pair.got).exited.is_empty()
        })
        .await;
        assert_eq!(far.here("c-2.sqlite"), None);
        until.cancel();
    };
    let stops = json!({"process": one});
    far.pair.asks("process.stop", stops).await.unwrap();
    beside.await;
    waited("both ends", || lock(&far.pair.got).exited.len() == 2).await;
    assert!(far.here("c-1.sqlite").unwrap() == first);
    let (two, _) = started(&far.pair, "two").await;
    far.ends(&two).await;
    assert!(far.here("c-2.sqlite").unwrap() == second);
}

/// A last copy that nobody waits for any more has an end, though something comes of
/// it all the while, and that it was not done is said.
#[tokio::test]
async fn a_last_copy_nobody_waits_for_has_an_end() {
    for closes in [true, false] {
        let far = Far::new();
        far.has_free(1 << 40);
        let over = far.side.turns("t-1");
        let process = far.starts().await;
        let long = fs::File::create(far.there("c-1.sqlite")).unwrap();
        long.set_len(1 << 30).unwrap();
        far.fates(|_, _, _| Some(Fate::Late(after(Duration::from_secs(1)))));
        if closes {
            far.pair.owning.routes.drops("one");
        } else {
            over.cancel();
        }
        far.ends(&process).await;
        let is_said = || {
            let said = crate::harness::programs::SAYS.lock().unwrap();
            let mut said = said.iter().filter(|one| one.0 == far.kept());
            said.any(|one| one.1.contains("nobody waited"))
        };
        waited("its being said", is_said).await;
        let left = || fs::read_dir(far.kept()).unwrap().count() == 0;
        waited("nothing of it being left", left).await;
    }
}

/// A last copy that was stopped for the next CLI is made again where that is not
/// started.
#[tokio::test]
async fn a_copy_is_not_lost_to_a_cli_that_does_not_start() {
    let far = Far::new();
    let process = far.starts().await;
    let whole = vec![b'a'; 4 << 20];
    fs::write(far.there("c-1.sqlite"), &whole).unwrap();
    let until = CancellationToken::new();
    let waits = until.clone();
    far.fates(move |path, _, _| (path == "c-1.sqlite").then(|| Fate::Late(waits.clone())));
    let stops = json!({"process": process});
    far.pair.asks("process.stop", stops).await.unwrap();
    let why = Failure::new("EnvError", "it broke");
    far.pair.far.fails("turns.start", why);
    let asked = json!({"session_id": "one", "argv": ["sh"]});
    far.pair.asks("process.start", asked).await.unwrap_err();
    waited("the end of the first", || {
        !lock(&far.pair.got).exited.is_empty()
    })
    .await;
    assert_eq!(far.here("c-1.sqlite"), None);
    until.cancel();
    far.has("c-1.sqlite", &whole).await;
}

/// All is copied over a connection that is too slow for as much at once as others
/// carry, a log as it grows as well.
#[tokio::test]
async fn all_is_copied_over_a_slow_connection() {
    let far = Far::new();
    far.fates(|_, from, to| (to - from > 600 << 10).then(|| Fate::Late(CancellationToken::new())));
    let process = far.starts().await;
    let lines = b"0123456789abcde\n".repeat(1 << 16);
    fs::write(far.there(LOG), &lines).unwrap();
    waited("the log", || far.here(LOG).is_some_and(|one| one == lines)).await;
    far.ends(&process).await;

    let far = Far::new();
    far.fates(|_, from, to| (to - from > 600 << 10).then(|| Fate::Late(CancellationToken::new())));
    let process = far.starts().await;
    fs::write(far.there("c-1.sqlite"), &lines).unwrap();
    far.ends(&process).await;
    assert!(far.here("c-1.sqlite").unwrap() == lines);
}

/// A part of a database that fails is read again, however long it took to, and what
/// came before it is not.
#[tokio::test]
async fn a_database_goes_on_from_where_it_failed() {
    let far = Far::new();
    let process = far.starts().await;
    let whole = vec![b'a'; 20 << 20];
    fs::write(far.there("c-1.sqlite"), &whole).unwrap();
    // Where it failed, and where the reading went on that did after it.
    let from = Arc::<Mutex<Vec<u64>>>::default();
    let reads = from.clone();
    far.fates(move |_, from, _| {
        let mut reads = lock(&reads);
        let fails = reads.is_empty() && from > 0;
        if from > 0 || !reads.is_empty() {
            reads.push(from);
        }
        fails.then(|| Fate::Fails(Duration::from_secs(4)))
    });
    far.ends(&process).await;
    assert!(far.here("c-1.sqlite").unwrap() == whole);
    let from = lock(&from).clone();
    assert!(from.len() > 1 && from.iter().all(|one| *one >= from[0]));
}

/// Lengths no file has, as a machine may say them, are no less than they are.
#[tokio::test]
async fn what_is_said_to_be_longer_than_all_is_passed_over() {
    let far = Far::new();
    let process = far.starts().await;
    let most = u64::MAX;
    *lock(&far.lists) = Some(format!("{most} 1:1 ./c-1.sqlite\n2 1:2 ./c-1.sqlite-wal\n"));
    far.ends(&process).await;
    let said = crate::harness::programs::SAYS.lock().unwrap();
    let mut said = said.iter().filter(|one| one.0 == far.kept());
    assert!(said.any(|one| one.1.contains("no room")));
}

/// What is zeros alone over there takes no room here, and is read as the same.
#[tokio::test]
async fn what_was_never_written_takes_no_room() {
    let far = Far::new();
    let process = far.starts().await;
    let mut want = vec![0; 12 << 20];
    want[5 << 20] = 1;
    fs::write(far.there("c-1.sqlite"), &want).unwrap();
    fs::write(far.there(LOG), &want).unwrap();
    far.ends(&process).await;
    for name in ["c-1.sqlite", LOG] {
        assert!(far.here(name).unwrap() == want, "{name}");
        let found = fs::metadata(far.kept().join(name)).unwrap();
        assert!(found.blocks() * 512 < 4 << 20, "{name}: {}", found.blocks());
    }
}

/// All is here as the CLI has ended, though another program of its session that is
/// none still runs.
#[tokio::test]
async fn all_is_copied_beside_a_program_that_is_no_cli() {
    let far = Far::new();
    let process = far.starts().await;
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    adds(&far.there(LOG), b"one\ntw");
    let started = far.pair.far.called("turns.start");
    let starts = far.pair.far.keeps("turns.start");
    let beside = far
        .pair
        .asks("process.run", json!({"session_id": "one", "argv": ["sh"]}));
    let ends = async {
        waited("another", || far.pair.far.called("turns.start") > started).await;
        far.ends(&process).await;
        assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");
        assert_eq!(far.here(LOG).unwrap(), b"one\ntw");
        starts.add_permits(1);
    };
    let _ = tokio::join!(beside, ends);
}

/// A log that is emptied is empty here, and in the way of no other: some a `head`
/// refuses to read nothing.
#[tokio::test]
async fn a_log_that_is_emptied_is_in_nobodys_way() {
    let far = Far::new();
    let head = far.at.path().join("bin/head");
    let refuses = "#!/bin/sh\n[ \"$2\" -gt 0 ] || exit 1\nPATH=${PATH#*:} exec head \"$@\"\n";
    fs::write(&head, refuses).unwrap();
    fs::set_permissions(&head, fs::Permissions::from_mode(0o755)).unwrap();
    let process = far.starts().await;
    fs::create_dir(far.there("sessions/b")).unwrap();
    let (one, two) = (far.there(LOG), far.there("sessions/b/c-1.jsonl"));
    adds(&one, b"one\n");
    adds(&two, b"two\n");
    far.has(LOG, b"one\n").await;
    far.has("sessions/b/c-1.jsonl", b"two\n").await;
    fs::write(&one, b"").unwrap();
    adds(&two, b"more\n");
    far.has(LOG, b"").await;
    far.has("sessions/b/c-1.jsonl", b"two\nmore\n").await;
    adds(&one, b"again\n");
    far.has(LOG, b"again\n").await;
    fs::write(&one, b"").unwrap();
    far.ends(&process).await;
    assert_eq!(far.here(LOG).unwrap(), b"");
}

/// The log of a run says once that a machine's cannot be copied, whatever else
/// goes well there, and that of another run says it for itself.
#[tokio::test]
async fn a_machine_that_is_gone_is_said_once_for_each_run() {
    let far = Far::new();
    far.broken.store(true, Ordering::SeqCst);
    far.starts().await;
    let (well, _) = started(&far.pair, "two").await;
    fs::create_dir_all(far.at.path().join("other/sessions")).unwrap();
    let mut said = Vec::new();
    for at in 0..3 {
        // One copy of the other session after another, and one of this between them.
        let line = format!("{at}\n").into_bytes();
        adds(&far.at.path().join("other/sessions/c-2.jsonl"), &line);
        said.extend(line);
        far.has("sessions/c-2.jsonl", &said).await;
        tokio::time::sleep(Duration::from_millis(1600)).await;
    }
    assert_eq!(far.said(&far.kept()), 1);
    far.ends(&well).await;
    let next = far.at.path().join("next");
    lock(&far.side.afar).as_mut().unwrap().kept = next.clone();
    far.starts().await;
    waited("another run's", || far.said(&next) > 0).await;
    tokio::time::sleep(Duration::from_secs(2)).await;
    assert_eq!((far.said(&next), far.said(&far.kept())), (1, 1));
}

/// The last copy waits for none that is under way as the CLI ends, which may be of
/// a machine that does not answer.
#[tokio::test]
async fn a_copy_that_hangs_does_not_hold_the_last() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    let before = far.pair.far.called("exec.start");
    let hangs = far.pair.far.keeps("exec.start");
    waited("a copy", || far.pair.far.called("exec.start") > before).await;
    let opened = far.pair.far.called("exec.start");
    let answers = async {
        waited("another copy", || {
            far.pair.far.called("exec.start") > opened
        })
        .await;
        hangs.add_permits(1000);
    };
    tokio::join!(far.ends(&process), answers);
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
}

/// The end of a turn that is given up is told though the machine
/// does not answer, and what comes of it later is here all the same.
#[tokio::test]
async fn a_turn_given_up_does_not_wait_for_a_machine() {
    let far = Far::new();
    let over = far.side.turns("t-1");
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    let hangs = far.pair.far.keeps("exec.start");
    over.cancel();
    let since = Instant::now();
    far.ends(&process).await;
    assert!(since.elapsed() < SOON, "{:?}", since.elapsed());
    assert_eq!(far.here(LOG), None);
    hangs.add_permits(1000);
    far.has(LOG, b"one\n").await;
}

/// A database is not copied as a CLI runs, nor is the next one started before that
/// of the last is here.
#[tokio::test]
async fn the_next_cli_waits_for_the_copy_of_the_last() {
    let far = Far::new();
    let process = far.starts().await;
    let whole = vec![b'a'; 20 << 20];
    fs::write(far.there("c-1.sqlite"), &whole).unwrap();
    let stops = json!({"process": process});
    far.pair.asks("process.stop", stops).await.unwrap();
    far.starts().await;
    assert!(far.here("c-1.sqlite").is_some_and(|one| one == whole));
}

/// Nothing is held for a program that has ended: neither what it
/// calls back by, nor the machine its conversation was on.
#[tokio::test]
async fn a_program_that_has_ended_holds_nothing() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.has(LOG, b"one\n").await;
    far.ends(&process).await;
    let closed = || {
        let called = |method| far.pair.far.called(method);
        called("callbacks.close") == 1 && called("anchors.close") == called("anchors.open")
    };
    waited("what it had being let go of", closed).await;
    let looked = far.pair.asks("process.look", json!({"process": process}));
    assert_eq!(looked.await.unwrap()["waiting"], 0);
}

/// A program run to its end is answered for once what its CLI kept is here, and no
/// later than its time is over, whatever its machine does.
#[tokio::test]
async fn a_program_that_was_run_is_waited_for_no_longer_than_its_time() {
    let far = Far::new();
    let run = |within: u64| {
        let asked = json!({"session_id": "one", "argv": ["sh"], "timeout_ms": within});
        far.pair.asks("process.run", asked)
    };
    adds(&far.there(LOG), b"one\n");
    fs::write(far.there("c-1.sqlite"), b"whole").unwrap();
    let ran = run(60_000).await.unwrap();
    assert_eq!(
        (&ran["code"], &ran["timed_out"]),
        (&json!(0), &json!(false))
    );
    assert_eq!(far.here(LOG).unwrap(), b"one\n");
    assert_eq!(far.here("c-1.sqlite").unwrap(), b"whole");

    let _hangs = far.pair.far.keeps("exec.start");
    let since = Instant::now();
    let ran = run(1000).await.unwrap();
    assert_eq!(
        (&ran["code"], &ran["timed_out"]),
        (&json!(0), &json!(false))
    );
    assert!(since.elapsed() < SOON, "{:?}", since.elapsed());
}

/// A last copy that fails for a moment is made again before the end is told.
#[tokio::test]
async fn a_last_copy_that_fails_is_tried_again() {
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
    assert_eq!(far.said(&far.kept()), 0);
}

/// The end is told though the machine is out of reach, once that has lasted, and that the
/// conversation is not here is said, but where it was said since it last was copied.
#[tokio::test]
async fn a_last_copy_of_a_machine_out_of_reach_is_given_up() {
    let far = Far::new();
    let process = far.starts().await;
    adds(&far.there(LOG), b"one\n");
    far.has(LOG, b"one\n").await;
    far.gone.store(true, Ordering::SeqCst);
    waited("its being said", || far.said(&far.kept()) == 1).await;
    // It is back, and goes again as the CLI ends.
    far.gone.store(false, Ordering::SeqCst);
    adds(&far.there(LOG), b"two\n");
    far.has(LOG, b"one\ntwo\n").await;
    adds(&far.there(LOG), b"three\n");
    far.gone.store(true, Ordering::SeqCst);
    let since = Instant::now();
    far.ends(&process).await;
    let took = since.elapsed();
    assert!(took >= Duration::from_secs(3) && took < SOON, "{took:?}");
    assert_eq!(far.here(LOG).unwrap(), b"one\ntwo\n");
    assert_eq!(far.said(&far.kept()), 2);

    let process = far.starts().await;
    far.ends(&process).await;
    assert_eq!(far.said(&far.kept()), 2);
}

/// What is read and cannot be written here is not copied: that is tried again, and
/// given up where it goes on, however often it is read.
#[tokio::test]
async fn what_cannot_be_written_is_not_taken_for_copied() {
    for lasts in [false, true] {
        for (name, size) in [(LOG, 4), (LOG, 9 << 20), ("c-1.sqlite", 4)] {
            let far = Far::new();
            // Nothing can be made there before what this leads to is.
            let (leads, to) = (far.at.path().join("leads"), far.at.path().join("to"));
            std::os::unix::fs::symlink(&to, &leads).unwrap();
            let kept = leads.join("kept");
            lock(&far.side.afar).as_mut().unwrap().kept = kept.clone();
            let process = far.starts().await;
            let whole = vec![b'a'; size];
            fs::write(far.there(name), &whole).unwrap();
            let back = async {
                tokio::time::sleep(Duration::from_secs(1)).await;
                if !lasts {
                    fs::create_dir(&to).unwrap();
                }
            };
            tokio::join!(far.ends(&process), back);
            let here = fs::read(kept.join(name)).ok();
            assert_eq!(
                here.is_some_and(|one| one == whole),
                !lasts,
                "{name} {size}"
            );
            assert_eq!(far.said(&kept), usize::from(lasts), "{name} {size}");
        }
    }
}

/// A database that was read and could not be put in place is not here: it is copied
/// anew, and given up where that goes on, for which another waits in no case.
#[tokio::test]
async fn a_database_that_is_not_put_in_place_is_not_copied() {
    for lasts in [false, true] {
        let far = Far::new();
        // Enough for it once, at a half of this for one copy.
        far.has_free(50 << 20);
        let process = far.starts().await;
        let record = json!({"session_id": "one", "conversation": "c-2"});
        far.pair.asks("session.record", record).await.unwrap();
        let whole = vec![b'a'; 20 << 20];
        fs::write(far.there("c-1.sqlite"), &whole).unwrap();
        fs::write(far.there("c-2.sqlite"), b"other").unwrap();
        let (kept, mut fails) = (far.kept(), true);
        // What it is written as first goes, before the last of it is read.
        far.fates(move |path, _, to| {
            if path == "c-1.sqlite" && to == 20 << 20 && fails {
                fails = lasts;
                for one in fs::read_dir(&kept).unwrap().flatten() {
                    if one.file_name().to_string_lossy().ends_with(".hmz-tmp") {
                        fs::remove_file(one.path()).unwrap();
                    }
                }
            }
            None
        });
        far.ends(&process).await;
        let here = far.here("c-1.sqlite");
        assert_eq!(here.is_some_and(|one| one == whole), !lasts);
        assert_eq!(far.here("c-2.sqlite").unwrap(), b"other");
        assert_eq!(far.said(&far.kept()), usize::from(lasts));
    }
}

/// The next CLI waits for so long and no longer: what the last copy of the one before it was at is
/// let be then, its end is told, and nothing is said of it.
#[tokio::test]
async fn a_last_copy_gives_way_to_the_next_cli() {
    let far = Far::new();
    far.has_free(1 << 40);
    let process = far.starts().await;
    let long = fs::File::create(far.there("c-1.sqlite")).unwrap();
    long.set_len(1 << 30).unwrap();
    far.fates(|_, _, _| Some(Fate::Late(after(Duration::from_secs(1)))));
    let stops = json!({"process": process});
    far.pair.asks("process.stop", stops).await.unwrap();
    let since = Instant::now();
    let is_told = || !lock(&far.pair.got).exited.is_empty();
    let early = async {
        tokio::time::sleep(Duration::from_secs(12)).await;
        assert!(!is_told());
    };
    let (next, ()) = tokio::join!(far.starts(), early);
    let waited_for = since.elapsed().as_secs();
    assert!((15..30).contains(&waited_for), "{waited_for}");
    waited("the end of the first", is_told).await;
    let told = lock(&far.pair.got).exited.clone();
    assert!(told.len() == 1 && told[0]["process"] == process && process != next);
    assert_eq!(far.here("c-1.sqlite"), None);
    assert_eq!(far.said(&far.kept()), 0);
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

    /// Whatever a CLI does to its log, the copy is that as the driver is told of
    /// the end, and one program of the session goes on from another.
    #[test]
    fn the_copy_is_what_the_log_is_at_each_end(steps in steps()) {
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
