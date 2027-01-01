//! What answers the paths of the program a virtual home is for ([`Answers`]), and the same paths
//! said as the home has them ([`Answers::spelled`]).
//!
//! A supervisor matches a path as the program names it, before anything follows a link in it. A
//! path of the user's that the home links to has one more name there, which no pair that names the
//! user's says: so each pair is said again for every name the home gives what it answers. What the
//! home has of its own instead of a link -- a copy, or a file it was given -- is answered by
//! nothing: it is the home's.

use std::collections::{BTreeMap, HashMap};
use std::ffi::OsStr;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use super::paths::{pure, realpath};
use crate::cog::policy::{head, matches};
use crate::cog::router::{Router, RouterConfig};
use crate::proto::json::{from_os, to_os};

/// What a path is answered with, and whether it is kept: never answered from a copy.
pub(super) type Answer = (String, bool);

/// `--map` and `--redirect` pairs, `(from, to)` each.
pub type Pairs = Vec<(String, String)>;

/// What a supervisor answers the paths of a program with: its `--map` and `--redirect` pairs.
#[derive(Clone, Debug)]
pub struct Answers(Arc<Router>);

/// What a path of a home is, as the home was built.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum Here {
    /// The home's own, with all beneath it but links.
    Own,
    /// A directory of the home's own that holds a link to each entry of the user's.
    Open,
    /// A link to this path.
    Link(PathBuf),
}

/// What there is in a home by its path in it, `/` between names: all but what is beneath a path
/// that is [`Here::Own`], and of that the links.
pub(super) type Layout = BTreeMap<String, Here>;

impl Default for Answers {
    fn default() -> Answers {
        Answers::of(Vec::new(), Vec::new())
    }
}

impl PartialEq for Answers {
    /// Whether every path is answered with the same: which of the two answers it matters not.
    fn eq(&self, other: &Answers) -> bool {
        let all = |one: &Answers| {
            let mut all: Vec<_> = one.0.maps().iter().chain(one.0.redirects()).collect();
            all.sort();
            all.into_iter().cloned().collect::<Vec<_>>()
        };
        all(self) == all(other)
    }
}

impl Answers {
    /// Of `--map` pairs and `--redirect` pairs, absolute.
    pub fn of(maps: Pairs, redirects: Pairs) -> Answers {
        Answers(Arc::new(Router::new(RouterConfig {
            maps,
            redirects,
            ..RouterConfig::default()
        })))
    }

    /// Whether they answer nothing.
    pub(super) fn is_empty(&self) -> bool {
        self.0.maps().is_empty() && self.0.redirects().is_empty()
    }

    fn pairs(&self) -> impl Iterator<Item = (&(String, String), bool)> {
        let maps = self.0.maps().iter().map(|pair| (pair, false));
        maps.chain(self.0.redirects().iter().map(|pair| (pair, true)))
    }

    /// What `path`, which the user has, is answered with: by that name of it, or by one with its
    /// links followed.
    pub(super) fn answer(&self, path: &Path) -> Option<Answer> {
        if self.is_empty() {
            return None;
        }
        self.answer_any(&spellings(path))
    }

    /// What the first of `spellings` that is answered is.
    pub(super) fn answer_any(&self, spellings: &[String]) -> Option<Answer> {
        spellings
            .iter()
            .find_map(|one| self.0.answer(one))
            // An empty answer is none.
            .filter(|(one, _)| !one.is_empty())
    }

    /// The names in the directory `dir` of the user's that pairs name, or name something beneath:
    /// there for the program, whether the user has them or not.
    pub(super) fn names_in(&self, dir: &Path) -> Vec<String> {
        if self.is_empty() {
            return Vec::new();
        }
        let roots = spellings(dir);
        let mut names: Vec<String> = self
            .pairs()
            .flat_map(|(pair, _)| roots.iter().filter_map(move |root| beneath(pair, root)))
            .filter_map(|(mut rest, _)| {
                let name = rest.swap_remove(0);
                (!name.contains('*')).then_some(name)
            })
            .collect();
        names.sort();
        names.dedup();
        names
    }

