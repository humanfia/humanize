//! The mirror kept against a target held in a map: `hmz/tests/unit/coganchor/test_shadow.py`,
//! case for case, and the ledger shared with Python's `_Ledger` (ignored by default: it needs
//! `uv` and the repository's Python; run with `cargo test -- --ignored`).

use std::collections::BTreeMap;
use std::fs::{self, File};
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, UNIX_EPOCH};

use serde_json::{Value, json};

use super::*;

/// A file, directory or link on the fake target.
#[derive(Clone, Debug)]
struct Entry {
    kind: &'static str,
    body: Vec<u8>,
    mode: u32,
    mtime_ns: i64,
    target: String,
}

impl Entry {
    fn file(body: &[u8]) -> Entry {
        Entry {
            kind: "file",
            body: body.to_vec(),
            mode: 0o100644,
            mtime_ns: 1_000_000_000,
            target: String::new(),
        }
    }

    fn dir() -> Entry {
        Entry {
            kind: "dir",
            mode: 0o40755,
            ..Entry::file(b"")
        }
    }

    fn link(target: &str) -> Entry {
        Entry {
            kind: "link",
            mode: 0o120777,
            target: target.into(),
            ..Entry::file(b"")
        }
    }
}

type ListHook = Box<dyn Fn(&str) -> Option<Result<Meta, RemoteError>> + Send + Sync>;
type WriteHook = Box<dyn Fn(&str) + Send + Sync>;

/// A target held in a map of virtual paths, answering as `RemoteClient` does.
#[derive(Default)]
struct Target {
    tree: Mutex<BTreeMap<String, Entry>>,
    listed: Mutex<Vec<String>>,
    read: Mutex<Vec<String>>,
    written: Mutex<BTreeMap<String, Vec<u8>>>,
    /// Called before a listing; an answer it gives is the listing's.
    on_list: Mutex<Option<ListHook>>,
    /// Called after a write is taken.
    on_write: Mutex<Option<WriteHook>>,
    /// What a read fails with, if anything.
    read_fails: Mutex<Option<RemoteError>>,
    write_fails: Mutex<BTreeMap<String, RemoteError>>,
    /// The inodes of its files where they are asked for, by path: one no file here has for the rest.
    numbers: Mutex<BTreeMap<String, u64>>,
    /// Why it does not say the inode of a file.
    untold: Mutex<BTreeMap<String, i32>>,
    /// The files whose inode was asked for.
    numbered: Mutex<Vec<String>>,
}

impl Target {
    fn put(&self, path: &str, entry: Entry) {
        self.tree.lock().unwrap().insert(path.into(), entry);
    }

    fn listed(&self) -> Vec<String> {
        self.listed.lock().unwrap().clone()
    }

    fn read(&self) -> Vec<String> {
        self.read.lock().unwrap().clone()
    }

    fn written(&self) -> BTreeMap<String, Vec<u8>> {
        self.written.lock().unwrap().clone()
    }
}

impl Remote for Target {
    fn listdir(&self, path: &str) -> Result<Meta, RemoteError> {
        self.listed.lock().unwrap().push(path.into());
        if let Some(hook) = &*self.on_list.lock().unwrap()
            && let Some(answer) = hook(path)
        {
            return answer;
        }
        let tree = self.tree.lock().unwrap();
        match tree.get(path) {
            None => return Err(RemoteError::new(libc::ENOENT, "gone")),
            Some(held) if held.kind != "dir" => {
                return Err(RemoteError::new(libc::ENOTDIR, "not a directory"));
            }
            Some(_) => {}
        }
        let entries: Vec<Value> = tree
            .iter()
            .filter_map(|(name, entry)| {
                let (parent, base) = name.rsplit_once('/')?;
                (parent == path && name != path).then(|| {
                    let mut said = json!({
                        "name": base,
                        "kind": entry.kind,
                        "mode": entry.mode,
                        "size": entry.body.len(),
                        "mtime_ns": entry.mtime_ns,
                    });
                    if entry.kind == "link" {
                        said["target"] = json!(entry.target);
                    }
                    said
                })
            })
            .collect();
        Ok(json!({ "entries": entries }).as_object().unwrap().clone())
    }

    fn read_file(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        self.read.lock().unwrap().push(path.into());
        if let Some(why) = self.read_fails.lock().unwrap().clone() {
            return Err(why);
        }
        let entry = self.tree.lock().unwrap()[path].clone();
        let meta = json!({"size": entry.body.len(), "mtime_ns": entry.mtime_ns});
        Ok((entry.body, meta.as_object().unwrap().clone()))
    }

    fn number(&self, path: &str) -> Result<u64, RemoteError> {
        self.numbered.lock().unwrap().push(path.into());
        if let Some(errno) = self.untold.lock().unwrap().get(path) {
            return Err(RemoteError::errno(*errno));
        }
        let numbers = self.numbers.lock().unwrap();
        Ok(numbers.get(path).copied().unwrap_or(u64::MAX))
    }

    fn write_file(&self, path: &str, data: &[u8], mode: Option<u32>) -> Result<Meta, RemoteError> {
        if let Some(why) = self.write_fails.lock().unwrap().get(path) {
            return Err(why.clone());
        }
        self.written
            .lock()
            .unwrap()
            .insert(path.into(), data.to_vec());
        self.put(
            path,
            Entry {
                mode: mode.unwrap_or(0o100644),
                mtime_ns: 2_000_000_000,
                ..Entry::file(data)
            },
        );
        if let Some(hook) = &*self.on_write.lock().unwrap() {
            hook(path);
        }
        let meta = json!({"size": data.len(), "mtime_ns": 2_000_000_000i64});
        Ok(meta.as_object().unwrap().clone())
    }
}

fn router(root: &Path, local_paths: Vec<String>) -> Arc<Router> {
    use crate::cog::router::{Layout, RouterConfig};
    Arc::new(Router::new(RouterConfig {
        layouts: vec![Layout::create(&from_path(root), Some("/w"))],
        local_paths,
        ..RouterConfig::default()
    }))
}

