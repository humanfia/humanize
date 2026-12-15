//! What several integration tests share.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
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
