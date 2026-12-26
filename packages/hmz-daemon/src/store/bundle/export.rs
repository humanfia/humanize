//! Everything one run wrote, and every log of its sessions, handed over without a credential.

use std::collections::HashSet;
use std::fs::{File, OpenOptions};
use std::io::{self, BufRead, BufReader, BufWriter, ErrorKind, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use flate2::Compression;
use flate2::write::GzEncoder;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::EXTENSION;
use super::manifest::{manifest, pretty};
use super::scrub::Scrubber;
use crate::epic::{Had, Kept, MANIFEST, RESUME, SESSIONS, TRACES, read, records};
use crate::places::Places;
use crate::store::artifacts::{ARTIFACTS, Artifact, registered};
use crate::store::beneath;
use crate::store::epics::{Harnesses, logs, name_of};

/// How much of a file is held in memory once struck, before the rest goes to the disk.
const SPOOL: usize = 1 << 20;

/// The profiles a run may have kept, of its programs and of its flow's own Python.
const PROFILES: [&str; 2] = ["profile.jsonl", "flow-profile.jsonl"];

/// Where a bundle's files are put, each by its name in it.
trait Holding {
    /// Puts a text in line by line, struck: whether it could be read to its end.
    fn copies(&mut self, name: &str, from: File, scrub: &Scrubber) -> io::Result<bool>;
    fn puts(&mut self, name: &str, bytes: &[u8]) -> io::Result<()>;
}

/// What a run is written out with.
pub struct Laying<'a> {
    pub places: &'a Places,
    pub harnesses: &'a dyn Harnesses,
}

/// Writes one run as `<name>.hmzepic` in a directory, with the bytes of the files it
/// registered where `artifacts`: where it is, and its manifest.
pub fn bundle(
    with: &Laying<'_>,
    epic: &Path,
    into: &Path,
    artifacts: bool,
) -> io::Result<(PathBuf, Value)> {
    let name = name_of(epic);
    let landed = into.join(format!("{name}{EXTENSION}"));
    let made = hex::encode(rand::random::<[u8; 8]>());
    // Put in place whole, and read by whoever asked for it alone: it is what they said.
    let beside = into.join(format!(".{name}{EXTENSION}.{made}.new"));
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&beside)?;
    let writes = || {
        let gzip = GzEncoder::new(BufWriter::new(file), Compression::default());
        let mut archive = Archive {
            tar: tar::Builder::new(gzip),
            under: name,
            spill: into.to_owned(),
        };
        let said = hands(with, epic, &mut archive, artifacts)?;
        archive.tar.into_inner()?.finish()?.into_inner()?;
        std::fs::rename(&beside, &landed)?;
        Ok(said)
    };
    let said = writes();
    if said.is_err() {
        let _ = std::fs::remove_file(&beside);
    }
    said.map(|said| (landed, said))
}

/// Writes what a bundle of one run holds as files under a directory of its own, but for the
/// bytes of what it registered: its manifest.
pub fn laid_out(with: &Laying<'_>, epic: &Path, into: &Path) -> io::Result<Value> {
    std::fs::create_dir_all(into)?;
    let mut directory = Directory(into.canonicalize()?);
    hands(with, epic, &mut directory, false)
}

