//! What several integration tests share. Each test that names this module compiles it whole
//! and uses only some of it.
#![allow(dead_code)]

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

/// Writes an executable file at `path`, from a process of its own.
///
/// A test that writes a program here and runs it at once, while other tests start processes,
/// can fail with ETXTBSY ("Text file busy"): a child forked by another thread between the
/// write and the close holds the file open for writing until it execs. The write is made by a
/// shell that has exited when this returns, so no such descriptor is ever in this process. The
/// shell is named in full and writes with a builtin, so it needs nothing of the test's `PATH`.
pub fn write_executable(path: &Path, content: &str) {
    let written = Command::new("/bin/sh")
        .args(["-c", "printf %s \"$2\" > \"$1\"", "sh"])
        .arg(path)
        .arg(content)
        .status()
        .unwrap();
    assert!(written.success());
    fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
}

/// A new directory in `under` where the `hmz/cog.sock` of a machine directory has a path too long
/// for a Unix socket address: an `XDG_RUNTIME_DIR` whose shared cog is reached only the long way.
pub fn deep(under: &Path) -> PathBuf {
    let under = fs::canonicalize(under).unwrap();
    let taken = under.as_os_str().len() + "/hmz/cog.sock".len() + 1;
    let deep = under.join("r".repeat(110usize.saturating_sub(taken).max(1)));
    fs::create_dir(&deep).unwrap();
    assert!(deep.join("hmz/cog.sock").as_os_str().len() >= 108);
    deep
}
