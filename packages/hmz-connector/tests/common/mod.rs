//! What several integration tests share. Each test that names this module compiles it whole
//! and uses only some of it.
#![allow(dead_code)]

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command;

/// Writes a program, from a process of its own.
///
/// One written here and run at once may fail with ETXTBSY (`Text file busy`): a child that another
/// test starts between the write and the close holds the file open for writing until it execs. The
/// shell that writes this one has ended by the time this returns, so this process never has such a
/// descriptor to hand on. Its `printf` is its own, and needs nothing of a `PATH`.
pub fn write_executable(at: &Path, content: &str) {
    let written = Command::new("/bin/sh")
        .args(["-c", "printf %s \"$2\" > \"$1\"", "sh"])
        .arg(at)
        .arg(content)
        .status()
        .unwrap();
    assert!(written.success(), "{} is not written", at.display());
    fs::set_permissions(at, fs::Permissions::from_mode(0o755)).unwrap();
}

/// Copies a program, or a library of one, from a process of its own, as [`write_executable`]
/// writes one.
pub fn copy_executable(from: &str, to: &Path) {
    let done = Command::new("cp").arg(from).arg(to).status().unwrap();
    assert!(done.success(), "{from} is not copied");
}

/// Has a program be at a second place: the same file, or a copy where that is on another disk.
pub fn put_executable(from: &str, to: &Path) {
    if fs::hard_link(from, to).is_err() {
        copy_executable(from, to);
    }
}