/// A shadow tree at `<tmp>/mirror`, of a workspace the target calls `/w`.
struct Mirror {
    _dir: tempfile::TempDir,
    tmp: PathBuf,
    root: PathBuf,
    target: Arc<Target>,
    tree: ShadowTree,
}

impl Mirror {
    fn new() -> Mirror {
        let dir = tempfile::tempdir().unwrap();
        let tmp = dir.path().canonicalize().unwrap();
        let root = tmp.join("mirror");
        let target = Arc::new(Target::default());
        target.put("/w", Entry::dir());
        target.put(
            "/w/a.txt",
            Entry {
                mode: 0o100640,
                mtime_ns: 5_000_000_000,
                ..Entry::file(b"hello")
            },
        );
        target.put("/w/empty", Entry::file(b""));
        target.put("/w/sub", Entry::dir());
        target.put("/w/sub/deep.txt", Entry::file(b"deep"));
        target.put("/w/link", Entry::link("a.txt"));
        // Made before any tree works in it, as `prepare_shadow_root` makes it.
        fs::create_dir(&root).unwrap();
        let tree = Mirror::tree(&target, &tmp, &root, false);
        Mirror {
            _dir: dir,
            tmp,
            root,
            target,
            tree,
        }
    }

    /// Another tree on this mirror; `shared`, joining the ledger the registry keeps for it.
    fn turn(&self, shared: bool) -> ShadowTree {
        Mirror::tree(&self.target, &self.tmp, &self.root, shared)
    }

    fn tree(target: &Arc<Target>, tmp: &Path, root: &Path, shared: bool) -> ShadowTree {
        let entry = registry::registry_entry(&tmp.join("shadows"), root);
        ShadowTree::build(
            target.clone(),
            router(root, vec![]),
            Root::open(root).unwrap(),
            shared.then_some((entry.as_path(), root)),
        )
    }

    fn path(&self, name: &str) -> PathBuf {
        if name.is_empty() {
            self.root.clone()
        } else {
            self.root.join(name)
        }
    }
}

fn names(dir: &Path) -> Vec<String> {
    let mut found: Vec<String> = fs::read_dir(dir)
        .unwrap()
        .map(|one| one.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    found.sort();
    found
}

/// A file's modification time, to the nanosecond.
fn mtime_ns(info: &fs::Metadata) -> i64 {
    info.mtime() * 1_000_000_000 + info.mtime_nsec()
}

/// Sets a file's modification time, as a placeholder has it.
fn set_mtime(path: &Path, mtime_ns: u64) {
    let at = UNIX_EPOCH + Duration::from_nanos(mtime_ns);
    File::options()
        .write(true)
        .open(path)
        .unwrap()
        .set_modified(at)
        .unwrap();
}

fn listed(paths: &[&str]) -> Vec<String> {
    paths.iter().map(|one| one.to_string()).collect()
}

fn written(pairs: &[(&str, &[u8])]) -> BTreeMap<String, Vec<u8>> {
    pairs
        .iter()
        .map(|(path, body)| (path.to_string(), body.to_vec()))
        .collect()
}

#[test]
fn a_directory_is_mirrored_as_placeholders() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert_eq!(names(&m.root), ["a.txt", "empty", "link", "sub"]);
    let placeholder = fs::symlink_metadata(m.path("a.txt")).unwrap();
    assert_eq!(placeholder.size(), 5);
    assert_eq!(placeholder.permissions().mode() & 0o7777, 0o640);
    assert_eq!(mtime_ns(&placeholder), 5_000_000_000);
    assert_eq!(placeholder.atime(), 5);
    assert!(m.path("sub").is_dir());
    assert_eq!(fs::read_link(m.path("link")).unwrap(), Path::new("a.txt"));
    assert_eq!(m.target.listed(), listed(&["/w"]));
}

/// Tells the target that a file of its own has the inode the one here has.
fn number(m: &Mirror, name: &str) {
    let ino = fs::symlink_metadata(m.path(name)).unwrap().ino();
    let path = format!("/w/{name}");
    m.target.numbers.lock().unwrap().insert(path, ino);
}

#[test]
fn a_directory_of_the_targets_own_files_is_left_as_it_is() {
    let m = Mirror::new();
    m.target.put("/w/sub/z.txt", Entry::file(b"zzz"));
    fs::create_dir(m.path("sub")).unwrap();
    for (name, held) in [
        ("a.txt", "mine"),
        ("sub/deep.txt", "mine"),
        ("kept", "mine"),
    ] {
        fs::write(m.path(name), held).unwrap();
    }
    number(&m, "a.txt");
    number(&m, "sub/deep.txt");

    let why = m.tree.check().unwrap_err().to_string();
    let said = format!("{UNMIRRORED} {}: ", m.root.display());
    assert!(why.starts_with(&said), "{why}");
    let why = m.tree.ensure_directory(&m.path("")).unwrap_err();

    assert_eq!(why.errno, libc::EBUSY);
    assert_eq!(names(&m.root), ["a.txt", "kept", "sub"]);
    for name in ["a.txt", "sub/deep.txt", "kept"] {
        assert_eq!(fs::read(m.path(name)).unwrap(), b"mine", "{name}");
    }
}

#[test]
fn files_numbered_alike_on_two_file_systems_are_told_apart_by_another() {
    let m = Mirror::new();
    m.target.put("/w/last", Entry::file(b""));
    for name in ["a.txt", "empty", "last"] {
        fs::write(m.path(name), "was").unwrap();
    }
    number(&m, "a.txt");

    m.tree.check().unwrap();
    m.tree.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::metadata(m.path("a.txt")).unwrap().len(), 5);
    assert_eq!(fs::metadata(m.path("empty")).unwrap().len(), 0);
    // Asked until enough are found to be others, and of that file system never again.
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("sub")).unwrap();
    let numbered = m.target.numbered.lock().unwrap().clone();
    assert_eq!(numbered, listed(&["/w/a.txt", "/w/empty", "/w/last"]));
}

#[test]
fn one_file_that_is_another_says_nothing_of_the_rest() {
    let m = Mirror::new();
    fs::create_dir(m.path("sub")).unwrap();
    for name in ["a.txt", "sub/deep.txt"] {
        fs::write(m.path(name), "mine").unwrap();
    }
    number(&m, "sub/deep.txt");

    m.tree.ensure_directory(&m.path("")).unwrap();
    let why = m.tree.ensure_directory(&m.path("sub")).unwrap_err();

    assert_eq!(why.errno, libc::EBUSY);
    assert_eq!(fs::read(m.path("sub/deep.txt")).unwrap(), b"mine");
}

