use std::fs;
use std::path::{Path, PathBuf};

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

/// A path there is no room to make is named; a file already open, for its next bytes, is not.
#[test]
fn what_there_is_no_room_for_is_named_where_it_is_a_path() {
    let why = std::io::Error::from_raw_os_error(libc::ENOSPC);
    let said = super::staging::unread("x.hmzepic", &why, Path::new("/kept/1"));
    let full = "x.hmzepic could not be imported: [Errno 28] No space left on device";
    assert_eq!(said, format!("{full}: '/kept/1'"));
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

/// An archive of one epic, whose manifest is told, with whatever `also` puts in after it.
fn odd(here: &Here, manifest: &Value, also: impl FnOnce(&mut tar::Builder<Vec<u8>>)) -> PathBuf {
    let mut tar = tar::Builder::new(Vec::new());
    let record = lines(&[began(json!({}))]);
    for (name, said) in [
        ("1/epic.jsonl", record),
        ("1/manifest.json", manifest.to_string()),
    ] {
        let mut header = tar::Header::new_gnu();
        header.set_size(said.len() as u64);
        tar.append_data(&mut header, name, said.as_bytes()).unwrap();
    }
    also(&mut tar);
    let at = here.root.path().join("x.hmzepic");
    let mut gzip = GzEncoder::new(fs::File::create(&at).unwrap(), Compression::fast());
    std::io::Write::write_all(&mut gzip, &tar.into_inner().unwrap()).unwrap();
    gzip.finish().unwrap();
    at
}

/// What is said of a bundle that is refused, and leaves nothing.
fn refused(here: &Here, archive: &std::path::Path) -> String {
    let went = imported(&here.places, archive);
    let Err(Refused::Bad(why)) = went else {
        panic!("{went:?}");
    };
    assert_eq!(here.kept(), Vec::<String>::new());
    why
}

/// REQ-DAEMON-036: a member with holes in it, which may say it is longer than any disk, is not
/// read, wherever it would land.
#[test]
fn a_member_with_holes_refuses_a_bundle() {
    let digest = "a".repeat(64);
    for name in ["1/sessions/a/x".to_owned(), format!("1/artifacts/{digest}")] {
        let here = here();
        // Little enough of nothing for a machine to live through where it is read after all.
        let hole: u64 = 4 << 30;
        let archive = odd(&here, &json!({}), |tar| {
            let mut header = tar::Header::new_gnu();
            header.set_entry_type(EntryType::GNUSparse);
            header.set_path(&name).unwrap();
            header.set_size(512);
            let gnu = header.as_gnu_mut().unwrap();
            let number = |held: &mut [u8; 12], said: u64| {
                held.fill(0);
                held[0] = 0x80;
                held[4..].copy_from_slice(&said.to_be_bytes());
            };
            number(&mut gnu.sparse[0].offset, hole);
            number(&mut gnu.sparse[0].numbytes, 512);
            number(&mut gnu.realsize, hole + 512);
            header.set_cksum();
            tar.append(&header, &[1; 512][..]).unwrap();
        });
        let why = refused(&here, &archive);
        let says = format!("{name} has holes in it");
        assert!(why.ends_with(&says), "{why}");
    }
    // The same as pax says it, which would be put in place as its map and not as itself.
    let here = here();
    let archive = odd(&here, &json!({}), |tar| {
        let said = [("GNU.sparse.major", &b"1"[..]), ("GNU.sparse.minor", b"0")];
        tar.append_pax_extensions(said).unwrap();
        let mut header = tar::Header::new_gnu();
        header.set_size(4);
        tar.append_data(&mut header, "1/sessions/a/x", &b"1\n0\n"[..])
            .unwrap();
    });
    let why = refused(&here, &archive);
    assert!(why.contains("1/sessions/a/x"), "{why}");
}

/// REQ-DAEMON-036: an artifact is of the size the manifest says before a byte of it is read,
/// and of the bytes it says before anything is written.
#[test]
fn an_artifact_is_what_the_manifest_says() {
    use sha2::{Digest, Sha256};

    let digest = hex::encode(Sha256::digest(b"made"));
    let told = |size: usize| {
        let one = json!({"name": "a", "digest": digest, "size": size, "names": ["a"]});
        json!({"artifacts": {"records": [one], "carried": [one]}})
    };
    let brings = |size: usize, bytes: &[u8]| {
        let here = here();
        let archive = odd(&here, &told(size), |tar| {
            let mut header = tar::Header::new_gnu();
            header.set_size(bytes.len() as u64);
            let name = format!("1/artifacts/{digest}");
            tar.append_data(&mut header, name, bytes).unwrap();
        });
        (here, archive)
    };
    let (here, archive) = brings(4, b"made longer");
    assert!(refused(&here, &archive).ends_with("is not the size it recorded"));
    let (here, archive) = brings(4, b"mad!");
    assert!(refused(&here, &archive).ends_with("is not the bytes it recorded"));
    let (here, archive) = brings(4, b"made");
    let at = imported(&here.places, &archive).unwrap();
    assert_eq!(
        fs::read(at.join("artifacts").join(&digest)).unwrap(),
        b"made"
    );
}

/// REQ-DAEMON-036: a refusal of a bundle says what of it is missing, all of it, in one order.
#[test]
fn every_artifact_a_bundle_lacks_is_said() {
    let here = here();
    let mut digests = ["2", "0", "1"].map(|one| one.repeat(64));
    let all = digests
        .each_ref()
        .map(|one| json!({"name": "one", "digest": one, "size": 1}));
    let manifest = json!({"artifacts": {"records": all, "carried": all}});
    let archive = odd(&here, &manifest, |_| {});
    digests.sort();
    let said = format!(
        "1 says it carries artifacts it does not: ['{}']",
        digests.join("', '")
    );
    assert_eq!(refused(&here, &archive), said);
    let manifest = json!({"artifacts": {"records": [1]}});
    let archive = odd(&here, &manifest, |_| {});
    let said = "an artifact record is no record";
    assert_eq!(refused(&here, &archive), said);
}

/// REQ-DAEMON-036: a bundle that cannot be opened is said to be where it was looked for.
#[test]
fn a_bundle_that_is_not_there_is_said_with_its_path() {
    let here = here();
    let at = here.root.path().join("none.hmzepic");
    let said = format!(
        "none.hmzepic could not be imported: [Errno 2] No such file or directory: '{}'",
        at.display()
    );
    assert_eq!(imported(&here.places, &at), Err(Refused::Bad(said)));
}

/// REQ-DAEMON-036: every artifact is of the size the manifest says before the bytes of any are
/// read.
#[test]
fn no_artifact_is_read_of_a_bundle_with_one_of_another_size() {
    let [one, other] = ["a", "b"].map(|one| one.repeat(64));
    let told = |digest: &str| json!({"name": "a", "digest": digest, "size": 4, "names": ["a"]});
    let all = json!([told(&one), told(&other)]);
    let manifest = json!({"artifacts": {"records": all, "carried": all}});
    let here = here();
    let archive = odd(&here, &manifest, |tar| {
        // The first is of other bytes, which is not found out; the second of another size.
        for (digest, bytes) in [(&one, &b"mad!"[..]), (&other, b"longer")] {
            let mut header = tar::Header::new_gnu();
            header.set_size(bytes.len() as u64);
            let name = format!("1/artifacts/{digest}");
            tar.append_data(&mut header, name, bytes).unwrap();
        }
    });
    let why = refused(&here, &archive);
    let says = format!("{other} is not the size it recorded");
    assert!(why.ends_with(&says), "{why}");
}

/// REQ-DAEMON-036: what comes before a member, its name and what is said of it, is held in
/// memory, and so is not as long as whoever sent it likes.
#[test]
fn what_is_said_of_a_member_is_no_longer_than_a_name() {
    const LONG: u64 = 64 << 20;
    let much = "more is said of a member than of any file";
    let others = "x is no member, but says something of others";
    let old = tar::Header::new_old;
    for (kind, mut header, says) in [
        (EntryType::GNULongName, tar::Header::new_gnu(), much),
        (EntryType::GNULongLink, tar::Header::new_gnu(), much),
        (EntryType::XHeader, tar::Header::new_ustar(), much),
        // Those that are handed over as members of their own.
        (EntryType::XGlobalHeader, tar::Header::new_ustar(), others),
        (EntryType::XGlobalHeader, old(), others),
        (EntryType::XHeader, old(), others),
        (EntryType::GNULongName, old(), others),
        (EntryType::GNULongLink, old(), others),
    ] {
        let here = here();
        let archive = odd(&here, &json!({}), |tar| {
            header.set_path("x").unwrap();
            header.set_entry_type(kind);
            header.set_mode(0o644);
            header.set_size(LONG);
            header.set_cksum();
            let long = std::io::Read::take(std::io::repeat(b'a'), LONG);
            tar.append(&header, long).unwrap();
            let mut header = tar::Header::new_gnu();
            header.set_size(0);
            tar.append_data(&mut header, "1/a", &b""[..]).unwrap();
        });
        let why = refused(&here, &archive);
        assert!(why.ends_with(says), "{kind:?}: {why}");
    }
}

/// REQ-DAEMON-036: the names of what a bundle holds are held in memory all at once, and so are
/// none longer than a path, nor more in all than an epic has.
#[test]
fn the_names_in_a_bundle_are_no_more_than_an_epic_has() {
    let brings = |many: usize, long: usize| {
        let here = here();
        let archive = odd(&here, &json!({}), |tar| {
            for at in 0..many {
                let name = format!("1/{at}{}", "/a".repeat(long / 2));
                let mut header = tar::Header::new_gnu();
                header.set_size(0);
                tar.append_data(&mut header, name, &b""[..]).unwrap();
            }
        });
        refused(&here, &archive)
    };
    let why = brings(1, 5000);
    assert!(
        why.ends_with("a name in it is longer than any path"),
        "{why}"
    );
    // As long as a path here may be, or nearly, and more in all than 16 MiB.
    let long = libc::PATH_MAX as usize - 96;
    let why = brings((16 << 20) / long + 1, long);
    assert!(
        why.ends_with("it holds more files than an epic has"),
        "{why}"
    );
}

/// The header of a member that says how long it is, and holds none of it.
fn only_says(tar: &mut tar::Builder<Vec<u8>>, name: &str, size: u64) {
    let mut header = tar::Header::new_gnu();
    header.set_path(name).unwrap();
    header.set_size(size);
    header.set_cksum();
    tar.append(&header, &b""[..]).unwrap();
}

/// REQ-DAEMON-036: a bundle holds no more in all than an epic has, whatever it is of, and one
/// that says it does is refused before any of that is read.
#[test]
fn a_bundle_unpacks_to_no_more_than_an_epic_has() {
    let brings = |sizes: &[u64]| {
        let here = here();
        let archive = odd(&here, &json!({}), |tar| {
            let (last, before) = sizes.split_last().unwrap();
            for (at, size) in before.iter().enumerate() {
                let mut header = tar::Header::new_gnu();
                header.set_size(*size);
                let long = std::io::Read::take(std::io::repeat(b'a'), *size);
                tar.append_data(&mut header, format!("1/sessions/a/{at}"), long)
                    .unwrap();
            }
            only_says(tar, "1/sessions/a/x", *last);
        });
        refused(&here, &archive)
    };
    let much = "it holds more than 16384 MiB unpacked";
    let why = brings(&[17 << 30]);
    assert!(why.ends_with(much), "{why}");
    // Neither alone is too long.
    let why = brings(&[1, 16 << 30]);
    assert!(why.ends_with(much), "{why}");
    // Nor is what they hold, but for what is said of them.
    let why = brings(&[(16 << 30) - 1024]);
    assert!(why.ends_with(much), "{why}");
    // One an epic may have is read, and found to be cut short.
    let why = brings(&[15 << 30]);
    assert!(!why.ends_with(much), "{why}");
}

/// REQ-DAEMON-036: the record of a flow an epic called is held in memory as its own is, and so
/// is no longer.
#[test]
fn no_record_in_a_bundle_is_longer_than_a_run_has() {
    let here = here();
    let archive = odd(&here, &json!({}), |tar| {
        only_says(tar, "1/epic.inner_ab12cd34.jsonl", (512 << 20) + 1);
    });
    let why = refused(&here, &archive);
    let says = "its epic.inner_ab12cd34.jsonl is larger than a run's";
    assert!(why.ends_with(says), "{why}");
}

/// REQ-DAEMON-036: an archive is filled up after its last member, as tar does, and no further.
#[test]
fn nothing_long_comes_after_a_bundle() {
    let brings = |after: usize| {
        let here = here();
        let archive = odd(&here, &json!({}), |tar| {
            tar.finish().unwrap();
            let ends = tar.get_ref().len();
            tar.get_mut().resize(ends + after, 0);
        });
        (here, archive)
    };
    let (here, archive) = brings(10 << 10);
    imported(&here.places, &archive).unwrap();
    let (here, archive) = brings(8 << 20);
    let why = refused(&here, &archive);
    assert!(
        why.ends_with("it goes on long after its last member"),
        "{why}"
    );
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
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(&archive).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o600, "whoever made it alone reads it");
    let none = at.with_file_name("none");
    fs::create_dir(&none).unwrap();
    let why = laid_out(&with, &none, &out.path().join("none")).unwrap_err();
    assert!(why.to_string().ends_with("is not a run"), "{why}");
    fs::remove_dir(out.path().join("none")).unwrap();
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
                || ["x.hmzepic", "data", "hmz", "epics", "chats", "run"].contains(&&*name);
            prop_assert!(own, "{name}");
        }
    }

    /// REQ-DAEMON-036: a bundle brought in where its epic is not is that epic, but for what is
    /// said of where it came from. A credential is struck, so none is drawn: of the shapes one has,
    /// `//who@` alone is short enough to come up by chance.
    #[test]
    fn a_bundle_brings_the_epic_it_was_made_of(
        tasks in prop::collection::vec(
            "[ -~\u{e9}\u{4e2d}\n]{0,20}".prop_filter("who signs in to a URL is struck", |one| {
                one.split_once("//").is_none_or(|(_, after)| !after.contains('@'))
            }),
            1..5,
        ),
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
