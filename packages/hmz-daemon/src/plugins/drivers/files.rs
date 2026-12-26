//! The files a package is of, as they stand.

use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

/// Each by where it is, which file it is, how long, and when it was last written: another where the
/// package was installed again, or edited where it is.
pub(super) type Files = Vec<(PathBuf, u64, u64, (i64, i64))>;

/// The files of the package in a directory, but for what Python makes of it as it runs.
pub(super) fn files(root: &Path) -> Files {
    let within = walkdir::WalkDir::new(root).sort_by_file_name().into_iter();
    let within = within.filter_entry(|one| one.file_name() != "__pycache__");
    let files = within
        .flatten()
        .filter(|one| !one.file_type().is_dir() || one.depth() == 0);
    let one = |one: walkdir::DirEntry| {
        // Of what a link in it leads to.
        let said = one.path().metadata().ok()?;
        let (size, when) = if said.is_dir() {
            (0, (0, 0))
        } else {
            (said.size(), (said.ctime(), said.ctime_nsec()))
        };
        Some((one.into_path(), said.ino(), size, when))
    };
    files.filter_map(one).collect()
}