#[test]
fn a_file_the_target_has_but_did_not_list_is_left() {
    let m = Mirror::new();
    m.target.put("/w/bare", Entry::dir());
    fs::create_dir(m.path("bare")).unwrap();
    for name in ["bare/new", "bare/gone"] {
        fs::write(m.path(name), "mine").unwrap();
    }
    m.target
        .untold
        .lock()
        .unwrap()
        .insert("/w/bare/gone".into(), libc::ENOENT);
    number(&m, "bare/new");

    let why = m.tree.ensure_directory(&m.path("bare")).unwrap_err();

    assert_eq!(why.errno, libc::EBUSY);
    assert_eq!(names(&m.path("bare")), ["gone", "new"]);
}

#[test]
fn a_file_of_which_nothing_is_told_keeps_no_directory_from_being_listed() {
    let m = Mirror::new();
    fs::write(m.path("a.txt"), "was").unwrap();
    for errno in [libc::EISDIR, libc::ENOENT] {
        let told = &m.target.untold;
        told.lock().unwrap().insert("/w/a.txt".into(), errno);
        m.tree.invalidate();
        m.tree.ensure_directory(&m.path("")).unwrap();
    }
    assert_eq!(fs::metadata(m.path("a.txt")).unwrap().len(), 5);
}

#[test]
fn a_directory_of_which_the_target_fails_to_tell_is_left() {
    for errno in [libc::EPIPE, libc::EIO, libc::ESTALE] {
        let m = Mirror::new();
        fs::create_dir(m.path("sub")).unwrap();
        fs::write(m.path("sub/deep.txt"), "mine").unwrap();
        let told = &m.target.untold;
        told.lock().unwrap().insert("/w/sub/deep.txt".into(), errno);

        let why = m.tree.ensure_directory(&m.path("sub")).unwrap_err();

        assert_eq!(why.errno, errno);
        assert_eq!(fs::read(m.path("sub/deep.txt")).unwrap(), b"mine");
    }
}

#[test]
fn a_file_the_target_fails_to_tell_of_is_told_by_another() {
    let m = Mirror::new();
    for name in ["a.txt", "empty"] {
        fs::write(m.path(name), "was").unwrap();
    }
    let told = &m.target.untold;
    told.lock().unwrap().insert("/w/a.txt".into(), libc::EIO);

    m.tree.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::metadata(m.path("a.txt")).unwrap().len(), 5);
}

#[test]
fn a_socket_the_target_has_too_is_left_as_it_is() {
    let m = Mirror::new();
    let mut entry = Entry::file(b"");
    entry.kind = "other";
    m.target.put("/w/sock", entry);
    let _held = std::os::unix::net::UnixListener::bind(m.path("sock")).unwrap();
    let ino = || fs::symlink_metadata(m.path("sock")).unwrap().ino();
    let was = ino();

    m.tree.ensure_directory(&m.path("")).unwrap();

    assert_eq!(ino(), was);
}

#[test]
fn a_mirror_that_is_forced_is_used_whatever_it_is() {
    let m = Mirror::new();
    fs::write(m.path("a.txt"), "mine").unwrap();
    number(&m, "a.txt");
    let tree = ShadowTree {
        is_forced: true,
        ..m.turn(false)
    };

    tree.check().unwrap();
    tree.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::metadata(m.path("a.txt")).unwrap().len(), 5);
}

#[test]
fn a_directory_is_listed_once_per_generation() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert_eq!(m.target.listed(), listed(&["/w"]));
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert_eq!(m.target.listed(), listed(&["/w", "/w"]));
}

#[test]
fn a_path_mirrors_the_directory_holding_it() {
    let m = Mirror::new();
    m.tree.ensure_path(&m.path("sub/deep.txt")).unwrap();
    assert_eq!(m.target.listed(), listed(&["/w", "/w/sub"]));
    assert_eq!(fs::metadata(m.path("sub/deep.txt")).unwrap().len(), 4);
}

#[test]
fn a_path_outside_the_workspace_is_left_alone() {
    let m = Mirror::new();
    let elsewhere = m.tmp.join("elsewhere");
    m.tree.ensure_directory(&elsewhere).unwrap();
    m.tree.ensure_content(&elsewhere.join("f")).unwrap();
    m.tree.note_write(&elsewhere.join("f"));
    assert!(m.target.listed().is_empty());
    assert_eq!(m.tree.flush_counted().unwrap(), 0);
}

#[test]
fn what_vanished_on_the_target_vanishes_here() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    m.target.tree.lock().unwrap().remove("/w/a.txt");
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert!(!m.path("a.txt").exists());
}

#[test]
fn a_kind_changed_on_the_target_is_changed_here() {
    for replacement in [Entry::file(b"now a file"), Entry::link("empty")] {
        let m = Mirror::new();
        m.tree.ensure_directory(&m.path("")).unwrap();
        m.tree.ensure_content(&m.path("sub/deep.txt")).unwrap();
        fs::write(m.path("sub/deep.txt"), b"pushed").unwrap();
        m.tree.note_write(&m.path("sub/deep.txt"));
        assert_eq!(m.tree.flush_counted().unwrap(), 1);
        m.target.put("/w/a.txt", Entry::dir());
        m.target.put("/w/sub", replacement.clone());
        m.target.put("/w/link", Entry::link("empty"));
        m.tree.invalidate();
        m.tree.ensure_directory(&m.path("")).unwrap();
        assert!(m.path("a.txt").is_dir());
        let new_sub = fs::symlink_metadata(m.path("sub")).unwrap();
        assert_eq!(new_sub.is_symlink(), replacement.kind == "link");
        assert!(!new_sub.is_dir());
        assert_eq!(fs::read_link(m.path("link")).unwrap(), Path::new("empty"));
        assert_eq!(m.tree.flush_counted().unwrap(), 0);
    }
}