/// Hands over everything a bundle holds, its manifest last, and answers that.
fn hands(
    with: &Laying<'_>,
    epic: &Path,
    into: &mut dyn Holding,
    artifacts: bool,
) -> io::Result<Value> {
    let gone = || {
        io::Error::new(
            ErrorKind::NotFound,
            format!("{} is not a run", epic.display()),
        )
    };
    let ran: Had = read(with.places, epic)?.ok_or_else(gone)?;
    let root = epic.canonicalize()?;
    let scrub = Scrubber::of(with.places, &ran);
    let mut names = Names(HashSet::from([MANIFEST.to_owned()]));
    let mut held: Vec<String> = Vec::new();
    // What it registered is read off the very bytes that go in: the run may be going on.
    let mut said = Vec::new();
    let own: Vec<PathBuf> = records(&root);
    for (name, source) in files(&root, &own) {
        let Ok(file) = beneath::opened(&source) else {
            continue;
        };
        let name = names.takes(&scrub.struck(&name));
        if own.contains(&source) {
            let mut text = Vec::new();
            if BufReader::new(file).read_to_end(&mut text).is_err() {
                continue;
            }
            let text = scrub.text(&lines(&text));
            into.puts(&name, text.as_bytes())?;
            said.extend(registered(&text));
        } else if !into.copies(&name, file, &scrub)? {
            continue;
        }
        held.push(name);
    }
    let mut logged: Vec<(&Kept, Vec<String>)> = Vec::new();
    for one in &ran.sessions {
        // One opened again is the same files.
        if let Some((_, kept)) = logged.iter().find(|(other, _)| other.name == one.name) {
            let kept = kept.clone();
            logged.push((one, kept));
            continue;
        }
        let harness = with.harnesses.named(&one.backend).ok().flatten();
        let mut kept = Vec::new();
        for (name, source) in logs(&root, one, harness.as_ref()) {
            let under = names.takes(&scrub.struck(&format!("{SESSIONS}/{}/{name}", one.name)));
            let Ok(file) = beneath::opened(&source) else {
                continue;
            };
            if into.copies(&under, file, &scrub)? {
                kept.push(name);
                held.push(under);
            }
        }
        logged.push((one, kept));
    }
    let (mut carried, mut omitted) = (Vec::new(), Vec::new());
    if artifacts {
        for (one, names) in blobs(&said) {
            let digest = &one.digest;
            match blob(&root, &one) {
                Ok(bytes) => {
                    // As it is: what a flow hands over is what a reader is meant to have.
                    let name = format!("{ARTIFACTS}/{digest}");
                    into.puts(&name, &bytes)?;
                    held.push(name);
                    carried.push(json!({"digest": digest, "size": one.size, "names": names}));
                }
                Err(why) => {
                    omitted.push(json!({"digest": digest, "reason": why, "names": names}));
                }
            }
        }
    }
    let mut told = manifest(epic, &ran, with.harnesses, &logged, &held);
    let listed = |one: &Artifact| json!({"name": one.name, "size": one.size, "digest": one.digest});
    let records: Vec<Value> = said.iter().map(listed).collect();
    told.insert(
        "artifacts".into(),
        json!({"records": records, "carried": carried, "omitted": omitted}),
    );
    let told = scrub.json(&pretty(&Value::Object(told)));
    into.puts(MANIFEST, told.as_bytes())?;
    serde_json::from_str(&told).map_err(io::Error::other)
}

/// Names files go in under, none twice: two may be one once struck.
struct Names(HashSet<String>);

impl Names {
    fn takes(&mut self, name: &str) -> String {
        let mut taken = name.to_owned();
        let mut at = 1;
        while !self.0.insert(taken.clone()) {
            at += 1;
            taken = format!("{name}.{at}");
        }
        taken
    }
}

/// Everything a run wrote of itself, by its name in a bundle: what a resumable flow kept
/// first, so that what the records say was spent covers at least what it got to.
fn files(root: &Path, records: &[PathBuf]) -> Vec<(String, PathBuf)> {
    let regular = |at: &Path| at.symlink_metadata().is_ok_and(|one| one.is_file());
    let own = |name: &str| (name.to_owned(), root.join(name));
    let mut all = vec![own(RESUME)];
    all.extend(records.iter().map(|one| (name_of(one), one.clone())));
    all.extend(PROFILES.map(own));
    let traces = std::fs::read_dir(root.join(TRACES)).into_iter().flatten();
    let mut traces: Vec<PathBuf> = traces.flatten().map(|one| one.path()).collect();
    traces.sort();
    let named = |one: PathBuf| (format!("{TRACES}/{}", name_of(&one)), one);
    all.extend(traces.into_iter().map(named));
    all.retain(|(_, at)| regular(at));
    all
}

/// Each file registered once, with every name it was registered under.
fn blobs(said: &[Artifact]) -> Vec<(Artifact, Vec<&str>)> {
    let mut held: Vec<(Artifact, Vec<&str>)> = Vec::new();
    for one in said {
        match held.iter_mut().find(|(kept, _)| kept.digest == one.digest) {
            Some((kept, names)) => {
                kept.size = one.size;
                names.push(&one.name);
            }
            None => held.push((one.clone(), vec![&one.name])),
        }
    }
    held
}

/// The bytes registered, or why they are left out.
fn blob(root: &Path, one: &Artifact) -> Result<Vec<u8>, &'static str> {
    let at = root.join(ARTIFACTS).join(&one.digest);
    let file = beneath::opened(&at).map_err(|why| match why.kind() {
        ErrorKind::NotFound => "missing",
        _ => "damaged",
    })?;
    let mut bytes = Vec::new();
    let read = file
        .take(one.size.saturating_add(1))
        .read_to_end(&mut bytes);
    let whole = read.is_ok()
        && bytes.len() as u64 == one.size
        && hex::encode(Sha256::digest(&bytes)) == one.digest;
    whole.then_some(bytes).ok_or("damaged")
}

