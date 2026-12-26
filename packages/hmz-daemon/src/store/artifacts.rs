//! The files a run registered: what its records say of them, and their bytes, each kept once
//! under its SHA-256 and read only where they are what was registered.

use std::collections::HashMap;
use std::fs::File;
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, Weak};

use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use unicode_general_category::{GeneralCategory, get_general_category};

use super::beneath;
use super::epics::name_of;
use crate::epic::{MANIFEST, loads, records};
use crate::rpc::RpcError;
use crate::session::lock;

/// Where a run keeps the bytes, in its directory.
pub const ARTIFACTS: &str = "artifacts";
/// The most bytes of one file, registrations of one run, and bytes of all its files.
pub const MOST_BYTES: u64 = 64 << 20;
pub const MOST: usize = 256;
pub const MOST_TOTAL: u64 = 256 << 20;
/// The most characters of a name.
const NAME: usize = 255;

/// One file registered.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Artifact {
    /// What the flow called it, which is no path.
    pub name: String,
    pub size: u64,
    pub digest: String,
}

/// What became of the bytes registered.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Standing {
    Present,
    /// Left out of the bundle the run came in, and why.
    Omitted(String),
    Missing,
    Damaged(&'static str),
}

pub fn is_digest(said: &str) -> bool {
    said.len() == 64
        && said
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

/// What a client may show a file as: nothing a browser would run.
pub fn media_type(name: &str) -> &'static str {
    let last = name.rsplit('/').next().unwrap_or(name);
    let extension = last.rsplit_once('.').map(|(_, one)| one.to_lowercase());
    match extension.as_deref() {
        Some("png") => "image/png",
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("gif") => "image/gif",
        Some(
            "txt" | "md" | "markdown" | "json" | "jsonl" | "csv" | "tsv" | "log" | "yaml" | "yml"
            | "toml" | "ini" | "cfg" | "py" | "rs" | "js" | "ts" | "sh" | "sql" | "diff" | "patch",
        ) => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

/// A name as it is kept: one a reader is shown whole, never a path.
pub fn named(name: &str) -> Result<String, String> {
    let shown =
        name.trim_matches(|one: char| one.is_whitespace() || matches!(one, '\x1c'..='\x1f'));
    if shown.is_empty() {
        return Err("an artifact needs a name".into());
    }
    if shown.chars().count() > NAME {
        return Err(format!("an artifact's name is at most {NAME} characters"));
    }
    let undrawn = |one: char| {
        use GeneralCategory::{Control, Format, LineSeparator, ParagraphSeparator, PrivateUse};
        matches!(
            get_general_category(one),
            Control | Format | LineSeparator | ParagraphSeparator | PrivateUse
        )
    };
    if shown.contains(undrawn) {
        return Err("an artifact's name is made of characters that are drawn".into());
    }
    if shown.split('/').any(|one| matches!(one, "" | "." | "..")) {
        return Err("an artifact's name is a name, not a path".into());
    }
    Ok(shown.to_owned())
}

/// The files the text of a record registers, in order.
pub fn registered(record: &str) -> Vec<Artifact> {
    let read = |line: &str| {
        let said = loads(line.as_bytes())?;
        let digest = said["digest"].as_str()?;
        let is = said["event"] == "artifact" && is_digest(digest);
        is.then_some(Artifact {
            name: said["name"].as_str()?.to_owned(),
            size: said["size"].as_u64()?,
            digest: digest.to_owned(),
        })
    };
    record.lines().filter_map(read).collect()
}

/// The files a run registered, its own first and then those of each flow it called.
fn listed(epic: &Path) -> Vec<Artifact> {
    let read = |record: PathBuf| std::fs::read(record).ok();
    let said = records(epic).into_iter().filter_map(read);
    said.flat_map(|said| registered(&String::from_utf8_lossy(&said)))
        .collect()
}

/// How long what is read is, and the SHA-256 of it.
pub(super) fn hashed(mut said: impl Read) -> io::Result<(u64, String)> {
    let (mut hashing, mut size) = (Sha256::new(), 0);
    let mut held = vec![0; 1 << 16];
    loop {
        let read = match said.read(&mut held) {
            Err(why) if why.kind() == io::ErrorKind::Interrupted => continue,
            read => read?,
        };
        if read == 0 {
            return Ok((size, hex::encode(hashing.finalize())));
        }
        hashing.update(&held[..read]);
        size += read as u64;
    }
}

/// The bytes registered under a digest, open at their start, where they are what was
/// registered; else what became of them.
fn checked(epic: &Path, digest: &str, size: u64) -> Result<File, Standing> {
    const UNREAD: Standing = Standing::Damaged("unreadable");
    const SIZE: Standing = Standing::Damaged("size mismatch");
    if size > MOST_BYTES {
        return Err(Standing::Damaged("invalid record"));
    }
    let kept = epic.join(ARTIFACTS);
    let (Ok(within), Ok(at)) = (kept.canonicalize(), kept.join(digest).canonicalize()) else {
        return Err(Standing::Missing);
    };
    if at != within.join(digest) {
        return Err(Standing::Damaged("outside artifacts directory"));
    }
    let mut file = beneath::opened(&at).map_err(|_| UNREAD)?;
    if file.metadata().map_err(|_| UNREAD)?.len() != size {
        return Err(SIZE);
    }
    let (read, holds) = hashed((&mut file).take(size + 1)).map_err(|_| UNREAD)?;
    if read != size {
        return Err(SIZE);
    }
    if holds != digest {
        return Err(Standing::Damaged("digest mismatch"));
    }
    file.seek(SeekFrom::Start(0)).map_err(|_| UNREAD)?;
    Ok(file)
}

/// What the bundle a run came in left out, by digest, with why; and what it carried. None for
/// a run that came in none.
fn left_out(epic: &Path) -> Option<(Vec<String>, HashMap<String, String>)> {
    let at = epic.canonicalize().ok()?.join(MANIFEST);
    let mut said = Vec::new();
    beneath::opened(&at).ok()?.read_to_end(&mut said).ok()?;
    let said = loads(String::from_utf8_lossy(&said).as_bytes())?;
    let said = said.get("artifacts").filter(|one| one.is_object())?;
    let of = |name: &str| said[name].as_array().into_iter().flatten();
    let digest = |one: &Value| {
        let digest = one["digest"].as_str().filter(|one| is_digest(one));
        digest.map(ToOwned::to_owned)
    };
    let omitted = of("omitted").filter_map(|one| {
        let why = one["reason"].as_str().filter(|why| !why.is_empty())?;
        Some((digest(one)?, why.to_owned()))
    });
    Some((
        of("carried").filter_map(digest).collect(),
        omitted.collect(),
    ))
}

/// Every file a run registered, and what became of its bytes.
pub fn catalog(epic: &Path) -> Vec<Value> {
    let registered = listed(epic);
    if registered.is_empty() {
        return Vec::new();
    }
    let left_out = left_out(epic);
    let mut stood: HashMap<(String, u64), Standing> = HashMap::new();
    let mut told = Vec::new();
    for one in registered {
        let key = (one.digest.clone(), one.size);
        let standing =
            stood
                .entry(key)
                .or_insert_with(|| match checked(epic, &one.digest, one.size) {
                    Ok(_) => Standing::Present,
                    Err(Standing::Missing) => match &left_out {
                        Some((carried, omitted)) if !carried.contains(&one.digest) => {
                            let why = omitted.get(&one.digest).map_or("excluded", |why| why);
                            Standing::Omitted(why.to_owned())
                        }
                        _ => Standing::Missing,
                    },
                    Err(standing) => standing,
                });
        let (status, why) = match standing {
            Standing::Present => ("present", ""),
            Standing::Omitted(why) => ("omitted", &**why),
            Standing::Missing => ("missing", ""),
            Standing::Damaged(why) => ("damaged", *why),
        };
        let mut said = json!({
            "name": one.name, "size": one.size, "digest": one.digest,
            "available": status == "present", "status": status, "type": media_type(&one.name),
        });
        if !why.is_empty() {
            said["reason"] = json!(why);
        }
        told.push(said);
    }
    told
}

/// The bytes under a digest that a run registered, open, with their size and every name they
/// were registered under.
pub fn verified(epic: &Path, digest: &str) -> Result<(File, u64, Vec<String>), RpcError> {
    if !is_digest(digest) {
        let why = "an artifact digest must be 64 lowercase hex characters";
        return Err(RpcError::bad_request(why));
    }
    let mut held = listed(epic);
    held.retain(|one| one.digest == digest);
    let name = name_of(epic);
    let Some(size) = held.first().map(|one| one.size) else {
        let why = format!("artifact {digest} is not registered in {name}");
        return Err(RpcError::not_found(why));
    };
    if held.iter().any(|one| one.size != size) {
        let why = format!("artifact {digest} is recorded at conflicting sizes");
        return Err(RpcError::conflict(why));
    }
    let file = checked(epic, digest, size).map_err(|standing| match standing {
        Standing::Damaged(why) => {
            RpcError::conflict(format!("artifact {digest} failed verification ({why})"))
        }
        _ => RpcError::not_found(format!("artifact {digest} bytes are not present in {name}")),
    })?;
    Ok((file, size, held.into_iter().map(|one| one.name).collect()))
}

/// Why a file is not registered.
#[derive(Debug)]
pub enum Unkept {
    /// More than a run may register, or no name.
    Refused(String),
    Io(io::Error),
}

/// Registers one file of a run: its bytes kept once, whole, and `record` told to write the
/// `artifact` line, no other registration of the run counted meanwhile.
pub fn stored(
    epic: &Path,
    name: &str,
    bytes: &[u8],
    record: impl FnOnce(Map<String, Value>) -> io::Result<()>,
) -> Result<Artifact, Unkept> {
    let refused = |why: String| Err(Unkept::Refused(why));
    let name = named(name).map_err(Unkept::Refused)?;
    let size = bytes.len() as u64;
    if size > MOST_BYTES {
        return refused(format!(
            "an artifact is at most {MOST_BYTES} bytes, and {name} is {size}"
        ));
    }
    let digest = hex::encode(Sha256::digest(bytes));
    let alone = alone(epic);
    let _alone = lock(&alone);
    let held = listed(epic);
    if held.len() >= MOST {
        let took = held.len();
        return refused(format!(
            "a run takes at most {MOST} artifact registrations, and took {took}"
        ));
    }
    let mut sizes: HashMap<&str, u64> = HashMap::new();
    for one in &held {
        if *sizes.entry(&one.digest).or_insert(one.size) != one.size {
            let digest = &one.digest;
            return refused(format!("the artifact {digest} is recorded at two sizes"));
        }
    }
    match sizes.get(&*digest) {
        Some(kept) if *kept != size => {
            return refused(format!(
                "the artifact {digest} is already kept at {kept} bytes, and {name} is {size}"
            ));
        }
        None if sizes.values().sum::<u64>() + size > MOST_TOTAL => {
            return refused(format!(
                "a run keeps at most {MOST_TOTAL} bytes of artifacts, and {name} would take it \
                 past that"
            ));
        }
        _ => {}
    }
    keeps(&epic.join(ARTIFACTS), &digest, bytes).map_err(Unkept::Io)?;
    let mut said = Map::new();
    said.insert("name".into(), json!(name));
    said.insert("size".into(), json!(size));
    said.insert("digest".into(), json!(digest));
    record(said).map_err(Unkept::Io)?;
    Ok(Artifact { name, size, digest })
}

/// Keeps bytes under their digest, never there half written.
fn keeps(within: &Path, digest: &str, bytes: &[u8]) -> io::Result<()> {
    std::fs::create_dir_all(within)?;
    let at = within.join(digest);
    if std::fs::read(&at).is_ok_and(|held| held == bytes) {
        return Ok(());
    }
    let made = hex::encode(rand::random::<[u8; 8]>());
    let beside = within.join(format!(".{digest}.{made}"));
    let mut file = File::options()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&beside)?;
    let put = file
        .write_all(bytes)
        .and_then(|()| file.sync_all())
        .and_then(|()| std::fs::rename(&beside, &at));
    if put.is_err() {
        let _ = std::fs::remove_file(&beside);
    }
    put
}

/// What one run's registrations are counted under, for as long as any is being made.
fn alone(epic: &Path) -> Arc<Mutex<()>> {
    static HELD: Mutex<Option<HashMap<PathBuf, Weak<Mutex<()>>>>> = Mutex::new(None);
    let mut held = lock(&HELD);
    let held = held.get_or_insert_default();
    held.retain(|_, one| one.strong_count() > 0);
    if let Some(one) = held.get(epic).and_then(Weak::upgrade) {
        return one;
    }
    let one = Arc::new(Mutex::new(()));
    held.insert(epic.to_owned(), Arc::downgrade(&one));
    one
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::appended;

    fn epic() -> (tempfile::TempDir, PathBuf) {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().canonicalize().unwrap().join("e");
        std::fs::create_dir(&at).unwrap();
        std::fs::write(at.join("epic.jsonl"), "{\"event\": \"began\"}\n").unwrap();
        (root, at)
    }

    fn keeps(at: &Path, name: &str, bytes: &[u8]) -> Result<Artifact, String> {
        let record = |mut said: Map<String, Value>| {
            said.insert("event".into(), json!("artifact"));
            appended(&at.join("epic.jsonl"), &Value::Object(said), false, false)
        };
        stored(at, name, bytes, record).map_err(|why| match why {
            Unkept::Refused(why) => why,
            Unkept::Io(why) => panic!("{why}"),
        })
    }

    #[test]
    fn a_name_is_shown_as_it_is() {
        for good in ["a", "plots/one.png", "a b", "\u{4e2d}.txt", "..a", "a\\b"] {
            assert_eq!(named(&format!(" {good}\n")).as_deref(), Ok(good));
        }
        for bad in [
            "",
            " ",
            "/a",
            "a//b",
            "a/",
            ".",
            "a/../b",
            "a\u{202e}b",
            "a\0",
            "a\u{2028}b",
            "a\u{e000}",
            "a\u{200d}b",
        ] {
            assert!(named(bad).is_err(), "{bad:?}");
        }
        assert!(named(&"\u{4e2d}".repeat(NAME)).is_ok());
        assert!(named(&"a".repeat(NAME + 1)).is_err());
    }

    #[test]
    fn no_file_is_shown_as_what_a_browser_runs() {
        assert_eq!(media_type("a/B.PNG"), "image/png");
        assert_eq!(media_type("a.py"), "text/plain; charset=utf-8");
        for other in ["a.html", "a.svg", "png", "a.png/b", ""] {
            assert_eq!(media_type(other), "application/octet-stream", "{other}");
        }
    }

    #[test]
    fn one_file_registered_twice_is_kept_once() {
        let (_root, at) = epic();
        let one = keeps(&at, "a", b"made").unwrap();
        assert_eq!(keeps(&at, "b", b"made").unwrap().digest, one.digest);
        assert_eq!(std::fs::read_dir(at.join(ARTIFACTS)).unwrap().count(), 1);
        let (mut file, size, names) = verified(&at, &one.digest).unwrap();
        let mut held = String::new();
        file.read_to_string(&mut held).unwrap();
        assert_eq!(
            (&*held, size, names),
            ("made", 4, vec!["a".into(), "b".into()])
        );
        // Bytes under it that are not they are written over.
        std::fs::write(at.join(ARTIFACTS).join(&one.digest), "mode").unwrap();
        assert_eq!(verified(&at, &one.digest).unwrap_err().code, 409);
        keeps(&at, "c", b"made").unwrap();
        assert!(verified(&at, &one.digest).is_ok());
    }

    #[test]
    fn no_more_is_registered_than_a_run_may() {
        let (_root, at) = epic();
        let line = |digest: String, size: u64| json!({"event": "artifact", "name": "a", "size": size, "digest": digest});
        for at_ in 0..4_u8 {
            let said = line(hex::encode([at_; 32]), MOST_BYTES);
            appended(&at.join("epic.jsonl"), &said, false, false).unwrap();
        }
        assert!(keeps(&at, "a", b"a").unwrap_err().contains("past that"));
        for _ in 4..MOST {
            let said = line("0".repeat(64), MOST_BYTES);
            appended(&at.join("epic.jsonl"), &said, false, false).unwrap();
        }
        assert!(keeps(&at, "a", b"").unwrap_err().contains("256"));
    }

    /// One file is bounded, and the whole counts bytes once however often they are registered.
    #[test]
    fn the_bytes_of_a_run_are_bounded() {
        let (_root, at) = epic();
        let much = vec![0; MOST_BYTES as usize + 1];
        let why = keeps(&at, "a", &much).unwrap_err();
        assert!(why.contains(&MOST_BYTES.to_string()), "{why}");
        assert!(listed(&at).is_empty() && !at.join(ARTIFACTS).exists());
        keeps(&at, "a", b"made").unwrap();
        let mut left = MOST_TOTAL - 4;
        for one in 0_u8.. {
            let size = left.min(MOST_BYTES);
            let digest = hex::encode([one; 32]);
            let said = json!({"event": "artifact", "name": "b", "size": size, "digest": digest});
            appended(&at.join("epic.jsonl"), &said, false, false).unwrap();
            left -= size;
            if left == 0 {
                break;
            }
        }
        assert!(keeps(&at, "c", b"c").unwrap_err().contains("past that"));
        keeps(&at, "c", b"made").unwrap();
    }

    /// Of a run whose records say one digest at two sizes, nothing says which bytes it is of.
    #[test]
    fn one_digest_is_never_recorded_at_two_sizes() {
        let digest = hex::encode(Sha256::digest(b"made"));
        let line =
            |size: u64| json!({"event": "artifact", "name": "a", "size": size, "digest": digest});
        for (sizes, name, bytes, why) in [
            (&[5][..], "b", b"made", "already kept at 5 bytes"),
            (&[4, 5], "b", b"else", "recorded at two sizes"),
        ] {
            let (_root, at) = epic();
            for size in sizes {
                appended(&at.join("epic.jsonl"), &line(*size), false, false).unwrap();
            }
            let before = std::fs::read(at.join("epic.jsonl")).unwrap();
            let refused = keeps(&at, name, bytes).unwrap_err();
            assert!(refused.contains(why), "{refused}");
            assert_eq!(std::fs::read(at.join("epic.jsonl")).unwrap(), before);
            assert!(!at.join(ARTIFACTS).exists());
        }
    }

    #[test]
    fn registrations_at_once_are_each_counted() {
        let (_root, at) = epic();
        std::thread::scope(|scope| {
            for one in 0..8 {
                let at = &at;
                scope.spawn(move || {
                    for two in 0..40 {
                        let _ = keeps(at, "a", format!("{one}.{two}").as_bytes());
                    }
                });
            }
        });
        assert_eq!(listed(&at).len(), MOST);
    }

    #[test]
    fn a_link_is_no_artifact() {
        let (root, at) = epic();
        let one = keeps(&at, "a", b"made").unwrap();
        let blob = at.join(ARTIFACTS).join(&one.digest);
        std::fs::rename(&blob, root.path().join("out")).unwrap();
        std::os::unix::fs::symlink(root.path().join("out"), &blob).unwrap();
        let said = catalog(&at);
        assert_eq!(said[0]["reason"], "outside artifacts directory");
        assert_eq!(verified(&at, &one.digest).unwrap_err().code, 409);
    }
}