#[test]
fn listings_preserve_local_paths_when_their_remote_entries_or_parents_change() {
    let m = Mirror::new();
    let kept = m.path("sub/local");
    fs::create_dir_all(&kept).unwrap();
    fs::write(kept.join("mine"), b"local").unwrap();
    let tree = ShadowTree::build(
        m.target.clone(),
        router(&m.root, vec![from_path(&kept)]),
        Root::open(&m.root).unwrap(),
        None,
    );
    tree.ensure_directory(&m.path("sub")).unwrap();
    m.target.put("/w/sub/local", Entry::link("elsewhere"));
    tree.invalidate();
    tree.ensure_directory(&m.path("sub")).unwrap();
    assert_eq!(fs::read(kept.join("mine")).unwrap(), b"local");

    m.target.put("/w/sub", Entry::link("elsewhere"));
    tree.invalidate();
    tree.ensure_content(&m.path("a.txt")).unwrap();
    let listed = m.target.listed();
    assert_eq!(
        tree.ensure_directory(&m.path("sub")).unwrap_err().errno,
        libc::EBUSY
    );
    assert_eq!(m.target.listed(), listed);
    assert_eq!(fs::read(kept.join("mine")).unwrap(), b"local");
    assert!(!m.path("sub/deep.txt").exists());

    m.target.tree.lock().unwrap().remove("/w/sub");
    tree.invalidate();
    tree.ensure_directory(&m.root).unwrap();
    assert_eq!(fs::read(kept.join("mine")).unwrap(), b"local");
    m.target.tree.lock().unwrap().remove("/w");
    tree.invalidate();
    assert_eq!(
        tree.ensure_directory(&m.root).unwrap_err().errno,
        libc::ENOENT
    );
    assert_eq!(fs::read(kept.join("mine")).unwrap(), b"local");
}

#[test]
fn a_link_that_became_a_file_does_not_truncate_what_it_led_to() {
    let m = Mirror::new();
    m.tree.ensure_content(&m.path("a.txt")).unwrap();
    m.target.put("/w/link", Entry::file(b"own"));
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert!(!fs::symlink_metadata(m.path("link")).unwrap().is_symlink());
    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"hello");
}

#[test]
fn a_directory_gone_on_the_target_is_dropped_here() {
    for missing in [libc::ENOENT, libc::ENOTDIR, libc::EACCES] {
        let m = Mirror::new();
        m.tree.ensure_directory(&m.path("sub")).unwrap();
        assert!(m.path("sub").is_dir());
        *m.target.on_list.lock().unwrap() = Some(Box::new(move |path| {
            (path == "/w/sub").then(|| Err(RemoteError::new(missing, "gone")))
        }));
        m.tree.invalidate();
        assert_eq!(
            m.tree.ensure_directory(&m.path("sub")).unwrap_err().errno,
            missing
        );
        assert!(!m.path("sub").exists(), "errno {missing}");
    }
}

#[test]
fn any_other_failure_to_list_is_raised() {
    let m = Mirror::new();
    *m.target.on_list.lock().unwrap() =
        Some(Box::new(|_| Some(Err(RemoteError::new(libc::EIO, "disk")))));
    let why = m.tree.ensure_directory(&m.path("")).unwrap_err();
    assert_eq!((why.errno, why.strerror.as_str()), (libc::EIO, "disk"));
}

#[test]
fn content_is_fetched_once() {
    let m = Mirror::new();
    let name = "f".repeat(240);
    let remote = format!("/w/{name}");
    m.target.put(
        &remote,
        Entry {
            mode: 0o100640,
            mtime_ns: 5_000_000_000,
            ..Entry::file(b"hello")
        },
    );
    m.tree.ensure_content(&m.path(&name)).unwrap();
    m.tree.ensure_content(&m.path(&name)).unwrap();
    assert_eq!(fs::read(m.path(&name)).unwrap(), b"hello");
    assert_eq!(m.target.read(), [remote]);
    let fetched = fs::metadata(m.path(&name)).unwrap();
    assert_eq!(mtime_ns(&fetched), 5_000_000_000);
    assert_eq!(fetched.permissions().mode() & 0o7777, 0o640);
    assert!(
        !names(&m.root)
            .iter()
            .any(|name| name.ends_with(FETCH_SUFFIX))
    );
}

#[test]
fn an_empty_file_needs_nothing_fetched() {
    let m = Mirror::new();
    m.tree.ensure_content(&m.path("empty")).unwrap();
    assert!(m.target.read().is_empty());
}

#[test]
fn a_link_is_followed_to_the_file_it_names() {
    let m = Mirror::new();
    m.tree.ensure_content(&m.path("link")).unwrap();
    assert_eq!(m.target.read(), listed(&["/w/a.txt"]));
    assert_eq!(fs::read(m.path("link")).unwrap(), b"hello");
}

#[test]
fn a_failed_fetch_leaves_the_placeholder_and_no_scratch() {
    let m = Mirror::new();
    *m.target.read_fails.lock().unwrap() = Some(RemoteError::new(libc::EIO, "torn"));
    let why = m.tree.ensure_content(&m.path("a.txt")).unwrap_err();
    assert_eq!(why.strerror, "torn");
    assert_eq!(names(&m.root), ["a.txt", "empty", "link", "sub"]);
    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"\0\0\0\0\0");
}

#[test]
fn a_local_write_is_pushed_on_flush() {
    let m = Mirror::new();
    m.tree.ensure_content(&m.path("a.txt")).unwrap();
    m.tree.note_write(&m.path("a.txt"));
    assert_eq!(m.tree.flush_counted().unwrap(), 0); // nothing changed yet
    fs::write(m.path("a.txt"), b"changed").unwrap();
    assert_eq!(m.tree.flush_counted().unwrap(), 1);
    assert_eq!(m.target.written(), written(&[("/w/a.txt", b"changed")]));
    assert_eq!(m.tree.flush_counted().unwrap(), 0);
}

#[test]
fn a_new_file_is_pushed_and_a_removed_one_is_not() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    fs::write(m.path("new.txt"), b"fresh").unwrap();
    m.tree.note_write(&m.path("new.txt"));
    m.tree.note_write(&m.path("never-made"));
    m.tree.note_write(&m.path("sub"));
    assert_eq!(m.tree.flush_counted().unwrap(), 1);
    assert_eq!(m.target.written(), written(&[("/w/new.txt", b"fresh")]));
}