    /// Whether these and `other` may answer something otherwise at the path that `spellings` are of,
    /// or beneath it.
    pub(super) fn apart_at(&self, other: &Answers, spellings: &[String]) -> bool {
        let has = |all: &Answers, pair: &(String, String)| all.pairs().any(|(one, _)| one == pair);
        let mut apart = self
            .pairs()
            .filter(|(pair, _)| !has(other, pair))
            .chain(other.pairs().filter(|(pair, _)| !has(self, pair)))
            .map(|((named, _), _)| head(named))
            .peekable();
        if apart.peek().is_none() {
            return false;
        }
        apart.any(|head| {
            spellings
                .iter()
                .any(|one| one.starts_with(&head) || head.starts_with(one.as_str()))
        })
    }

    /// The `--map` and `--redirect` pairs that answer the home at `dir` too, in which `layout` is
    /// and a path is `theirs` of the user's: these, and each again for every name the home has for
    /// what it answers. One that names a path of the home itself is what answers it there.
    ///
    /// # Errors
    ///
    /// One is needed for a path that has a `*`, which in a pair stands for any.
    pub(super) fn spelled(
        &self,
        dir: &Path,
        layout: &Layout,
        theirs: &dyn Fn(&str) -> PathBuf,
    ) -> io::Result<(Pairs, Pairs)> {
        if self.is_empty() {
            return Ok((Vec::new(), Vec::new()));
        }
        let mut table = Table::default();
        for ((named, instead), kept) in self.pairs() {
            table.add(named.clone(), (instead.clone(), kept));
        }
        let dir = from_os(dir.as_os_str());
        let here = |at: &str| match at {
            "" => dir.clone(),
            at => format!("{dir}/{at}"),
        };
        // Many are in one directory, whose links are followed once.
        let mut directories = Directories::default();
        let mut links: HashMap<&str, Vec<String>> = HashMap::new();
        let top = (String::new(), Here::Open);
        for (at, what) in std::iter::once((&top.0, &top.1)).chain(layout) {
            let (leads, open) = match what {
                Here::Own => continue,
                Here::Open => (theirs(at), true),
                Here::Link(to) => (to.clone(), false),
            };
            let roots = directories.spellings(&leads);
            for (pair, kept) in self.pairs() {
                for (rest, instead) in roots.iter().filter_map(|root| beneath(pair, root)) {
                    let below = rest.join("/");
                    // A program that is in the directory the link leads to names it by where that
                    // is.
                    for root in &roots {
                        let named = format!("{root}/{below}");
                        if !table.at.contains_key(&named) {
                            table.put(
                                format!("{}/{below}", literal(root)?),
                                (instead.clone(), kept),
                            );
                        }
                    }
                    if !(open && has(layout, at, &rest[0], theirs)) {
                        table.add(format!("{}/{below}", literal(&here(at))?), (instead, kept));
                    }
                }
            }
            if !open {
                links.insert(at, roots);
            }
        }
        let given: Vec<_> = self
            .pairs()
            .filter_map(|((named, instead), kept)| {
                let below = named.strip_prefix(&dir)?;
                below.starts_with('/').then_some((named, instead, kept))
            })
            .collect();
        // What is there is answered as what it leads to is, and as nothing where it is the home's
        // own: said of each that the pairs so far answer otherwise. But one that a pair names there,
        // or that is beneath one so named, is as that says. A link in a copy may lead to
        // another name of the home's, and one path begin another's name: so more than once.
        for _ in 0..3 {
            let said = table.router();
            let mut more = Vec::new();
            for (name, what) in layout {
                let at = here(name);
                let answered = given.iter().filter_map(|(named, instead, kept)| {
                    let below = at.strip_prefix(named.as_str())?;
                    let is_it = below.is_empty() || below.starts_with('/');
                    is_it.then(|| (named.len(), (format!("{instead}{below}"), *kept)))
                });
                let answered = answered.max_by_key(|(length, _)| *length);
                let wanted = match what {
                    _ if answered.is_some() => answered.map(|(_, answer)| answer),
                    Here::Own | Here::Open => None,
                    Here::Link(to) => {
                        let to = from_os(to.as_os_str());
                        match to.strip_prefix(&dir) {
                            Some(below) if below.starts_with('/') => said.answer(&to),
                            _ => self.answer_any(&links[name.as_str()]),
                        }
                    }
                };
                let found = said.answer(&at).map(|(one, _)| one);
                if found != wanted.as_ref().map(|(one, _)| one.clone())
                    && !(wanted.is_none() && found.as_deref() == Some(&at))
                {
                    more.push((at.clone(), wanted.unwrap_or((at, true))));
                }
            }
            if more.is_empty() {
                break;
            }
            for (named, answer) in more {
                table.put(literal(&named)?.to_owned(), answer);
            }
        }
        Ok(table.pairs())
    }
}

