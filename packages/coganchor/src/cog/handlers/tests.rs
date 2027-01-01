use std::cell::RefCell;
use std::collections::HashMap;
use std::path::PathBuf;

use super::*;

/// The tracee's strings and bytes, by address; its working directory is `/m/cwd`.
#[derive(Default)]
struct Fake {
    strings: HashMap<u64, String>,
    bytes: RefCell<HashMap<u64, Vec<u8>>>,
    gone: bool,
}

impl Memory for Fake {
    fn read_cstring(&self, addr: u64) -> io::Result<OsString> {
        if self.gone {
            return Err(io::Error::from_raw_os_error(libc::ESRCH));
        }
        if let Some(s) = self.strings.get(&addr) {
            return Ok(s.into());
        }
        let held = self.bytes.borrow();
        let blob = held
            .get(&addr)
            .ok_or(io::Error::from_raw_os_error(libc::EFAULT))?;
        let end = blob.iter().position(|b| *b == 0).unwrap_or(blob.len());
        Ok(OsString::from(
            String::from_utf8(blob[..end].to_vec()).unwrap(),
        ))
    }
    fn read_mem(&self, addr: u64, len: usize) -> io::Result<Vec<u8>> {
        let held = self.bytes.borrow();
        let blob = held
            .get(&addr)
            .ok_or(io::Error::from_raw_os_error(libc::EFAULT))?;
        Ok(blob[..len.min(blob.len())].to_vec())
    }
    fn write_mem(&self, addr: u64, data: &[u8]) -> io::Result<()> {
        self.bytes.borrow_mut().insert(addr, data.to_vec());
        Ok(())
    }
    fn resolve_magic(&self, path: &str) -> io::Result<String> {
        if path.starts_with("/proc/self/fd/9") {
            return Err(io::Error::from_raw_os_error(libc::EBADF));
        }
        Ok(path.to_owned())
    }
    fn cwd(&self) -> io::Result<String> {
        Ok("/m/cwd".into())
    }
    fn fd_path(&self, fd: i32) -> io::Result<String> {
        Ok(format!("/m/fd{fd}"))
    }
}

/// Everything under `/m` is the target's `/v`; records every call, failing those in
/// `fails`.
#[derive(Default)]
struct World {
    calls: RefCell<Vec<(String, String)>>,
    fails: HashMap<&'static str, i32>,
    readonly: bool,
    links: Vec<&'static str>,
    /// Whether no directory can be made.
    full: bool,
    kept_in_mirror: Option<PathBuf>,
    settles: bool,
    redirects: Vec<(String, String)>,
    maps: Vec<(String, String)>,
    net: Option<SocketAddr>,
}

impl World {
    fn note(&self, what: &str, detail: impl Into<String>) {
        self.calls.borrow_mut().push((what.into(), detail.into()));
    }
    fn named(&self) -> Vec<String> {
        self.calls.borrow().iter().map(|(n, _)| n.clone()).collect()
    }
    fn remote_calls(&self) -> Vec<(String, String)> {
        self.calls
            .borrow()
            .iter()
            .filter(|(n, _)| n.starts_with("rpc:"))
            .cloned()
            .collect()
    }
    fn shadow(&self, what: &str, path: &str) -> Result<(), RemoteError> {
        self.note(what, path);
        Ok(())
    }
}