#[cfg(target_os = "linux")]
#[test]
fn a_removal_can_retire_its_refused_write_only_after_the_target_accepts() {
    let m = Mirror::new();
    let (writer, remover) = turns(&m);
    let file = m.path("sub/deep.txt");
    let remote = "/w/sub/deep.txt";
    writer.ensure_content(&file).unwrap();
    writer.note_write(&file);
    fs::write(&file, b"pending").unwrap();
    m.target
        .write_fails
        .lock()
        .unwrap()
        .insert(remote.into(), RemoteError::errno(libc::EACCES));
    assert_eq!(writer.flush().unwrap_err().errno, libc::EACCES);

    let sibling = m.path("sub/deep.txt.bak");
    writer.note_write(&sibling);
    fs::write(sibling, b"keep").unwrap();
    // This turn must learn the alias from a cold parent listing before it knows which file to skip.
    m.target.put("/w/alias", Entry::link("sub"));
    let operand = || crate::meta! { "path" => from_path(&m.path("alias/deep.txt")) };
    let refused = remover.replay_mutation(Op::Rmdir, operand(), |request| {
        assert_eq!(request["path"], remote);
        assert_eq!(
            m.target.written(),
            written(&[("/w/sub/deep.txt.bak", b"keep")])
        );
        Err(RemoteError::errno(libc::ENOTDIR))
    });
    assert_eq!(refused.unwrap_err().errno, libc::ENOTDIR);
    assert_eq!(writer.flush().unwrap_err().errno, libc::EACCES);

    let parent = crate::meta! { "path" => from_path(&m.path("sub")) };
    assert_eq!(
        remover
            .replay_mutation(Op::Rmdir, parent, |_| panic!("dirty child must flush"))
            .unwrap_err()
            .errno,
        libc::EACCES
    );
    remover
        .replay_mutation(Op::Unlink, operand(), |request| {
            assert_eq!(request["path"], remote);
            m.target.tree.lock().unwrap().remove(remote).unwrap();
            Ok(Meta::new())
        })
        .unwrap();
    assert_eq!(writer.flush_counted().unwrap(), 0);
}

#[test]
fn a_renamed_placeholder_is_fetched_under_its_new_name() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    fs::rename(m.path("a.txt"), m.path("b.txt")).unwrap();
    m.tree.note_renamed(&m.path("a.txt"), &m.path("b.txt"));
    let moved = m.target.tree.lock().unwrap()["/w/a.txt"].clone();
    m.target.put("/w/b.txt", moved);
    m.tree.ensure_content(&m.path("b.txt")).unwrap();
    assert_eq!(fs::read(m.path("b.txt")).unwrap(), b"hello");
    assert_eq!(m.target.read(), listed(&["/w/b.txt"]));
}

#[test]
fn a_duplicated_placeholder_is_fetched_through_the_new_name() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    fs::hard_link(m.path("a.txt"), m.path("hard.txt")).unwrap();
    m.tree
        .note_linked(&m.path("a.txt"), &m.path("hard.txt"))
        .unwrap();
    m.tree
        .note_linked(&m.path("unknown"), &m.path("nothing"))
        .unwrap();
    let same = m.target.tree.lock().unwrap()["/w/a.txt"].clone();
    m.target.put("/w/hard.txt", same);
    m.tree.ensure_content(&m.path("hard.txt")).unwrap();
    assert_eq!(m.target.read(), listed(&["/w/hard.txt"]));
}

#[test]
fn a_record_matches_the_target_by_kind_size_and_time() {
    let record = FileRecord::new("file", 0o100644, 5, 9);
    for (kind, size, mtime_ns, matches) in [
        ("file", 5, 9, true),
        ("file", 6, 9, false),
        ("file", 5, 8, false),
        ("link", 5, 9, false),
    ] {
        let entry = Listed {
            name: "x".into(),
            kind: kind.into(),
            mode: 0,
            size,
            mtime_ns,
            target: String::new(),
        };
        assert_eq!(record.matches_remote(&entry), matches);
    }
}

#[test]
fn a_file_written_while_its_directory_is_listed_waits_for_the_next_flush() {
    let m = Mirror::new();
    m.tree.ensure_content(&m.path("a.txt")).unwrap();
    m.tree.note_write(&m.path("a.txt"));
    m.tree.note_write(&m.path("late.txt"));
    let (a, late) = (m.path("a.txt"), m.path("late.txt"));
    // Another turn's writes, landing between the flush and the listing it was for.
    *m.target.on_list.lock().unwrap() = Some(Box::new(move |_| {
        fs::write(&a, b"edited").unwrap();
        fs::write(&late, b"late").unwrap();
        None
    }));
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"edited");
    assert_eq!(fs::read(m.path("late.txt")).unwrap(), b"late");
    assert_eq!(m.tree.flush_counted().unwrap(), 2);
    assert_eq!(
        m.target.written(),
        written(&[("/w/a.txt", b"edited"), ("/w/late.txt", b"late")])
    );
}

#[test]
fn a_placeholder_written_over_is_not_fetched_over() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    m.tree.note_write(&m.path("a.txt"));
    fs::write(m.path("a.txt"), b"new").unwrap(); // opened to truncate, so not fetched

    m.tree.ensure_content(&m.path("a.txt")).unwrap();

    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"new");
    assert!(m.target.read().is_empty());
}

#[test]
fn a_write_landing_while_its_file_is_pushed_is_pushed_too() {
    let m = Mirror::new();
    m.tree.ensure_directory(&m.path("")).unwrap();
    m.tree.note_write(&m.path("new.txt"));
    fs::write(m.path("new.txt"), b"half").unwrap();
    let racing = Mutex::new(vec![b"half and the rest".to_vec()]);
    let new = m.path("new.txt");
    *m.target.on_write.lock().unwrap() = Some(Box::new(move |_| {
        if let Some(rest) = racing.lock().unwrap().pop() {
            // A different size, so seen whatever the clock's resolution.
            fs::write(&new, rest).unwrap();
        }
    }));
    assert_eq!(m.tree.flush_counted().unwrap(), 1);
    assert_eq!(m.tree.flush_counted().unwrap(), 1);
    assert_eq!(
        m.target.written(),
        written(&[("/w/new.txt", b"half and the rest")])
    );
}