/// `path`, where a pair that says it says it alone.
fn literal(path: &str) -> io::Result<&str> {
    if path.contains('*') {
        return Err(io::Error::other(format!(
            "{path} has a *, and cannot be answered apart from what else that stands for"
        )));
    }
    Ok(path)
}

/// Whether the directory `at` of a home has something at `name`, which may be a pattern, that is
/// not answered as an entry of the user's directory there is: the home's own, or a link elsewhere.
/// Of a name that is no pattern, whether it has anything: what a link leads to is answered by where
/// that is.
fn has(layout: &Layout, at: &str, name: &str, theirs: &dyn Fn(&str) -> PathBuf) -> bool {
    let within = if at.is_empty() {
        String::new()
    } else {
        format!("{at}/")
    };
    if !name.contains('*') {
        return layout.contains_key(&format!("{within}{name}"));
    }
    layout
        .range(within.clone()..)
        .take_while(|(one, _)| one.starts_with(&within))
        .filter(|(one, _)| !one[within.len()..].contains('/'))
        .any(|(one, what)| {
            matches(&one[within.len()..], name)
                && match what {
                    Here::Own | Here::Open => true,
                    Here::Link(to) => *to != theirs(one),
                }
        })
}

/// Pairs by the path each names.
#[derive(Default)]
struct Table {
    all: Vec<(String, Answer)>,
    at: HashMap<String, usize>,
}

impl Table {
    /// Adds what `named` is answered with, where nothing said so yet.
    fn add(&mut self, named: String, answer: Answer) {
        if !self.at.contains_key(&named) {
            self.put(named, answer);
        }
    }

    /// Says what `named` is answered with.
    fn put(&mut self, named: String, answer: Answer) {
        match self.at.get(&named) {
            Some(at) => self.all[*at].1 = answer,
            None => {
                self.at.insert(named.clone(), self.all.len());
                self.all.push((named, answer));
            }
        }
    }

    fn pairs(&self) -> (Pairs, Pairs) {
        let of = |wanted: bool| {
            let all = self
                .all
                .iter()
                .filter(move |(_, (_, kept))| *kept == wanted);
            all.map(|(named, (instead, _))| (named.clone(), instead.clone()))
                .collect()
        };
        (of(false), of(true))
    }

    fn router(&self) -> Arc<Router> {
        let (maps, redirects) = self.pairs();
        Answers::of(maps, redirects).0
    }
}

/// Directories, each with where it is once every link is followed.
#[derive(Default)]
pub(super) struct Directories(HashMap<PathBuf, PathBuf>);

impl Directories {
    /// [`spellings`], each directory followed once.
    pub(super) fn spellings(&mut self, path: &Path) -> Vec<String> {
        let (Some(parent), Some(name)) = (path.parent(), path.file_name()) else {
            return spellings(path);
        };
        let dir = match self.0.get(parent) {
            Some(dir) => dir,
            None => {
                let dir = realpath(parent);
                self.0.entry(parent.to_owned()).or_insert(dir)
            }
        };
        let at = dir.join(name);
        let leads = std::fs::symlink_metadata(&at).is_ok_and(|one| one.is_symlink());
        let led = if leads { realpath(&at) } else { at.clone() };
        said([pure(&from_os(path.as_os_str())), at, led])
    }
}