impl Session for World {
    fn path_call(&self, name: &str) -> Option<&'static PathCall> {
        crate::cog::pathcalls::find(name)
    }
    fn settles(&self) -> bool {
        self.settles || !self.redirects.is_empty() || !self.maps.is_empty()
    }
    fn canonical(&self, path: &str) -> String {
        match path.strip_prefix("/M/") {
            Some(rest) => format!("/m/{rest}"),
            None => path.to_owned(),
        }
    }
    fn swap(&self, path: &str) -> Option<(String, bool)> {
        let found = |held: &[(String, String)]| {
            held.iter()
                .find(|(from, _)| from == path)
                .map(|(_, to)| to.clone())
        };
        found(&self.redirects)
            .map(|to| (to, true))
            .or_else(|| found(&self.maps).map(|to| (to, false)))
    }
    fn remote(&self, path: &str) -> Option<String> {
        if path == "/m" || path.starts_with("/m/") {
            Some(format!("/v{}", &path[2..]))
        } else {
            None
        }
    }
    fn may_copy(&self, at: &str, _held: &[std::os::fd::BorrowedFd<'_>], _write: bool) -> bool {
        self.remote(at).is_none()
            && self
                .kept_in_mirror
                .as_ref()
                .is_none_or(|kept| !std::path::Path::new(at).starts_with(kept))
    }
    fn make_parents(&self, path: &str) -> bool {
        self.note("parents", path);
        !self.full
    }
    fn writes(&self) -> bool {
        !self.readonly
    }
    fn ensure_path(&self, path: &str) -> Result<String, RemoteError> {
        self.shadow("ensure_path", path).map(|()| path.to_owned())
    }
    fn ensure_directory(&self, path: &str) -> Result<(), RemoteError> {
        self.shadow("ensure_directory", path)
    }
    fn ensure_content(&self, path: &str) -> Result<(), RemoteError> {
        self.shadow("ensure_content", path)
    }
    fn ensure_inside(&self, path: &str, _: bool) -> Result<String, RemoteError> {
        self.shadow("ensure_inside", path).map(|()| path.to_owned())
    }
    fn is_link(&self, path: &str) -> Result<bool, RemoteError> {
        Ok(self.links.contains(&path))
    }
    fn note_write(&self, path: &str) {
        self.note("note_write", path);
    }
    fn note_renamed(&self, from: &str, to: &str) {
        self.note("note_renamed", format!("{from}>{to}"));
    }
    fn replay_mutation(&self, op: Op, request: Meta) -> Result<Meta, RemoteError> {
        self.note("flush", "");
        let request = crate::cog::shadow::mutation_paths(op, request, |local, _| {
            self.remote(local)
                .ok_or_else(|| RemoteError::errno(libc::EXDEV))
        })?;
        let said = serde_json::to_string(&request).unwrap();
        self.note(&format!("rpc:{}", op.as_str()), said);
        match self.fails.get(op.as_str()) {
            Some(errno) => Err(RemoteError::errno(*errno)),
            None => Ok(Meta::new()),
        }
    }
    fn redirect(&self, dest: SocketAddr) -> Option<io::Result<Option<SocketAddr>>> {
        self.net.map(|to| {
            Ok(if dest.ip().is_loopback() {
                None
            } else {
                Some(to)
            })
        })
    }
    fn now_ns(&self) -> i64 {
        42
    }
}

const FDCWD: u64 = AT_FDCWD as i64 as u64;
const SP: u64 = 0x7fff_0000;

fn stopped(name: &'static str, given: &[u64]) -> Call {
    let mut args = [0; 6];
    args[..given.len()].copy_from_slice(given);
    Call::new(name, args, SP)
}

fn fake(strings: &[(u64, &str)]) -> Fake {
    Fake {
        strings: strings.iter().map(|(a, s)| (*a, (*s).to_owned())).collect(),
        ..Fake::default()
    }
}

fn dispatch(memory: &Fake, world: &World, call: &mut Call) -> Outcome {
    Dispatcher::new().dispatch(memory, world, call)
}

fn verdict(memory: &Fake, world: &World, mut call: Call) -> Verdict {
    match dispatch(memory, world, &mut call) {
        Outcome::Verdict(verdict) => verdict,
        other => panic!("not a verdict: {other:?}"),
    }
}

const ALLOW: Verdict = Verdict::Allow;

#[test]
fn the_three_answers() {
    assert_eq!(Verdict::fails(libc::EEXIST), Verdict::Fail(libc::EEXIST));
    assert_eq!(Verdict::fails(0), Verdict::Fail(libc::EIO));
}

#[test]
fn a_syscall_nothing_handles_is_allowed() {
    let world = World::default();
    assert_eq!(verdict(&fake(&[]), &world, stopped("getpid", &[])), ALLOW);
    assert!(world.named().is_empty());
}

#[test]
fn a_directory_made_in_the_workspace_is_made_on_the_target_first() {
    let world = World::default();
    let call = stopped("mkdirat", &[FDCWD, 1, 0o40755]);
    assert_eq!(verdict(&fake(&[(1, "/m/new")]), &world, call), ALLOW);
    assert_eq!(
        world.remote_calls(),
        [(
            "rpc:mkdir".into(),
            r#"{"path":"/v/new","mode":493,"parents":false}"#.into()
        )]
    );
    assert!(world.named().contains(&"ensure_path".into()));
    // Replayed after a flush, so pushed edits land before the change.
    let named = world.named();
    let flush = named.iter().position(|n| n == "flush").unwrap();
    assert!(flush < named.iter().position(|n| n == "rpc:mkdir").unwrap());
}