/// A listing of `entries`, as the target's anchor answers one.
fn listing(entries: Value) -> Option<Result<Meta, RemoteError>> {
    Some(Ok(json!({ "entries": entries })
        .as_object()
        .unwrap()
        .clone()))
}

#[test]
fn a_listing_naming_anything_but_entries_of_its_own_is_refused_before_anything_changes() {
    let m = Mirror::new();
    let outside = m.tmp.join("outside");
    fs::create_dir(&outside).unwrap();
    fs::write(outside.join("kept"), b"kept").unwrap();
    let absolute = outside.join("kept").to_str().unwrap().to_owned();
    for bad in [
        "",
        ".",
        "..",
        "../outside/kept",
        "sub/x",
        absolute.as_str(),
        "x\0y",
    ] {
        let named = bad.to_owned();
        *m.target.on_list.lock().unwrap() = Some(Box::new(move |_| {
            listing(json!([
                {"name": "first", "kind": "file", "mode": 0o100644, "size": 1, "mtime_ns": 0},
                {"name": named, "kind": "dir", "mode": 0o40755, "size": 0, "mtime_ns": 0},
            ]))
        }));
        m.tree.invalidate();
        let why = m.tree.ensure_directory(&m.path("")).unwrap_err();
        assert_eq!(why.errno, libc::EPROTO, "{bad:?}");
        assert!(!m.path("first").exists(), "{bad:?}");
    }
    assert_eq!(names(&outside), ["kept"]);
    assert_eq!(fs::read(outside.join("kept")).unwrap(), b"kept");
}

#[test]
fn nothing_is_done_through_a_link_out_of_the_mirror_and_a_link_within_it_is_gone_through() {
    let m = Mirror::new();
    let outside = m.tmp.join("outside");
    fs::create_dir_all(outside.join("nested")).unwrap();
    fs::write(outside.join("nested/marker"), b"marker").unwrap();
    fs::write(outside.join("notes"), b"notes").unwrap();
    m.target.put("/w/up", Entry::link(".."));
    m.target
        .put("/w/abs", Entry::link(outside.to_str().unwrap()));
    m.target.put("/w/in", Entry::link("sub"));
    m.tree.ensure_directory(&m.path("")).unwrap();

    // Going through either link is refused, as the call it stands for would be, before the
    // target is asked anything; the link itself is the mirror's like any entry.
    for refused in [
        m.tree.ensure_directory(&m.path("abs")),
        m.tree.ensure_path(&m.path("abs/notes")).map(drop),
        m.tree.ensure_content(&m.path("abs/notes")),
        m.tree.ensure_inside(&m.path("abs"), false).map(drop),
        m.tree
            .ensure_path(&m.path("up/outside/nested/marker"))
            .map(drop),
    ] {
        assert_eq!(refused.unwrap_err().errno, libc::EXDEV);
    }
    m.tree.ensure_path(&m.path("abs")).unwrap();
    assert!(m.tree.is_link(&m.path("abs")).unwrap());
    assert!(m.tree.make_directory(&m.path("up/made")).is_err());

    assert_eq!(names(&outside), ["nested", "notes"]);
    assert_eq!(fs::read(outside.join("nested/marker")).unwrap(), b"marker");
    assert_eq!(fs::read(outside.join("notes")).unwrap(), b"notes");
    assert!(!m.tmp.join("made").exists());
    assert_eq!(m.target.listed(), listed(&["/w"]));
    assert!(m.target.read().is_empty() && m.target.written().is_empty());
    m.tree.ensure_content(&m.path("in/deep.txt")).unwrap();
    assert_eq!(fs::read(m.path("sub/deep.txt")).unwrap(), b"deep");
}

#[test]
fn a_changed_cached_directory_is_refused_and_dirty_content_can_be_retried() {
    let m = Mirror::new();
    let outside = m.tmp.join("outside");
    fs::create_dir(&outside).unwrap();
    m.tree.ensure_directory(&m.path("sub")).unwrap();
    let listed = m.target.listed();
    m.tree.note_write(&m.path("sub/deep.txt"));
    fs::rename(m.path("sub"), m.path("held")).unwrap();
    std::os::unix::fs::symlink(&outside, m.path("sub")).unwrap();
    assert_eq!(
        m.tree.ensure_directory(&m.path("sub")).unwrap_err().errno,
        libc::EXDEV
    );
    assert_eq!(m.tree.flush_counted().unwrap_err().errno, libc::EXDEV);
    assert_eq!(m.target.listed(), listed);
    assert!(m.target.written().is_empty());
    fs::remove_file(m.path("sub")).unwrap();
    fs::rename(m.path("held"), m.path("sub")).unwrap();
    fs::write(m.path("sub/deep.txt"), b"retained").unwrap();
    assert_eq!(m.tree.flush_counted().unwrap(), 1);
    assert_eq!(
        m.target.written(),
        written(&[("/w/sub/deep.txt", b"retained")])
    );
}

#[test]
fn a_link_climbing_out_of_a_directory_another_link_reached_lands_where_the_kernel_lands() {
    let m = Mirror::new();
    m.target.put("/w/sub/inner", Entry::dir());
    m.target.put("/w/k", Entry::link("sub/inner"));
    m.target.put("/w/j", Entry::link("k/.."));
    m.target.put("/w/sub/x.txt", Entry::file(b"right"));

    m.tree.ensure_content(&m.path("j/x.txt")).unwrap();

    assert_eq!(fs::read(m.path("sub/x.txt")).unwrap(), b"right");
    assert_eq!(m.target.read(), ["/w/sub/x.txt"]);
    assert_eq!(names(&m.root), ["a.txt", "empty", "j", "k", "link", "sub"]);
}

// ---------------------------------------------------------- turns sharing one mirror

fn turns(m: &Mirror) -> (ShadowTree, ShadowTree) {
    (m.turn(true), m.turn(true))
}