/// `all` as text, one that is said twice in a row once.
fn said(all: impl IntoIterator<Item = PathBuf>) -> Vec<String> {
    let mut all: Vec<String> = all
        .into_iter()
        .map(|one| from_os(one.as_os_str()))
        .collect();
    all.dedup();
    all
}

/// The names `path` has: as it is said, with the links to the directory it is in followed, and
/// with every link followed.
fn spellings(path: &Path) -> Vec<String> {
    let mut all = vec![pure(&from_os(path.as_os_str()))];
    if let (Some(parent), Some(name)) = (path.parent(), path.file_name()) {
        all.push(realpath(parent).join(name));
    }
    all.push(realpath(path));
    said(all)
}

/// What `pair` names beneath the directory `root`, name for name, and what that is answered with:
/// `None` where it names nothing there.
fn beneath((named, instead): &(String, String), root: &str) -> Option<(Vec<String>, String)> {
    let root = root.trim_end_matches('/');
    let named: Vec<&str> = named.split('/').collect();
    let root: Vec<&str> = root.split('/').collect();
    if named.len() <= root.len()
        || !root
            .iter()
            .zip(&named)
            .all(|(one, name)| matches(one, name))
    {
        return None;
    }
    let (above, rest) = named.split_at(root.len());
    let rest: Vec<String> = rest.iter().map(|one| (*one).to_owned()).collect();
    let instead = match above.iter().position(|one| one.contains('*')) {
        None => instead.clone(),
        // As `policy::answered_by` puts what matched in the place of a pattern's names.
        Some(fixed) => {
            let parts: Vec<&str> = instead.split('/').collect();
            let kept = parts.len().saturating_sub(named.len() - fixed);
            let all = parts[..kept].iter().chain(&root[fixed..]).copied();
            all.chain(rest.iter().map(String::as_str))
                .collect::<Vec<_>>()
                .join("/")
        }
    };
    Some((rest, instead))
}

