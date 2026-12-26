use std::fs;
use std::path::PathBuf;

use flate2::Compression;
use flate2::write::GzEncoder;
use proptest::prelude::*;
use serde_json::{Value, json};
use tar::EntryType;

use super::*;
use crate::epic::{CHATTED, JOURNAL, TAKEN, sessions};
use crate::places::Places;
use crate::store::epics::{Harness, Harnesses, Kind, name_of, under};

struct NoHarness;

impl Harnesses for NoHarness {
    fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
        Ok(None)
    }
}

struct Here {
    root: tempfile::TempDir,
    places: Places,
}

fn here() -> Here {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    Here { root, places }
}

fn lines(said: &[Value]) -> String {
    said.iter().map(|one| format!("{one}\n")).collect()
}

fn began(also: Value) -> Value {
    let mut said = json!({"event": "began", "at": "2026-01-01T00:00:00Z", "kind": "flow",
                          "flow": "ralph", "workspace": "/w"});
    said.as_object_mut()
        .unwrap()
        .extend(also.as_object().unwrap().clone());
    said
}

type One<'a> = (&'a str, EntryType, &'a [u8]);

impl Here {
    fn archive(&self, members: &[One<'_>]) -> PathBuf {
        let at = self.root.path().join("x.hmzepic");
        let gzip = GzEncoder::new(fs::File::create(&at).unwrap(), Compression::fast());
        let mut tar = tar::Builder::new(gzip);
        for (name, kind, said) in members {
            let mut header = tar::Header::new_ustar();
            header.as_ustar_mut().unwrap().name[..name.len()].copy_from_slice(name.as_bytes());
            header.set_entry_type(*kind);
            header.set_mode(0o7777);
            header.set_size(said.len() as u64);
            header.set_cksum();
            tar.append(&header, *said).unwrap();
        }
        tar.into_inner().unwrap().finish().unwrap();
        at
    }

    fn brings(&self, name: &str, record: &str, also: &[One<'_>]) -> Result<PathBuf, Refused> {
        let (own, manifest) = (
            format!("{name}/epic.jsonl"),
            format!("{name}/manifest.json"),
        );
        let mut members: Vec<One<'_>> = vec![
            (&own, EntryType::Regular, record.as_bytes()),
            (
                &manifest,
                EntryType::Regular,
                br#"{"workspace": {"head": "abc"}}"#,
            ),
        ];
        members.extend(also);
        imported(&self.places, &self.archive(&members))
    }

    /// Everything kept of the epics and chats, by its path.
    fn kept(&self) -> Vec<String> {
        let kept = [self.places.epics_dir(), self.places.chats_dir()];
        let all = kept.iter().flat_map(walkdir::WalkDir::new).flatten();
        let all = all.filter(|one| one.file_name() != ".picking");
        let mut all: Vec<String> = all
            .filter(|one| !one.file_type().is_dir() || one.depth() > 0)
            .map(|one| {
                one.path()
                    .strip_prefix(&self.places.data)
                    .unwrap()
                    .display()
                    .to_string()
            })
            .collect();
        all.sort();
        all
    }
}

/// REQ-DAEMON-036: one that goes on from an epic here claims it, and forks the line of one
/// claimed already.
#[test]
fn an_import_claims_what_it_goes_on_from() {
    let here = here();
    let one = here.brings("1", &lines(&[began(json!({}))]), &[]).unwrap();
    let goes_on = lines(&[began(json!({"picked_up": "1"}))]);
    here.brings("2", &goes_on, &[]).unwrap();
    assert_eq!(fs::read_to_string(one.join(TAKEN)).unwrap(), "2\n");
    let forks = here.brings("3", &goes_on, &[]).unwrap();
    assert!(forks.is_dir());
    assert_eq!(fs::read_to_string(one.join(TAKEN)).unwrap(), "2\n");
    let again = here.brings("1", &lines(&[began(json!({}))]), &[]);
    assert_eq!(
        again,
        Err(Refused::Here {
            name: "1".into(),
            at: one
        })
    );
    let record = fs::read_to_string(forks.join(JOURNAL)).unwrap();
    let last: Value = serde_json::from_str(record.lines().last().unwrap()).unwrap();
    assert_eq!(
        (&last["event"], &last["head"]),
        (&json!("imported"), &json!("abc"))
    );
}

/// REQ-DAEMON-036: what a session was logged to is put where the epic says it is kept, and
/// nothing runs that did not.
#[test]
fn what_is_brought_in_is_put_in_the_epic() {
    let here = here();
    let opened = |name: &str, place: &str| {
        json!({"event": "opened", "at": "2026-01-01T00:00:01Z", "agent": "a", "backend": "logger", "name": name,
               "session": name, "where": place})
    };
    let record = lines(&[
        began(json!({})),
        opened("a-1", "/home/me/.logger"),
        opened("a-2", "kept/two"),
    ]) + "{\"event\": \"us";
    let log = |name| (name, EntryType::Regular, &b"{}\n"[..]);
    let also = [
        log("1/sessions/a-1/p/1.jsonl"),
        log("1/sessions/a-2/p/2.jsonl"),
    ];
    let at = here.brings("1", &record, &also).unwrap();
    assert!(at.join("sessions/logger/p/1.jsonl").is_file());
    assert!(at.join("kept/two/p/2.jsonl").is_file());
    let places: Vec<String> = sessions(&at).0.into_iter().map(|one| one.at).collect();
    assert_eq!(places, ["sessions/logger", "kept/two"]);
    let record = fs::read_to_string(at.join(JOURNAL)).unwrap();
    assert!(
        !record.contains("/home/me") && !record.contains("\"us\n"),
        "{record}"
    );
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(at.join("kept/two/p/2.jsonl"))
        .unwrap()
        .permissions();
    assert_eq!(mode.mode() & 0o7777, 0o755);
}

/// REQ-DAEMON-036: a session kept where something else of an epic is refuses the bundle.
#[test]
fn a_session_is_kept_nowhere_an_epic_keeps_anything_else() {
    for place in [
        ".held",
        ".taken/x",
        "artifacts",
        "Artifacts/x",
        "manifest.json",
        "./.x",
        "..",
        "a/../../b",
    ] {
        let here = here();
        let said = json!({"event": "opened", "at": "2026-01-01T00:00:01Z", "agent": "a", "backend": "logger", "name": "a-1",
                          "session": "1", "where": place});
        let went = here.brings("1", &lines(&[began(json!({})), said]), &[]);
        assert!(matches!(went, Err(Refused::Bad(_))), "{place}: {went:?}");
        assert!(here.kept().is_empty(), "{place}: {:?}", here.kept());
    }
}

/// REQ-DAEMON-036: a chat an earlier version kept as an epic is a chat here.
#[test]
fn a_chat_kept_as_an_epic_is_a_chat() {
    let here = here();
    let record = lines(&[began(json!({"kind": null, "flow": "chat"}))]);
    let at = here.brings("1", &record, &[]).unwrap();
    assert_eq!(at, under(&here.places, Kind::Chat, "/w").join("1"));
    assert!(at.join(CHATTED).is_file() && !at.join(JOURNAL).exists());
    let again = here.brings("1", &record, &[]);
    assert!(matches!(again, Err(Refused::Here { .. })), "{again:?}");
}

/// REQ-DAEMON-037: a repository whose epic holds a link, or artifacts, is read no further.
#[test]
fn what_a_repository_holds_is_checked_as_a_bundle_is() {
    let here = here();
    let made = |also: &dyn Fn(&std::path::Path)| {
        let at = tempfile::tempdir().unwrap();
        let epic = at.path().join("1");
        fs::create_dir_all(epic.join("sessions/a")).unwrap();
        fs::write(epic.join(JOURNAL), lines(&[began(json!({}))])).unwrap();
        fs::write(epic.join("manifest.json"), "{}").unwrap();
        also(&epic);
        placed(&here.places, &epic, "it")
    };
    let link =
        made(&|at| std::os::unix::fs::symlink("/etc/passwd", at.join("sessions/a/x")).unwrap());
    let artifacts = made(&|at| fs::create_dir(at.join("Artifacts")).unwrap());
    let bare = made(&|at| fs::remove_file(at.join("manifest.json")).unwrap());
    let linked = made(&|at| {
        fs::remove_file(at.join("manifest.json")).unwrap();
        std::os::unix::fs::symlink("/etc/passwd", at.join("manifest.json")).unwrap();
    });
    for went in [link, artifacts, bare, linked] {
        assert!(matches!(went, Err(Refused::Bad(_))), "{went:?}");
    }
    assert_eq!(here.kept(), Vec::<String>::new());
    let at = made(&|_| ()).unwrap();
    assert_eq!(name_of(&at), "1");
    assert!(at.join(JOURNAL).is_file());
}

/// REQ-DAEMON-036: a log too long to be held in memory is carried whole, and a bundle takes the
/// place of the last only once it is made.
#[test]
fn a_bundle_is_made_whole_or_not_at_all() {
    let here = here();
    let at = under(&here.places, Kind::Epic, "/w").join("1");
    fs::create_dir_all(at.join("sessions/a-1")).unwrap();
    let opened = json!({"event": "opened", "at": "2026-01-01T00:00:01Z", "agent": "a",
                        "backend": "none", "name": "a-1", "session": "1"});
    let record = lines(&[began(json!({})), opened]);
    fs::write(at.join(JOURNAL), &record).unwrap();
    let long = "a line of what was said\n".repeat(100_000);
    fs::write(at.join("sessions/a-1/1.jsonl"), &long).unwrap();
    let with = Laying {
        places: &here.places,
        harnesses: &NoHarness,
    };
    let out = tempfile::tempdir().unwrap();
    let (archive, _) = bundle(&with, &at, out.path(), false).unwrap();
    let carried = |name: &str| {
        let read = flate2::read::GzDecoder::new(fs::File::open(&archive).unwrap());
        let mut held = tar::Archive::new(read);
        let mut found = held.entries().unwrap().map(Result::unwrap);
        let mut one = found.find(|one| one.path().unwrap() == std::path::Path::new(name));
        let mut said = String::new();
        std::io::Read::read_to_string(one.as_mut().unwrap(), &mut said).unwrap();
        said
    };
    assert!(carried("1/sessions/a-1/1.jsonl") == long, "cut short");
    fs::write(at.join(JOURNAL), "no record\n").unwrap();
    assert!(bundle(&with, &at, out.path(), false).is_err());
    assert!(carried("1/epic.jsonl").contains("ralph"));
    let also = lines(&[began(json!({"task": "again"}))]);
    fs::write(at.join(JOURNAL), also).unwrap();
    bundle(&with, &at, out.path(), false).unwrap();
    assert!(carried("1/epic.jsonl").contains("again"));
    assert_eq!(fs::read_dir(out.path()).unwrap().count(), 1);
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// REQ-DAEMON-036: whatever an archive holds, it is one whole epic in its place, or nothing
    /// is; and no file is made anywhere else.
    #[test]
    fn nothing_is_written_out_of_place(
        named in prop::collection::vec(
            (
                prop::sample::select(vec!["1", "2", ".", "..", "", "/", "1/", ".x"]),
                prop::collection::vec(
                    prop::sample::select(vec![
                        "epic.jsonl", "manifest.json", "sessions", "..", ".", "", "artifacts", "a",
                        ".taken", ".held", "epic.x.jsonl",
                    ]),
                    0..4,
                ),
                prop::sample::select(vec![
                    EntryType::Regular, EntryType::Regular, EntryType::Regular,
                    EntryType::Directory, EntryType::Symlink, EntryType::Link, EntryType::Fifo,
                ]),
            ),
            0..5,
        ),
    ) {
        let here = here();
        let named: Vec<(String, EntryType)> = named
            .into_iter()
            .map(|(top, rest, kind)| ([vec![top], rest].concat().join("/"), kind))
            .collect();
        let record = lines(&[began(json!({}))]);
        let also: Vec<One<'_>> = named
            .iter()
            .map(|(name, kind)| {
                let said = if *kind == EntryType::Regular { record.as_bytes() } else { b"" };
                (&**name, *kind, said)
            })
            .collect();
        let went = here.brings("1", &record, &also);
        let kept = here.kept();
        match went {
            Ok(at) => {
                prop_assert_eq!(at, under(&here.places, Kind::Epic, "/w").join("1"));
                prop_assert!(kept[1..].iter().all(|one| one.starts_with("epics/-w")), "{kept:?}");
                let there = |one: &&String| one.split('/').count() == 3;
                prop_assert_eq!(kept.iter().filter(there).count(), 1);
            }
            Err(_) => prop_assert!(kept.len() <= 1, "{kept:?}"),
        }
        let outside = walkdir::WalkDir::new(here.root.path()).max_depth(3);
        for one in outside {
            let one = one.unwrap();
            let name = one.file_name().to_string_lossy().into_owned();
            let own = one.depth() == 0
                || ["x.hmzepic", "data", "hmz", "epics", "chats"].contains(&&*name);
            prop_assert!(own, "{name}");
        }
    }

    /// REQ-DAEMON-036: a bundle brought in where its epic is not is that epic, but for what is
    /// said of where it came from.
    #[test]
    fn a_bundle_brings_the_epic_it_was_made_of(
        tasks in prop::collection::vec("[ -~\u{e9}\u{4e2d}\n]{0,20}", 1..5),
        logs in prop::collection::btree_map("[a-z]{1,8}\\.jsonl", "[a-z ]{0,40}\n", 0..4),
    ) {
        let (from, to) = (here(), here());
        let at = under(&from.places, Kind::Epic, "/w").join("1");
        let place = "sessions/a-1";
        fs::create_dir_all(at.join(place)).unwrap();
        let mut said = vec![began(json!({"task": tasks[0]}))];
        said.push(json!({"event": "opened", "at": "2026-01-01T00:00:01Z", "agent": "a", "backend": "none", "name": "a-1",
                         "session": "1", "where": place}));
        said.extend(tasks[1..].iter().map(|one| json!({"event": "said", "of": one})));
        fs::write(at.join(JOURNAL), lines(&said)).unwrap();
        for (name, log) in &logs {
            fs::write(at.join(place).join(name), log).unwrap();
        }
        let with = Laying { places: &from.places, harnesses: &NoHarness };
        let (archive, _) = bundle(&with, &at, from.root.path(), false).unwrap();
        let there = imported(&to.places, &archive).unwrap();
        let record = fs::read_to_string(there.join(JOURNAL)).unwrap();
        let held: Vec<Value> =
            record.lines().map(|one| serde_json::from_str(one).unwrap()).collect();
        prop_assert_eq!(&held[..said.len()], &said[..]);
        prop_assert_eq!(held.len(), said.len() + 1);
        for (name, log) in &logs {
            let kept = fs::read_to_string(there.join(place).join(name)).unwrap();
            prop_assert_eq!(&kept, log);
        }
    }
}
