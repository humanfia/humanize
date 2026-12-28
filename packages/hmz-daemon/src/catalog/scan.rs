//! The flows and drivers under a directory, told by their `hmz.toml` alone.

use std::collections::HashSet;
use std::path::{Path, PathBuf};

use super::archive::peeked;
use super::manifest::{FILE, Manifest, loads, read};
use super::source::{archived, name_of};
use crate::places::Places;

/// An entry found: a directory holding an `hmz.toml`, or an archive of one.
#[derive(Debug, Clone)]
pub struct Found {
    pub at: PathBuf,
    pub manifest: Manifest,
}

/// One passed over, and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skipped {
    pub at: PathBuf,
    pub why: String,
}

impl Skipped {
    pub fn new(at: &Path, why: impl Into<String>) -> Self {
        Self {
            at: at.to_owned(),
            why: why.into(),
        }
    }
}

/// Every entry under a directory, and every one that is not taken.
///
/// Searched depth first in the order of names, and no further than an entry. A name starting with
/// `.` or `_` is passed over, what several links lead to is found once, and a link out of `root` is
/// followed only to an entry. `allowed` says the types taken, and `refs` those a ref may stand for.
pub fn scan(
    places: &Places,
    root: &Path,
    allowed: &[&str],
    refs: &[&str],
) -> (Vec<Found>, Vec<Skipped>) {
    let real = root.canonicalize().unwrap_or_default();
    let mut search = Search {
        places,
        // The directory searched is no entry itself, by a link into it either.
        seen: HashSet::from([real.clone()]),
        root: real,
        found: Vec::new(),
        skipped: Vec::new(),
        allowed,
        refs,
    };
    search.walk(root);
    (search.found, search.skipped)
}

struct Search<'a> {
    places: &'a Places,
    root: PathBuf,
    seen: HashSet<PathBuf>,
    found: Vec<Found>,
    skipped: Vec<Skipped>,
    allowed: &'a [&'a str],
    refs: &'a [&'a str],
}

impl Search<'_> {
    fn walk(&mut self, at: &Path) {
        for child in children(at) {
            let Ok(real) = child.canonicalize() else {
                continue;
            };
            if self.seen.contains(&real) {
                continue;
            }
            if child.is_dir() {
                if child.join(FILE).is_file() {
                    self.seen.insert(real);
                    let said = read(&child);
                    self.take(child, said);
                } else if real.starts_with(&self.root) {
                    self.seen.insert(real);
                    self.walk(&child);
                }
            } else if child.is_file() && archived(&name_of(&child)) {
                self.seen.insert(real);
                match peeked(self.places, &child) {
                    Ok(None) => {}
                    Ok(Some(text)) => self.take(child, loads(&text)),
                    Err(why) => self.skipped.push(Skipped { at: child, why }),
                }
            }
        }
    }

    fn take(&mut self, at: PathBuf, said: Result<Manifest, String>) {
        let manifest = match said {
            Ok(manifest) => manifest,
            Err(why) => return self.skipped.push(Skipped { at, why }),
        };
        let (taken, what) = match &manifest {
            Manifest::Ref(one) => (
                self.refs.contains(&one.of.as_str()),
                format!("ref to {}", a(&one.of)),
            ),
            one => (self.allowed.contains(&one.kind()), one.kind().to_owned()),
        };
        if taken {
            return self.found.push(Found { at, manifest });
        }
        let sorted = |all: &[&str]| {
            let mut all: Vec<String> = all.iter().map(|one| (*one).to_owned()).collect();
            all.sort();
            all
        };
        let refs = sorted(self.refs).into_iter();
        let refs = refs.map(|one| format!("a ref to {}", a(&one)));
        let taken: Vec<String> = sorted(self.allowed).into_iter().chain(refs).collect();
        let why = format!("{} is not taken here, only {}", a(&what), taken.join(", "));
        self.skipped.push(Skipped { at, why });
    }
}