#[test]
fn the_targets_error_is_the_syscalls() {
    let world = World {
        fails: HashMap::from([("mkdir", libc::EEXIST)]),
        ..World::default()
    };
    let call = stopped("mkdirat", &[FDCWD, 1, 0o755]);
    assert_eq!(
        verdict(&fake(&[(1, "/m/there")]), &world, call),
        Verdict::Fail(libc::EEXIST)
    );
}

#[test]
fn a_relative_path_is_read_against_the_working_directory() {
    let world = World::default();
    verdict(
        &fake(&[(1, "sub/../d")]),
        &world,
        stopped("mkdirat", &[FDCWD, 1, 0o700]),
    );
    assert_eq!(
        world.remote_calls()[0].1,
        r#"{"path":"/v/cwd/d","mode":448,"parents":false}"#
    );
}

#[test]
fn a_parent_step_out_of_the_workspace_routes_to_the_local_machine() {
    let world = World::default();
    let call = stopped("mkdirat", &[FDCWD, 1, 0o700]);
    assert_eq!(verdict(&fake(&[(1, "../../outside")]), &world, call), ALLOW);
    assert!(world.named().is_empty());
}

#[test]
fn a_relative_path_is_read_against_its_descriptor() {
    let world = World::default();
    verdict(
        &fake(&[(1, "d")]),
        &world,
        stopped("mkdirat", &[5, 1, 0o700]),
    );
    assert!(world.remote_calls()[0].1.contains("/v/fd5/d"));
}

#[test]
fn a_path_outside_the_workspace_runs_here() {
    let world = World::default();
    let memory = fake(&[(1, "/tmp/x")]);
    assert_eq!(
        verdict(&memory, &world, stopped("mkdirat", &[FDCWD, 1, 0o755])),
        ALLOW
    );
    assert_eq!(
        verdict(&memory, &world, stopped("unlinkat", &[FDCWD, 1, 0])),
        ALLOW
    );
    assert!(world.remote_calls().is_empty());
}