/// A text as Python reads one: whatever is not UTF-8 replaced, and every line ended alike.
fn lines(said: &[u8]) -> String {
    let said = String::from_utf8_lossy(said);
    if said.contains('\r') {
        said.replace("\r\n", "\n").replace('\r', "\n")
    } else {
        said.into_owned()
    }
}

/// Writes a text line by line, struck. None where it could not be read to its end.
fn strikes(from: File, scrub: &Scrubber, into: &mut impl Write) -> io::Result<Option<u64>> {
    let mut reading = BufReader::new(from);
    let mut size = 0;
    let mut line = Vec::new();
    loop {
        line.clear();
        match reading.read_until(b'\n', &mut line) {
            Err(_) => return Ok(None),
            Ok(0) => return Ok(Some(size)),
            Ok(_) => {}
        }
        let struck = scrub.text(&lines(&line));
        into.write_all(struck.as_bytes())?;
        size += struck.len() as u64;
    }
}

struct Archive<W: Write> {
    tar: tar::Builder<W>,
    under: String,
    spill: PathBuf,
}

impl<W: Write> Archive<W> {
    fn adds(&mut self, name: &str, size: u64, from: impl Read) -> io::Result<()> {
        // Nothing of this machine or whoever asked: no owner, and the plainest mode.
        let mut header = tar::Header::new_gnu();
        // Said to be a file, as an archive older than any type of member leaves unsaid.
        header.set_entry_type(tar::EntryType::Regular);
        header.set_size(size);
        header.set_mode(0o644);
        let now = SystemTime::now().duration_since(UNIX_EPOCH);
        header.set_mtime(now.unwrap_or_default().as_secs());
        let name = format!("{}/{name}", self.under);
        self.tar.append_data(&mut header, name, from)
    }
}

impl<W: Write> Holding for Archive<W> {
    fn copies(&mut self, name: &str, from: File, scrub: &Scrubber) -> io::Result<bool> {
        let mut spool = Spool {
            held: Vec::new(),
            file: None,
            within: self.spill.clone(),
        };
        let Some(size) = strikes(from, scrub, &mut spool)? else {
            return Ok(false);
        };
        let Spool { held, file, .. } = spool;
        match file {
            Some(mut file) => {
                file.seek(SeekFrom::Start(0))?;
                self.adds(name, size, file)?;
            }
            None => self.adds(name, size, &held[..])?,
        }
        Ok(true)
    }

    fn puts(&mut self, name: &str, bytes: &[u8]) -> io::Result<()> {
        self.adds(name, bytes.len() as u64, bytes)
    }
}

/// What is written, in memory while it is small, and then in a file no name is kept of.
struct Spool {
    held: Vec<u8>,
    file: Option<File>,
    within: PathBuf,
}

impl Write for Spool {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if let Some(file) = &mut self.file {
            file.write_all(bytes)?;
            return Ok(bytes.len());
        }
        self.held.extend_from_slice(bytes);
        if self.held.len() > SPOOL {
            let made = hex::encode(rand::random::<[u8; 8]>());
            let at = self.within.join(format!(".{made}.spool"));
            let mut file = OpenOptions::new()
                .read(true)
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&at)?;
            std::fs::remove_file(&at)?;
            file.write_all(&self.held)?;
            self.held = Vec::new();
            self.file = Some(file);
        }
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

/// A directory files are put under, whole, and never through a link in it.
struct Directory(PathBuf);

impl Directory {
    fn made(&self, name: &str) -> io::Result<(PathBuf, File)> {
        let out = || io::Error::other(format!("{name:?} is outside {}", self.0.display()));
        let mut at = self.0.clone();
        let parts: Vec<Component<'_>> = Path::new(name).components().collect();
        let Some((last, above)) = parts.split_last() else {
            return Err(out());
        };
        for one in above {
            let Component::Normal(one) = one else {
                return Err(out());
            };
            at.push(one);
            match std::fs::create_dir(&at) {
                Err(why) if why.kind() == ErrorKind::AlreadyExists => {
                    if !at.symlink_metadata()?.is_dir() {
                        return Err(out());
                    }
                }
                made => made?,
            }
        }
        let Component::Normal(last) = last else {
            return Err(out());
        };
        at.push(last);
        let file = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .custom_flags(libc::O_NOFOLLOW)
            .open(&at)?;
        Ok((at, file))
    }
}