/// What is in a directory by name, but for what a name starting with `.` or `_` hides.
pub fn children(at: &Path) -> Vec<PathBuf> {
    let all = at.read_dir().into_iter().flatten().flatten();
    let shown = all.filter(|one| {
        let name = one.file_name();
        !matches!(name.as_encoded_bytes().first(), Some(b'.' | b'_'))
    });
    let mut all: Vec<PathBuf> = shown.map(|one| one.path()).collect();
    all.sort();
    all
}

/// A type with its article: `a flow`, `an env-driver`.
pub fn a(said: &str) -> String {
    let an = said.starts_with(['a', 'e', 'i', 'o', 'u']);
    format!("{} {said}", if an { "an" } else { "a" })
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::symlink;

    use super::*;

    fn flow(at: &Path, id: &str) {
        fs::create_dir_all(at).unwrap();
        let text = format!(
            "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"{id}\"\n\
             entries.main.function = \"a:b\"\n"
        );
        fs::write(at.join(FILE), text).unwrap();
    }

    fn names(all: &[PathBuf], root: &Path) -> Vec<String> {
        let name = |at: &PathBuf| super::super::source::relative(at, root);
        all.iter().map(name).collect()
    }

    #[test]
    fn entries_are_found_all_the_way_down_and_no_further() {
        let held = tempfile::tempdir().unwrap();
        let places = Places::under(held.path());
        let root = held.path().join("flows");
        for (at, id) in [
            ("a", "a"),
            ("a/inner", "inner"),
            ("c/d/e", "e"),
            (".hidden", "hidden"),
            ("_private", "private"),
        ] {
            flow(&root.join(at), id);
        }
        flow(&root, "root");
        flow(&held.path().join("out/x"), "x");
        // Out of the root a link is followed to an entry, and no further than it.
        symlink(held.path().join("out/x"), root.join("linked")).unwrap();
        symlink(held.path().join("out"), root.join("out")).unwrap();
        symlink(root.join("a"), root.join("z")).unwrap();
        symlink(&root, root.join("c/loop")).unwrap();
        fs::write(root.join("b.txt"), "").unwrap();
        fs::write(root.join("b.zip"), "").unwrap();
        fs::create_dir(root.join("bad")).unwrap();
        fs::write(root.join("bad").join(FILE), "type = \"flowverse\"").unwrap();

        let (found, skipped) = scan(&places, &root, &["flow"], &[]);
        let found: Vec<PathBuf> = found.into_iter().map(|one| one.at).collect();
        assert_eq!(names(&found, &root), ["a", "c/d/e", "linked"]);
        let at: Vec<PathBuf> = skipped.iter().map(|one| one.at.clone()).collect();
        assert_eq!(names(&at, &root), ["b.zip", "bad"]);
        assert!(skipped[0].why.contains("is not an archive"));
        assert!(skipped[1].why.contains("name: Field required"));
    }

    #[test]
    fn a_type_that_is_not_taken_is_said_with_those_that_are() {
        let held = tempfile::tempdir().unwrap();
        let places = Places::under(held.path());
        let root = held.path().join("flows");
        flow(&root.join("a"), "a");
        fs::create_dir(root.join("b")).unwrap();
        let text = "format = \"0\"\ntype = \"ref\"\nref = {of = \"env-driver\", url = \"./x\"}";
        fs::write(root.join("b").join(FILE), text).unwrap();
        let (found, skipped) = scan(
            &places,
            &root,
            &["harness-driver", "flowverse"],
            &["flowverse", "flow"],
        );
        assert!(found.is_empty());
        let whys: Vec<&str> = skipped.iter().map(|one| one.why.as_str()).collect();
        let taken = "flowverse, harness-driver, a ref to a flow, a ref to a flowverse";
        assert_eq!(
            whys,
            [
                format!("a flow is not taken here, only {taken}"),
                format!("a ref to an env-driver is not taken here, only {taken}"),
            ]
        );
    }
}