#[test]
fn a_removal_replays_the_requested_operation_on_the_target() {
    for (flags, removes) in [(0, "rpc:unlink"), (AT_REMOVEDIR, "rpc:rmdir")] {
        let world = World::default();
        let call = stopped("unlinkat", &[FDCWD, 1, flags]);
        assert_eq!(verdict(&fake(&[(1, "/m/gone")]), &world, call), ALLOW);
        assert_eq!(
            world.remote_calls(),
            [(removes.into(), r#"{"path":"/v/gone"}"#.into())]
        );
    }
}

#[test]
fn a_refused_removal_returns_the_targets_errno() {
    let world = World {
        fails: HashMap::from([("unlink", libc::EACCES)]),
        ..World::default()
    };
    let call = stopped("unlinkat", &[FDCWD, 1, 0]);
    assert_eq!(
        verdict(&fake(&[(1, "/m/kept")]), &world, call),
        Verdict::Fail(libc::EACCES)
    );
}

#[test]
fn an_open_makes_the_mirror_tell_the_truth_first() {
    let o_directory = ARCH.o_directory as u64;
    let cases: &[(u64, &[&str])] = &[
        (0, &["ensure_path", "ensure_inside", "ensure_content"]),
        (libc::O_NOFOLLOW as u64, &["ensure_path", "ensure_content"]),
        (
            O_WRONLY | O_CREAT,
            &[
                "ensure_path",
                "ensure_inside",
                "ensure_content",
                "note_write",
            ],
        ),
        (
            O_WRONLY | O_TRUNC,
            &["ensure_path", "ensure_inside", "note_write"],
        ),
        (
            o_directory,
            &["ensure_path", "ensure_inside", "ensure_directory"],
        ),
    ];
    for &(flags, asked) in cases {
        let world = World::default();
        let call = stopped("openat", &[FDCWD, 1, flags]);
        assert_eq!(verdict(&fake(&[(1, "/m/f")]), &world, call), ALLOW);
        assert_eq!(world.named(), asked, "flags {flags:o}");
    }
}

#[test]
fn an_openat2_reads_its_flags_from_open_how() {
    let world = World::default();
    let memory = fake(&[(1, "/m/f")]);
    let mut how = (O_WRONLY | O_TRUNC).to_le_bytes().to_vec();
    how.extend_from_slice(&[0; 16]);
    memory.bytes.borrow_mut().insert(0x900, how);
    let call = stopped("openat2", &[FDCWD, 1, 0x900, 24]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert_eq!(
        world.named(),
        ["ensure_path", "ensure_inside", "note_write"]
    );
}

/// Every call that changes the workspace: the paths at 1 and 2.
fn changes() -> Vec<Call> {
    vec![
        stopped("mkdirat", &[FDCWD, 1, 0o755]),
        stopped("unlinkat", &[FDCWD, 1, 0]),
        stopped("unlinkat", &[FDCWD, 1, AT_REMOVEDIR]),
        stopped("renameat2", &[FDCWD, 1, FDCWD, 2, 0]),
        stopped(
            "linkat",
            &[FDCWD, 1, FDCWD, 2, libc::AT_SYMLINK_FOLLOW as u64],
        ),
        stopped("symlinkat", &[1, FDCWD, 2]),
        stopped("fchmodat", &[FDCWD, 1, 0o600]),
        stopped("utimensat", &[FDCWD, 1, 0, 0]),
        stopped("truncate", &[1, 0]),
        stopped("mknodat", &[FDCWD, 1, 0o100644, 0]),
    ]
}

#[test]
fn a_workspace_the_agent_may_not_write_is_never_changed_on_the_target() {
    for call in changes().into_iter().chain([
        stopped("utimensat", &[FDCWD, 1, 0, AT_SYMLINK_NOFOLLOW]),
        stopped("fchmodat2", &[FDCWD, 1, 0o600, AT_SYMLINK_NOFOLLOW]),
    ]) {
        let name = call.name;
        let world = World {
            readonly: true,
            links: vec!["/m/a"],
            ..World::default()
        };
        let memory = fake(&[(1, "/m/a"), (2, "/m/b")]);
        assert_eq!(
            verdict(&memory, &world, call),
            Verdict::Fail(libc::EACCES),
            "{name}"
        );
        assert!(world.remote_calls().is_empty(), "{name}");
        assert!(!world.named().contains(&"note_write".into()), "{name}");
    }
}

#[test]
fn a_workspace_the_agent_may_write_is_changed_as_ever() {
    for call in changes() {
        let name = call.name;
        let world = World::default();
        let memory = fake(&[(1, "/m/a"), (2, "/m/b")]);
        assert_eq!(verdict(&memory, &world, call), ALLOW, "{name}");
        assert!(
            !world.remote_calls().is_empty() || world.named().contains(&"note_write".into()),
            "{name}"
        );
    }
}

#[test]
fn a_workspace_the_agent_may_not_write_is_still_read() {
    let world = World {
        readonly: true,
        ..World::default()
    };
    let memory = fake(&[(1, "/m/f")]);
    assert_eq!(
        verdict(&memory, &world, stopped("openat", &[FDCWD, 1, 0])),
        ALLOW
    );
    assert_eq!(
        world.named(),
        ["ensure_path", "ensure_inside", "ensure_content"]
    );
    let call = stopped("openat", &[FDCWD, 1, O_WRONLY | O_CREAT]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert!(!world.named().contains(&"note_write".into()));
    assert!(world.remote_calls().is_empty());
}

#[test]
fn a_rename_is_replayed_and_carried_across() {
    let world = World::default();
    let memory = fake(&[(1, "/m/a"), (2, "/m/b")]);
    let call = stopped("renameat2", &[FDCWD, 1, FDCWD, 2, 0]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert_eq!(
        world.remote_calls()[0].1,
        r#"{"src":"/v/a","dst":"/v/b","replace":true}"#
    );
    assert!(
        world
            .calls
            .borrow()
            .contains(&("note_renamed".into(), "/m/a>/m/b".into()))
    );
}

#[test]
fn a_rename_that_may_not_replace_says_so_and_an_exchange_is_refused() {
    let memory = fake(&[(1, "/m/a"), (2, "/m/b")]);
    let world = World::default();
    let call = stopped("renameat2", &[FDCWD, 1, FDCWD, 2, RENAME_NOREPLACE]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert_eq!(
        world.remote_calls()[0].1,
        r#"{"src":"/v/a","dst":"/v/b","replace":false}"#
    );
    let world = World::default();
    let call = stopped("renameat2", &[FDCWD, 1, FDCWD, 2, 2]); // RENAME_EXCHANGE
    assert_eq!(verdict(&memory, &world, call), Verdict::Fail(libc::EINVAL));
    assert!(world.remote_calls().is_empty());
}

#[test]
fn a_rename_across_the_mirror_is_cross_device() {
    let world = World::default();
    let memory = fake(&[(1, "/m/a"), (2, "/tmp/b")]);
    let call = stopped("renameat2", &[FDCWD, 1, FDCWD, 2, 0]);
    assert_eq!(verdict(&memory, &world, call), Verdict::Fail(libc::EXDEV));
    let call = stopped("linkat", &[FDCWD, 1, FDCWD, 2, 0]);
    assert_eq!(verdict(&memory, &world, call), Verdict::Fail(libc::EXDEV));
    assert!(world.remote_calls().is_empty());
}

#[test]
fn a_device_made_in_the_workspace_stays_here() {
    let world = World::default();
    let call = stopped("mknodat", &[FDCWD, 1, 0o010644, 0]); // a FIFO
    assert_eq!(verdict(&fake(&[(1, "/m/p")]), &world, call), ALLOW);
    assert_eq!(world.named(), ["ensure_path"]);
}

#[test]
fn a_null_path_is_left_to_the_kernel() {
    let world = World::default();
    assert_eq!(
        verdict(&fake(&[]), &world, stopped("openat", &[FDCWD, 0, 0])),
        ALLOW
    );
    assert!(world.named().is_empty());
}

#[test]
fn a_tracee_gone_mid_call_is_let_go() {
    let world = World::default();
    let memory = Fake {
        gone: true,
        ..Fake::default()
    };
    // A string that cannot be read is no path; a vanished one is let go either way.
    assert_eq!(
        verdict(&memory, &world, stopped("mkdirat", &[FDCWD, 1, 0])),
        ALLOW
    );
}

#[test]
fn an_unresolved_magic_link_fails_with_its_errno() {
    let world = World::default();
    let memory = fake(&[(1, "/proc/self/fd/9/x")]);
    let call = stopped("mkdirat", &[FDCWD, 1, 0]);
    assert_eq!(verdict(&memory, &world, call), Verdict::Fail(libc::EBADF));
}

#[test]
fn lookups_and_kept_changes_materialise_the_path() {
    let world = World::default();
    let memory = fake(&[(1, "/m/a")]);
    assert_eq!(
        verdict(&memory, &world, stopped("newfstatat", &[FDCWD, 1])),
        ALLOW
    );
    assert_eq!(world.named(), ["ensure_path"]);
    let world = World::default();
    assert_eq!(
        verdict(&memory, &world, stopped("fchownat", &[FDCWD, 1])),
        ALLOW
    );
    assert_eq!(world.named(), ["ensure_content", "ensure_path"]);
}

#[test]
fn times_are_replayed_with_now_and_omit() {
    let world = World::default();
    let memory = fake(&[(1, "/m/a")]);
    let mut pair = Vec::new();
    for word in [5i64, UTIME_NOW, 7, UTIME_OMIT] {
        pair.extend_from_slice(&word.to_le_bytes());
    }
    memory.bytes.borrow_mut().insert(0x500, pair);
    let call = stopped("utimensat", &[FDCWD, 1, 0x500, 0]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert_eq!(
        world.remote_calls()[0].1,
        r#"{"path":"/v/a","atime_ns":42,"mtime_ns":null}"#
    );
}

#[test]
fn entry_only_calls_on_a_link_do_not_fetch_or_replay_its_referent() {
    let memory = fake(&[(1, "/m/link"), (2, "/m/regular"), (3, "/m/new")]);
    let world = World {
        links: vec!["/m/link"],
        ..World::default()
    };
    for call in [
        stopped("utimensat", &[FDCWD, 1, 0, AT_SYMLINK_NOFOLLOW]),
        stopped("fchmodat2", &[FDCWD, 1, 0o600, AT_SYMLINK_NOFOLLOW]),
        stopped(
            "openat",
            &[FDCWD, 1, (libc::O_PATH | libc::O_NOFOLLOW) as u64],
        ),
    ] {
        assert_eq!(verdict(&memory, &world, call), ALLOW);
    }
    assert_eq!(
        verdict(&memory, &world, stopped("linkat", &[FDCWD, 1, FDCWD, 3, 0])),
        Verdict::Fail(libc::EOPNOTSUPP)
    );
    assert!(world.remote_calls().is_empty());
    assert!(!world.named().contains(&"ensure_content".into()));

    for call in [
        stopped("utimensat", &[FDCWD, 2, 0, AT_SYMLINK_NOFOLLOW]),
        stopped("fchmodat2", &[FDCWD, 2, 0o600, AT_SYMLINK_NOFOLLOW]),
        stopped("linkat", &[FDCWD, 2, FDCWD, 3, 0]),
        stopped(
            "linkat",
            &[FDCWD, 1, FDCWD, 3, libc::AT_SYMLINK_FOLLOW as u64],
        ),
    ] {
        assert_eq!(verdict(&memory, &world, call), ALLOW);
    }
    let calls = world.remote_calls();
    let ops: Vec<_> = calls.iter().map(|(op, _)| op.as_str()).collect();
    assert_eq!(ops, ["rpc:utime", "rpc:chmod", "rpc:link", "rpc:link"]);
}

#[test]
fn times_both_omitted_change_nothing() {
    let world = World::default();
    let memory = fake(&[(1, "/m/a")]);
    let mut pair = Vec::new();
    for word in [0i64, UTIME_OMIT, 0, UTIME_OMIT] {
        pair.extend_from_slice(&word.to_le_bytes());
    }
    memory.bytes.borrow_mut().insert(0x500, pair);
    let call = stopped("utimensat", &[FDCWD, 1, 0x500, 0]);
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    assert!(world.named().is_empty());
}

#[test]
fn a_futimens_names_its_descriptor() {
    let world = World::default();
    let call = stopped("utimensat", &[3, 0, 0, 0]);
    let memory = Fake::default();
    assert_eq!(verdict(&memory, &world, call), ALLOW);
    // /m/fd3 is the mirror's: replayed, both times now.
    assert_eq!(
        world.remote_calls()[0].1,
        r#"{"path":"/v/fd3","atime_ns":42,"mtime_ns":42}"#
    );
}

#[test]
fn time_shapes_decode() {
    let words = |w: [i64; 4]| w.iter().flat_map(|x| x.to_le_bytes()).collect::<Vec<u8>>();
    assert_eq!(decode_times(Times::Timespec, None, 9), (Some(9), Some(9)));
    assert_eq!(
        decode_times(Times::Timeval, Some(&words([1, 2, 3, 4])), 0),
        (Some(1_000_002_000), Some(3_000_004_000))
    );
    assert_eq!(
        decode_times(Times::Utimbuf, Some(&words([1, 2, 0, 0])[..16]), 0),
        (Some(1_000_000_000), Some(2_000_000_000))
    );
    assert_eq!(
        decode_times(Times::Timespec, Some(&words([1, 2, 3, UTIME_OMIT])), 0),
        (Some(1_000_000_002), None)
    );
    assert_eq!(
        decode_times(Times::Timespec, Some(&[0; 8]), 0),
        (None, None)
    );
    // Nonsense from a tracee wraps rather than taking the supervisor down.
    let huge = decode_times(Times::Timeval, Some(&words([i64::MAX, i64::MAX, 0, 0])), 0);
    assert!(huge.0.is_some());
}

#[test]
fn a_spelling_only_the_target_has_is_planted() {
    let world = World {
        settles: true,
        ..World::default()
    };
    let memory = fake(&[(1, "/M/f")]);
    let mut call = stopped("openat", &[FDCWD, 1, 0]);
    assert_eq!(
        dispatch(&memory, &world, &mut call),
        Outcome::Verdict(ALLOW)
    );
    let blob = b"/m/f\0";
    let at = scratch(SP, blob.len());
    assert_eq!(call.args[1], at);
    assert!(call.changed);
    assert_eq!(memory.bytes.borrow()[&at], blob);
    // The handler read the settled path back from where it was planted.
    assert_eq!(
        world.calls.borrow()[0],
        ("ensure_path".into(), "/m/f".into())
    );
}

#[test]
fn two_paths_are_planted_one_below_the_other() {
    let world = World {
        redirects: vec![
            ("/h/a".into(), "/r/a".into()),
            ("/h/b".into(), "/r/bb".into()),
        ],
        ..World::default()
    };
    let memory = fake(&[(1, "/h/a"), (2, "/h/b")]);
    let mut call = stopped("renameat2", &[FDCWD, 1, FDCWD, 2, 0]);
    assert_eq!(
        dispatch(&memory, &world, &mut call),
        Outcome::Verdict(ALLOW)
    );
    let first = scratch(SP, 5);
    let second = scratch(SP, 5 + 6);
    assert_eq!((call.args[1], call.args[3]), (first, second));
    assert_eq!(memory.bytes.borrow()[&second], b"/r/bb\0");
    // A rename makes its target: the directory it is answered in is made first, once.
    let parents: Vec<_> = world
        .calls
        .borrow()
        .iter()
        .filter(|(n, _)| n == "parents")
        .cloned()
        .collect();
    assert_eq!(parents.len(), 1);
}

/// The program is told by its own call that the directory is not there, and the next call that
/// makes something there has it made.
#[test]
fn a_directory_that_cannot_be_made_is_asked_for_again() {
    let mut world = World {
        maps: vec![("/h/a".into(), "/r/d/a".into())],
        full: true,
        ..World::default()
    };
    let (mut dispatcher, asked) = (Dispatcher::new(), |world: &World| {
        let calls = world.calls.borrow();
        calls.iter().filter(|(name, _)| name == "parents").count()
    });
    for (full, times) in [(true, 1), (true, 2), (false, 3), (false, 3)] {
        world.full = full;
        let memory = fake(&[(1, "/h/a")]);
        let flags = (libc::O_CREAT | libc::O_WRONLY) as u64;
        let mut call = stopped("openat", &[FDCWD, 1, flags]);
        let outcome = dispatcher.dispatch(&memory, &world, &mut call);
        assert_eq!(outcome, Outcome::Verdict(ALLOW));
        assert_eq!(planted(&memory, &call), "/r/d/a");
        assert_eq!(asked(&world), times);
    }
}

/// The path planted for argument 1 of `call`, as the tracee would read it.
fn planted(memory: &Fake, call: &Call) -> String {
    let blob = memory.bytes.borrow()[&call.args[1]].clone();
    String::from_utf8(blob[..blob.len() - 1].to_vec()).unwrap()
}

#[test]
fn a_mapped_path_is_read_from_a_copy_and_written_where_it_is() {
    let dir = tempfile::tempdir().unwrap();
    let own = dir.path().join("sample.json");
    std::fs::write(&own, b"{\"value\": 1}").unwrap();
    let own = own.to_str().unwrap().to_owned();
    let world = World {
        maps: vec![("/h/sample.json".into(), own.clone())],
        ..World::default()
    };
    let memory = fake(&[(1, "/h/sample.json")]);
    let mut dispatcher = Dispatcher::new();

    let mut read = stopped("openat", &[FDCWD, 1, libc::O_RDONLY as u64]);
    assert_eq!(
        dispatcher.dispatch(&memory, &world, &mut read),
        Outcome::Verdict(ALLOW)
    );
    let copy = planted(&memory, &read);
    assert_ne!(copy, own);
    assert_eq!(std::fs::read(&copy).unwrap(), b"{\"value\": 1}");

    let mut write = stopped("openat", &[FDCWD, 1, libc::O_WRONLY as u64]);
    assert_eq!(
        dispatcher.dispatch(&memory, &world, &mut write),
        Outcome::Verdict(ALLOW)
    );
    assert_eq!(planted(&memory, &write), own);
    // The write dropped the copy it would otherwise have gone on reading.
    assert!(!std::path::Path::new(&copy).exists());
    dispatcher.close();

    // A configured local subtree still lies inside the mirror. Only the tracee reads it.
    let world = World {
        kept_in_mirror: Some(dir.path().to_owned()),
        ..world
    };
    let mut read = stopped("openat", &[FDCWD, 1, libc::O_RDONLY as u64]);
    assert_eq!(
        dispatch(&memory, &world, &mut read),
        Outcome::Verdict(ALLOW)
    );
    assert_eq!(planted(&memory, &read), own);
}

#[test]
fn a_kept_path_is_never_read_from_a_copy() {
    let dir = tempfile::tempdir().unwrap();
    let own = dir.path().join("events.jsonl");
    std::fs::write(&own, b"{}").unwrap();
    let own = own.to_str().unwrap().to_owned();
    let world = World {
        redirects: vec![("/h/events.jsonl".into(), own.clone())],
        ..World::default()
    };
    let memory = fake(&[(1, "/h/events.jsonl")]);
    let mut read = stopped("openat", &[FDCWD, 1, libc::O_RDONLY as u64]);
    assert_eq!(
        dispatch(&memory, &world, &mut read),
        Outcome::Verdict(ALLOW)
    );
    assert_eq!(planted(&memory, &read), own);
}

#[test]
fn a_confined_openat2_cannot_be_answered() {
    let world = World {
        redirects: vec![("/h/a".into(), "/r/a".into())],
        ..World::default()
    };
    let memory = fake(&[(1, "/h/a")]);
    let mut how = vec![0u8; 16];
    how.extend_from_slice(&0x08u64.to_le_bytes());
    memory.bytes.borrow_mut().insert(0x900, how);
    let call = stopped("openat2", &[FDCWD, 1, 0x900, 24]);
    assert_eq!(verdict(&memory, &world, call), Verdict::Fail(libc::EIO));
}

#[test]
fn an_exec_is_read_for_the_supervisor() {
    let world = World::default();
    let memory = fake(&[(1, "bin/../tool")]);
    let mut call = stopped("execve", &[1, 0x10, 0x20]);
    assert_eq!(
        dispatch(&memory, &world, &mut call),
        Outcome::Exec(ExecAsk {
            named: Some("/m/cwd/tool".into()),
            resolved: Some("/m/cwd/tool".into()),
            path_arg: 0,
            argv: 0x10,
            envp: 0x20,
        })
    );
    let memory = fake(&[(1, "/M/x")]);
    let mut call = stopped("execveat", &[FDCWD, 1, 0x10, 0x20, 0]);
    let Outcome::Exec(ask) = dispatch(&memory, &world, &mut call) else {
        panic!("not an exec");
    };
    assert_eq!(ask.named.as_deref(), Some("/M/x"));
    assert_eq!(ask.resolved.as_deref(), Some("/m/x"));
    assert_eq!(ask.path_arg, 1);
}

#[test]
fn a_connect_is_pointed_at_the_proxy_in_its_family() {
    let world = World {
        net: Some("127.0.0.1:4000".parse().unwrap()),
        ..World::default()
    };
    let memory = Fake::default();
    let mut v4 = vec![2, 0, 0x01, 0xbb, 192, 0, 2, 1];
    v4.extend_from_slice(&[0; 8]);
    memory.bytes.borrow_mut().insert(0x700, v4);
    let mut call = stopped("connect", &[3, 0x700, 16]);
    assert_eq!(
        dispatch(&memory, &world, &mut call),
        Outcome::Verdict(ALLOW)
    );
    let written = memory.bytes.borrow()[&0x700].clone();
    assert_eq!(&written[..8], &[2, 0, 0x0f, 0xa0, 127, 0, 0, 1]);
    assert_eq!(call.args[2], 16);

    let mut v6 = vec![10, 0, 0, 80, 0, 0, 0, 0];
    v6.extend_from_slice(&"2001:db8::1".parse::<Ipv6Addr>().unwrap().octets());
    v6.extend_from_slice(&[0; 4]);
    memory.bytes.borrow_mut().insert(0x800, v6);
    let mut call = stopped("connect", &[3, 0x800, 28]);
    dispatch(&memory, &world, &mut call);
    let written = memory.bytes.borrow()[&0x800].clone();
    let back = decode_sockaddr(&written).unwrap();
    assert_eq!(back.family, libc::AF_INET6);
    assert_eq!(
        back.addr,
        "[::ffff:127.0.0.1]:4000"
            .parse::<std::net::SocketAddr>()
            .unwrap()
    );
    assert_eq!(call.args[2], 28);
}

#[test]
fn a_connect_without_a_proxy_is_left_alone() {
    let world = World::default();
    let mut call = stopped("connect", &[3, 0x700, 16]);
    assert_eq!(
        dispatch(&Fake::default(), &world, &mut call),
        Outcome::Verdict(ALLOW)
    );
    assert!(!call.changed);
}