#[test]
fn a_file_another_turn_has_not_pushed_yet_is_pushed_not_swept() {
    let m = Mirror::new();
    let (one, other) = turns(&m);
    one.ensure_directory(&m.path("")).unwrap();
    one.note_write(&m.path("made.txt"));
    fs::write(m.path("made.txt"), b"MARK").unwrap();

    other.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::read(m.path("made.txt")).unwrap(), b"MARK");
    assert_eq!(m.target.written(), written(&[("/w/made.txt", b"MARK")]));
    assert_eq!(one.flush_counted().unwrap(), 0);
}

#[test]
fn a_file_another_turn_pushed_is_not_made_a_placeholder_again() {
    let m = Mirror::new();
    let (one, other) = turns(&m);
    one.ensure_directory(&m.path("")).unwrap();
    one.note_write(&m.path("made.txt"));
    fs::write(m.path("made.txt"), b"MARK").unwrap();
    assert_eq!(one.flush_counted().unwrap(), 1);

    other.ensure_directory(&m.path("")).unwrap();

    assert_eq!(fs::read(m.path("made.txt")).unwrap(), b"MARK");
    assert_eq!(
        (one.flush_counted().unwrap(), other.flush_counted().unwrap()),
        (0, 0)
    );
    assert_eq!(m.target.tree.lock().unwrap()["/w/made.txt"].body, b"MARK");
}

#[test]
fn what_one_turn_fetched_another_reads_as_it_is() {
    let m = Mirror::new();
    let (one, other) = turns(&m);
    one.ensure_content(&m.path("a.txt")).unwrap();

    other.ensure_directory(&m.path("")).unwrap();
    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"hello");
    other.ensure_content(&m.path("a.txt")).unwrap();

    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"hello");
    assert_eq!(m.target.read(), listed(&["/w/a.txt"]));
}

#[test]
fn a_rename_one_turn_makes_is_known_to_the_others() {
    let m = Mirror::new();
    let (one, other) = turns(&m);
    one.ensure_directory(&m.path("")).unwrap();
    other.ensure_directory(&m.path("")).unwrap();
    let moved = m.target.tree.lock().unwrap().remove("/w/a.txt").unwrap();
    m.target.put("/w/b.txt", moved);
    fs::rename(m.path("a.txt"), m.path("b.txt")).unwrap();
    one.note_renamed(&m.path("a.txt"), &m.path("b.txt"));

    other.ensure_content(&m.path("b.txt")).unwrap();

    assert_eq!(fs::read(m.path("b.txt")).unwrap(), b"hello");
}

#[test]
fn a_turn_alone_in_a_mirror_knows_nothing_of_turns_gone() {
    let m = Mirror::new();
    let (one, other) = turns(&m);
    one.ensure_content(&m.path("a.txt")).unwrap();
    one.close();
    other.close();
    // Changed while nobody worked in it, keeping the size and time it had.
    fs::write(m.path("a.txt"), b"\0\0\0\0\0").unwrap();
    set_mtime(&m.path("a.txt"), 5_000_000_000);

    m.turn(true).ensure_content(&m.path("a.txt")).unwrap();

    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"hello");
}

#[test]
fn a_mirror_that_cannot_be_shared_is_kept_alone() {
    let m = Mirror::new();
    fs::write(m.tmp.join("blocked"), b"not a directory").unwrap();
    let entry = registry::registry_entry(&m.tmp.join("blocked"), &m.root);
    let tree = ShadowTree::build(
        m.target.clone(),
        router(&m.root, vec![]),
        Root::open(&m.root).unwrap(),
        Some((&entry, &m.root)),
    );
    assert!(tree.lock().ledger.is_none());
    tree.ensure_content(&m.path("a.txt")).unwrap();
    assert_eq!(fs::read(m.path("a.txt")).unwrap(), b"hello");
    tree.close();
}

#[test]
fn a_journal_entry_is_replayed_as_python_reads_it() {
    let m = Mirror::new();
    let mut s = m.tree.lock();
    replay(&mut s, json!(["file", "/m/a", "file", 33188, 5, 9]));
    replay(&mut s, json!(["dirty", "/m/a"]));
    replay(&mut s, json!(["dirty", "/m/d/x"]));
    replay(&mut s, json!(["rename", "/m/d", "/m/e"]));
    replay(&mut s, json!(["rename", "/m/d"]));
    replay(&mut s, json!(["file", "/m/bad", "file"]));
    replay(&mut s, json!(7));
    assert_eq!(s.files["/m/a"], FileRecord::new("file", 33188, 5, 9));
    assert!(!s.files.contains_key("/m/bad"));
    assert_eq!(
        s.dirty.iter().cloned().collect::<Vec<_>>(),
        ["/m/a", "/m/e/x"]
    );
    replay(&mut s, json!(["forget", "/m"]));
    assert!(s.files.is_empty() && s.dirty.is_empty());
}

#[test]
fn paths_are_spelled_as_pythons_os_path() {
    assert_eq!(normpath("/a//b/./c/../d/"), "/a/b/d");
    assert_eq!(normpath("/../a"), "/a");
    assert_eq!(normpath("a/../../b"), "../b");
    assert_eq!(normpath("//a"), "//a");
    assert_eq!(normpath("///a"), "/a");
    assert_eq!(join("/a", "b"), "/a/b");
    assert_eq!(join("/a/", "/b"), "/b");
    assert!(covers("/a", "/a") && covers("/a", "/a/b") && covers("/a/", "/a/b"));
    assert!(!covers("/a", "/ab"));
}

#[test]
fn a_rename_spelled_with_a_trailing_slash_keeps_the_separator() {
    let m = Mirror::new();
    let mut s = m.tree.lock();
    s.dirty.insert("/m/d/\u{e9}".into());
    s.dirty.insert("/m/d".into());
    relocate(&mut s, "/m/d//", "/m/e");
    assert_eq!(
        s.dirty.iter().cloned().collect::<Vec<_>>(),
        ["/m/e", "/m/e/\u{e9}"]
    );
}

