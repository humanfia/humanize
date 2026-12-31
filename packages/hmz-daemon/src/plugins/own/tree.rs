//! What a tree of drivers is known by (REQ-DAEMON-086): the names of its files, which of them are
//! programs, and what is in them. The build says it of the drivers in its sources, and the daemon of
//! those it fetched, by this one file.

use std::fs;
use std::io;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

use sha2::{Digest, Sha256};

/// What of the drivers in the repository is not fetched, as it is for their developers alone: a
/// directory, whose name ends with a `/`, and a file.
pub const WITHOUT: [&str; 2] = ["tests/", "pyproject.toml"];

/// Whether a file, or a directory of them, is not fetched.
#[allow(dead_code, reason = "only the build asks it, and the tests")]
pub fn is_left(name: &str) -> bool {
    WITHOUT.iter().any(|one| match one.strip_suffix('/') {
        Some(directory) => name == directory || name.starts_with(one),
        None => name == *one,
    })
}

/// Whether it is what a run or an editor leaves among them.
#[allow(dead_code, reason = "only the build asks it, and the tests")]
pub fn is_litter(name: &str) -> bool {
    let name = name.rsplit('/').next().unwrap_or(name);
    name.starts_with('.') || name == "__pycache__" || name.ends_with(".pyc")
}

/// The SHA-256 of a tree that holds these files, each named by its path from `root`. It says of
/// each in turn its name, whether its owner may run it, and the SHA-256 of what is in it.
pub fn digest(root: &Path, mut files: Vec<String>) -> io::Result<String> {
    // By the bytes of the names, wherever they were listed.
    files.sort_unstable();
    let mut whole = Sha256::new();
    for name in files {
        let at = root.join(&name);
        let found = at.symlink_metadata()?;
        if !found.is_file() {
            return Err(odd(&name));
        }
        let runs = found.permissions().mode() & 0o100 != 0;
        let held = Sha256::digest(fs::read(&at)?);
        // No name has a NUL in it: no two trees are said alike.
        whole.update(name.as_bytes());
        whole.update([0, u8::from(runs)]);
        whole.update(held);
    }
    Ok(whole
        .finalize()
        .iter()
        .map(|one| format!("{one:02x}"))
        .collect())
}

/// Every file under a directory but where `without` says so of the name of one, or of a directory of
/// them, by its path from there. Nothing but files and directories may be among them.
pub fn files(root: &Path, without: &dyn Fn(&str) -> bool) -> io::Result<Vec<String>> {
    let (mut all, mut within) = (Vec::new(), vec![String::new()]);
    while let Some(above) = within.pop() {
        for one in fs::read_dir(root.join(&above))? {
            let one = one?;
            let name = one.file_name();
            let name = name.to_str().ok_or_else(|| odd(&name.to_string_lossy()))?;
            let name = match above.as_str() {
                "" => name.to_owned(),
                above => format!("{above}/{name}"),
            };
            if without(&name) {
                continue;
            }
            // Not followed: a link is neither.
            let kind = one.file_type()?;
            match (kind.is_dir(), kind.is_file()) {
                (true, _) => within.push(name),
                (_, true) => all.push(name),
                _ => return Err(odd(&name)),
            }
        }
    }
    Ok(all)
}

fn odd(name: &str) -> io::Error {
    io::Error::other(format!("{name} is no plain file"))
}