/// Where the link `to`, in the directory `parent`, leads: with no link followed.
pub(super) fn led(parent: &Path, to: &OsStr) -> PathBuf {
    let joined = from_os(parent.join(to).as_os_str());
    PathBuf::from(to_os(&crate::anchor::exports::normpath(&joined)))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pair(named: &str, instead: &str) -> (String, String) {
        (named.into(), instead.into())
    }

    #[test]
    fn a_pair_names_what_is_beneath_a_directory_it_matches() {
        for (named, instead, root, wanted) in [
            ("/u/c/creds", "/a", "/u/c", Some(("creds", "/a"))),
            ("/u/c/s/creds", "/a", "/u/c", Some(("s/creds", "/a"))),
            ("/u/c", "/a", "/u/c", None),
            ("/u/d/creds", "/a", "/u/c", None),
            ("/u/c/s*", "/a/s*", "/u/c", Some(("s*", "/a/s*"))),
            ("/u/c/*/x", "/a/*/x", "/u/c/s", Some(("x", "/a/s/x"))),
            ("/u/c/*/x*", "/a/*/x*", "/u/c/s", Some(("x*", "/a/s/x*"))),
            ("/u/c/s*/x", "/a/s*/x", "/u/c/t", None),
        ] {
            let found = beneath(&pair(named, instead), root);
            let found = found.map(|(rest, instead)| (rest.join("/"), instead));
            let wanted = wanted.map(|(rest, instead)| (rest.to_owned(), instead.to_owned()));
            assert_eq!(found, wanted, "{named} {root}");
        }
    }

    #[test]
    fn a_home_is_answered_as_what_it_links_to_and_never_what_it_has_of_its_own() {
        let layout: Layout = [
            ("a.json", Here::Own),
            ("creds", Here::Link("/u/creds".into())),
            ("elsewhere", Here::Link("/x".into())),
            ("s", Here::Open),
            ("s/one", Here::Link("/u/s/one".into())),
            ("s/two", Here::Own),
            ("s/two/link", Here::Link("/h/s/one".into())),
        ]
        .into_iter()
        .map(|(at, what)| (at.to_owned(), what))
        .collect();
        let answered = |pairs: &[(&str, &str)], path: &str| {
            let pairs = pairs.iter().map(|(one, other)| pair(one, other)).collect();
            let (maps, redirects) = Answers::of(Vec::new(), pairs)
                .spelled(Path::new("/h"), &layout, &|at| Path::new("/u").join(at))
                .unwrap();
            assert!(maps.is_empty());
            let found = Answers::of(maps, redirects).0.answer(path);
            found.map(|(one, _)| one).filter(|one| one != path)
        };
        for (pairs, path, wanted) in [
            (&[("/u/creds", "/p")][..], "/h/creds", Some("/p")),
            (&[("/u/creds", "/p")], "/h/creds.tmp", Some("/p.tmp")),
            (&[("/u/none", "/p")], "/h/none", Some("/p")),
            (&[("/u/a", "/p")], "/h/a.json", None),
            (&[("/u/a", "/p")], "/h/a.tmp", Some("/p.tmp")),
            (&[("/u/elsewhere", "/p")], "/h/elsewhere", None),
            (&[("/x/y", "/p")], "/h/elsewhere/y", Some("/p")),
            (&[("/u", "/p")], "/h/creds", Some("/p/creds")),
            (&[("/u", "/p")], "/h/a.json", None),
            (&[("/u", "/p")], "/h/new", None),
            (&[("/u/s", "/p")], "/h/s/one", Some("/p/one")),
            (&[("/u/s", "/p")], "/h/s/one/in", Some("/p/one/in")),
            (&[("/u/s", "/p")], "/h/s/two/in", None),
            (&[("/u/s", "/p")], "/h/s/two/link", Some("/p/one")),
            (&[("/u/*", "/p/*")], "/h/creds", Some("/p/creds")),
            (&[("/u/*", "/p/*")], "/h/a.json", None),
            (&[("/u/*/one", "/p/*/one")], "/h/s/one", Some("/p/s/one")),
            (&[("/u/c*", "/p/c*")], "/h/creds", Some("/p/creds")),
        ] {
            assert_eq!(answered(pairs, path).as_deref(), wanted, "{pairs:?} {path}");
        }
    }

    /// Whoever asks for a home may have a path of it answered by itself: a link then, or a directory
    /// with all in it, is for the program what answers it. Nothing else is answered otherwise.
    #[test]
    fn a_pair_for_a_path_of_the_home_wins_over_what_the_home_has_there() {
        let layout: Layout = [
            ("m", Here::Open),
            ("m/note.json", Here::Link("/u/m/note.json".into())),
            ("m/other.json", Here::Link("/u/m/other.json".into())),
            ("s", Here::Open),
            ("s/2026", Here::Link("/u/s/2026".into())),
            ("s/2027", Here::Open),
            ("s/2027/01", Here::Link("/u/s/2027/01".into())),
            ("s/own", Here::Own),
            ("s.json", Here::Own),
        ]
        .into_iter()
        .map(|(at, what)| (at.to_owned(), what))
        .collect();
        let spelled = |pairs: &[(&str, &str)]| {
            let pairs = pairs.iter().map(|(one, other)| pair(one, other)).collect();
            let (maps, redirects) = Answers::of(Vec::new(), pairs)
                .spelled(Path::new("/h"), &layout, &|at| Path::new("/u").join(at))
                .unwrap();
            assert!(maps.is_empty());
            redirects
        };
        let answered = |all: &Pairs, path: &str| {
            let found = Answers::of(Vec::new(), all.clone()).0.answer(path);
            found.map(|(one, _)| one).filter(|one| one != path)
        };
        let users = [("/u/creds", "/p"), ("/u/s", "/kept")];
        let theirs = [("/h/m/note.json", "/u/m/note.json"), ("/h/s", "/k/s")];
        let all = spelled(&[&users[..], &theirs].concat());
        for (path, wanted) in [
            ("/h/m/note.json", Some("/u/m/note.json")),
            ("/h/m/other.json", None),
            ("/h/m/new", None),
            ("/h/m", None),
            ("/h/s", Some("/k/s")),
            ("/h/s/2026", Some("/k/s/2026")),
            ("/h/s/2026/12/1", Some("/k/s/2026/12/1")),
            ("/h/s/2027", Some("/k/s/2027")),
            ("/h/s/2027/01", Some("/k/s/2027/01")),
            ("/h/s/2028", Some("/k/s/2028")),
            ("/h/s/own", Some("/k/s/own")),
            // Whose name only begins as that one does.
            ("/h/s.json", None),
            ("/h/creds", Some("/p")),
        ] {
            assert_eq!(answered(&all, path).as_deref(), wanted, "{path}");
        }
        // Of what is not in the home, nothing more is answered and nothing otherwise.
        let of_users = |all: Pairs| {
            let all = all
                .into_iter()
                .filter(|(named, _)| !named.starts_with("/h/"));
            all.collect::<std::collections::BTreeSet<_>>()
        };
        assert_eq!(of_users(all), of_users(spelled(&users)));
        // One beneath another says what is there and beneath it.
        let both = spelled(&[("/h/s", "/k/s"), ("/h/s/2027", "/l")]);
        assert_eq!(answered(&both, "/h/s/2027/01").as_deref(), Some("/l/01"));
        assert_eq!(answered(&both, "/h/s/2026").as_deref(), Some("/k/s/2026"));
    }

    /// A name with a `*` is no pattern, and nothing else is answered as if it were.
    #[test]
    fn a_name_that_is_like_a_pattern_is_not_said_as_one() {
        let mut layout: Layout = [
            ("s".to_owned(), Here::Open),
            ("s/*.json".to_owned(), Here::Own),
            ("s/a.json".to_owned(), Here::Link("/u/s/a.json".into())),
        ]
        .into();
        let said = |layout: &Layout| {
            Answers::of(Vec::new(), vec![pair("/u/s", "/p")]).spelled(
                Path::new("/h"),
                layout,
                &|at| Path::new("/u").join(at),
            )
        };
        let (_, kept) = said(&layout).unwrap();
        assert!(kept.contains(&pair("/h/s/a.json", "/p/a.json")), "{kept:?}");
        assert!(!kept.iter().any(|(named, _)| named.contains('*')));
        layout.insert("s/a*".to_owned(), Here::Link("/u/s/a*".into()));
        assert!(said(&layout).is_err());
    }

    /// A directory of the home's own with very many links is said in no time, and each looked up.
    #[test]
    fn a_directory_of_very_many_is_said_at_once() {
        let many = 20_000;
        let mut layout: Layout = [("s".to_owned(), Here::Open)].into();
        for number in 0..many {
            let here = match number % 10 {
                0 => Here::Own,
                _ => Here::Link(format!("/u/s/{number}").into()),
            };
            layout.insert(format!("s/{number}"), here);
        }
        let from = std::time::Instant::now();
        for (named, pairs) in [("/u/creds", 2), ("/u/s", 1 + many / 10 * 9)] {
            let (_, kept) = Answers::of(Vec::new(), vec![pair(named, "/p")])
                .spelled(Path::new("/h"), &layout, &|at| Path::new("/u").join(at))
                .unwrap();
            assert_eq!(kept.len(), pairs, "{named}");
            let all = Answers::of(Vec::new(), kept);
            for number in 0..many {
                let found = all.0.answer(&format!("/h/s/{number}"));
                let wanted = (named == "/u/s" && number % 10 != 0).then(|| format!("/p/{number}"));
                assert_eq!(found.map(|(one, _)| one), wanted);
            }
        }
        assert!(from.elapsed().as_secs() < 10, "{:?}", from.elapsed());
    }
}