#[test]
fn a_read_only_placeholder_is_made_again_when_the_target_changes_it() {
    let m = Mirror::new();
    m.target.put(
        "/w/ro",
        Entry {
            mode: 0o100444,
            ..Entry::file(b"one")
        },
    );
    m.tree.ensure_directory(&m.path("")).unwrap();
    m.target.put(
        "/w/ro",
        Entry {
            mode: 0o100444,
            ..Entry::file(b"three")
        },
    );
    m.tree.invalidate();
    m.tree.ensure_directory(&m.path("")).unwrap();
    assert_eq!(fs::metadata(m.path("ro")).unwrap().len(), 5);
}

// ------------------------------------------------------------------- the mirror's root

/// The registry for a test's directory. Each test names its directory canonically, as
/// `run.rs` makes a mirror's root: the root is reached with no link on the way, and a
/// temporary directory may be reached through one (macOS's `/var`).
fn registry_in(tmp: &Path) -> PathBuf {
    tmp.join("shadows")
}

#[test]
fn the_registry_is_written_as_python_writes_it() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    registry::prepare_in(&registry_in(tmp), &tmp.join("m"), false, "ssh://ä").unwrap();
    let records: Vec<_> = fs::read_dir(registry_in(tmp)).unwrap().collect();
    assert_eq!(records.len(), 1);
    let blob = fs::read(records[0].as_ref().unwrap().path()).unwrap();
    assert_eq!(
        String::from_utf8(blob).unwrap(),
        format!(
            "{{\"shadow\": \"{}\", \"target\": \"ssh://\\u00e4\"}}",
            tmp.join("m").display()
        )
    );
}

#[test]
fn a_new_root_is_made() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    registry::prepare_in(&registry_in(tmp), &tmp.join("a/b"), false, "ssh://a").unwrap();
    assert!(tmp.join("a/b").is_dir());
}

#[test]
fn an_empty_directory_is_taken() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    fs::create_dir(tmp.join("m")).unwrap();
    registry::prepare_in(&registry_in(tmp), &tmp.join("m"), false, "ssh://a").unwrap();
}

#[test]
fn a_directory_of_somebody_elses_files_is_refused() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    fs::create_dir(tmp.join("m")).unwrap();
    fs::write(tmp.join("m/precious"), b"x").unwrap();
    let why =
        registry::prepare_in(&registry_in(tmp), &tmp.join("m"), false, "ssh://a").unwrap_err();
    assert_eq!(why.kind(), io::ErrorKind::AlreadyExists);
    assert!(why.to_string().contains("not a Humanize mirror"));
    registry::prepare_in(&registry_in(tmp), &tmp.join("m"), true, "ssh://a").unwrap();
}

#[test]
fn a_mirror_is_reused_for_its_own_target_only() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    let (registry, root) = (registry_in(tmp), tmp.join("m"));
    registry::prepare_in(&registry, &root, false, "ssh://a").unwrap();
    fs::write(root.join("f"), b"mirrored").unwrap();
    registry::prepare_in(&registry, &root, false, "ssh://a").unwrap();
    let why = registry::prepare_in(&registry, &root, false, "ssh://b").unwrap_err();
    assert_eq!(why.kind(), io::ErrorKind::AlreadyExists);
    assert!(why.to_string().contains("mirrors ssh://a, not ssh://b"));
    registry::prepare_in(&registry, &root, true, "ssh://b").unwrap();
    registry::prepare_in(&registry, &root, false, "ssh://b").unwrap();
}

#[test]
fn a_record_python_wrote_is_read() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    let root = tmp.join("m");
    fs::create_dir(&root).unwrap();
    fs::write(root.join("f"), b"mirrored").unwrap();
    let entry = registry::registry_entry(&registry_in(tmp), &root);
    fs::create_dir_all(registry_in(tmp)).unwrap();
    fs::write(
        &entry,
        b"{\"shadow\": \"m\", \"target\": \"ssh://\\u00e4\"}",
    )
    .unwrap();
    registry::prepare_in(&registry_in(tmp), &root, false, "ssh://ä").unwrap();
}

#[test]
fn turns_starting_in_one_mirror_at_once_are_none_refused() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = dir.path().canonicalize().unwrap();
    let root = tmp.join("m");
    registry::prepare_in(&registry_in(&tmp), &root, false, "ssh://a").unwrap();
    fs::write(root.join("kept.txt"), b"what the target has").unwrap();
    let together = Arc::new(std::sync::Barrier::new(3));
    let workers: Vec<_> = (0..3)
        .map(|_| {
            let (tmp, root, together) = (tmp.clone(), root.clone(), together.clone());
            std::thread::spawn(move || {
                together.wait();
                (0..20)
                    .filter(|_| {
                        registry::prepare_in(&registry_in(&tmp), &root, false, "ssh://a").is_err()
                    })
                    .count()
            })
        })
        .collect();
    let refused: usize = workers.into_iter().map(|one| one.join().unwrap()).sum();
    assert_eq!(refused, 0);
    // The record alone: no half-written copy is left beside it. (A `.nfs*` file is not one:
    // NFS keeps a file renamed over while another thread still has it open under that name
    // until it is closed.)
    let names: Vec<String> = fs::read_dir(registry_in(&tmp))
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|name| !name.starts_with(".nfs"))
        .collect();
    assert_eq!(names.len(), 1, "{names:?}");
    assert!(names[0].ends_with(".json"), "{names:?}");
}

#[test]
fn a_file_is_no_root() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    fs::write(tmp.join("f"), b"x").unwrap();
    let why = registry::prepare_in(&registry_in(tmp), &tmp.join("f"), false, "").unwrap_err();
    assert_eq!(why.kind(), io::ErrorKind::NotADirectory);
    assert!(why.to_string().starts_with(UNMIRRORED));
}

#[test]
fn a_root_that_cannot_be_made_is_said_so() {
    let dir = tempfile::tempdir().unwrap();
    let tmp = &dir.path().canonicalize().unwrap();
    fs::write(tmp.join("f"), b"x").unwrap();
    let why = registry::prepare_in(&registry_in(tmp), &tmp.join("f/m"), false, "").unwrap_err();
    assert!(
        why.to_string()
            .starts_with(&format!("{UNMIRRORED} {}: ", tmp.join("f/m").display())),
        "{why}"
    );
}