impl Holding for Directory {
    fn copies(&mut self, name: &str, from: File, scrub: &Scrubber) -> io::Result<bool> {
        let (at, file) = self.made(name)?;
        let mut writing = BufWriter::new(file);
        let went = strikes(from, scrub, &mut writing)?.is_some();
        writing.flush()?;
        if !went {
            std::fs::remove_file(at)?;
        }
        Ok(went)
    }

    fn puts(&mut self, name: &str, bytes: &[u8]) -> io::Result<()> {
        self.made(name)?.1.write_all(bytes)
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::symlink;

    use super::*;
    use crate::store::epics::Harness;

    struct NoHarness;

    impl Harnesses for NoHarness {
        fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
            Ok(None)
        }
    }

    /// Takes what is handed over, and once it takes the first of two that were both listed,
    /// puts a link in the place of the other.
    struct Swaps {
        /// The end of the first one's name, the other, and what that is made a link to.
        each: Vec<(&'static str, PathBuf, PathBuf)>,
        held: Vec<(String, String)>,
    }

    impl Swaps {
        fn takes(&mut self, name: &str, said: String) {
            for (_, at, to) in self.each.iter().filter(|one| name.ends_with(one.0)) {
                fs::remove_file(at).unwrap();
                symlink(to, at).unwrap();
            }
            self.held.push((name.to_owned(), said));
        }
    }

    impl Holding for Swaps {
        fn copies(&mut self, name: &str, mut from: File, _scrub: &Scrubber) -> io::Result<bool> {
            let mut said = String::new();
            from.read_to_string(&mut said)?;
            self.takes(name, said);
            Ok(true)
        }
        fn puts(&mut self, name: &str, bytes: &[u8]) -> io::Result<()> {
            self.takes(name, String::from_utf8_lossy(bytes).into_owned());
            Ok(())
        }
    }

    /// REQ-DAEMON-036: a log, or a trace, made a link once it was listed is not followed.
    #[test]
    fn a_link_put_in_place_of_a_file_listed_is_not_followed() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let secret = root.path().join("secret");
        fs::write(&secret, "not of this run\n").unwrap();
        let epic = places.epics_dir().join("w").join("1");
        for under in ["sessions/ada-1", TRACES] {
            fs::create_dir_all(epic.join(under)).unwrap();
        }
        let record = [
            json!({"event": "began", "at": "2026-01-01T00:00:00Z", "kind": "flow",
                "flow": "ralph", "workspace": "/w"}),
            json!({"event": "opened", "at": "2026-01-01T00:00:01Z", "agent": "ada",
                "backend": "none", "session": "s1", "name": "ada-1"}),
        ];
        let record: String = record.iter().map(|one| format!("{one}\n")).collect();
        fs::write(epic.join("epic.jsonl"), record).unwrap();
        let (trace, log) = (
            epic.join("traces/t.json"),
            epic.join("sessions/ada-1/2.jsonl"),
        );
        for at in [&trace, &log, &epic.join("sessions/ada-1/1.jsonl")] {
            fs::write(at, "of this run\n").unwrap();
        }
        let hands_over = |each| {
            let mut into = Swaps {
                each,
                held: Vec::new(),
            };
            let with = Laying {
                places: &places,
                harnesses: &NoHarness,
            };
            let told = hands(&with, &epic, &mut into, false).unwrap();
            let logs = told["sessions"][0]["logs"].clone();
            into.held.pop();
            let names: Vec<String> = into.held.iter().map(|one| one.0.clone()).collect();
            assert!(into.held.iter().all(|one| !one.1.contains("not of")));
            (names, logs)
        };
        let whole = [
            "epic.jsonl",
            "traces/t.json",
            "sessions/ada-1/1.jsonl",
            "sessions/ada-1/2.jsonl",
        ];
        let (names, logs) = hands_over(Vec::new());
        assert_eq!(
            (names, logs),
            (
                whole.map(str::to_owned).into(),
                json!(["1.jsonl", "2.jsonl"])
            )
        );
        let (names, logs) = hands_over(vec![
            ("epic.jsonl", trace.clone(), secret.clone()),
            ("ada-1/1.jsonl", log.clone(), secret.clone()),
        ]);
        assert_eq!(names, ["epic.jsonl", "sessions/ada-1/1.jsonl"]);
        assert_eq!(logs, json!(["1.jsonl"]));
    }
}
