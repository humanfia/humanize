//! What a directory holds, walked to its last file.

use std::path::Path;

use walkdir::WalkDir;

/// How many directories are open at once, however deep what is walked goes: it may be somebody
/// else's, and go deeper than this process may open files.
const OPEN: usize = 10;

/// Walks what is at a path, and that itself.
pub fn walk(at: impl AsRef<Path>) -> WalkDir {
    WalkDir::new(at).max_open(OPEN)
}

/// Why it is not walked on, with the reason the system gave, which `walkdir` says apart.
pub fn unwalkable(why: &walkdir::Error) -> String {
    match (why.path(), why.io_error()) {
        (Some(at), Some(why)) => format!("IO error for operation on {}: {why}", at.display()),
        _ => why.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_cannot_be_walked_says_where_and_what_the_system_said() {
        let held = tempfile::tempdir().unwrap();
        let gone = held.path().join("gone");
        let why = walk(&gone).into_iter().next().unwrap().unwrap_err();
        let said = format!(
            "IO error for operation on {}: No such file or directory (os error 2)",
            gone.display()
        );
        assert_eq!(unwalkable(&why), said);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_deep_tree_is_walked_with_few_of_it_open() {
        let held = tempfile::tempdir().unwrap();
        let root = held.path().canonicalize().unwrap();
        let deepest = (0..50).fold(root.clone(), |at, _| at.join("d"));
        std::fs::create_dir_all(&deepest).unwrap();
        let open = || {
            let all = std::fs::read_dir("/proc/self/fd").unwrap().flatten();
            all.filter_map(|one| std::fs::read_link(one.path()).ok())
                .filter(|one| one.starts_with(&root))
                .count()
        };
        let mut seen = 0;
        for one in walk(&root) {
            one.unwrap();
            seen += 1;
            assert!(open() <= OPEN, "{} open after {seen}", open());
        }
        assert_eq!(seen, 51);
    }
}
