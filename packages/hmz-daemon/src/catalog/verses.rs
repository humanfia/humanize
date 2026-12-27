//! The places flows come from: Humanize's flowverse, those a ref names, and the user's own flows.

use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use super::Catalog;
use super::archive::opened;
use super::download::download;
use super::git;
use super::index::tags;
use super::installing::STALE;
use super::manifest::{FILE, Flowverse as Described, Manifest, read};
use super::names::{LOCAL, MINE, OFFICIAL, USER, check_name, is_name, plain, quoted, tilded};
use super::placing::{Holding, Turn, keeps_private, private, unmoved};
use super::program::{cancelled, during};
use super::scan::Skipped;
use super::source::{Source, archived, expanded, kept_at, located, name_of, stem};
use crate::epic::whole;
use crate::lifecycle::logs;
use crate::plugins::Kind;

/// Humanize's own flowverse, listed whether or not it was ever fetched.
const OFFICIAL_URL: &str = "git+https://github.com/humanfia/flowverse";

/// How a clone that is there is taken on to what its repository says now.
type Refresh = fn(git::Named, &Path, &str, Option<&str>) -> Result<(), String>;

/// The file of a flowverse's directory that keeps what its refs' repositories tag.
pub const TAGS: &str = "tags.json";

/// The directory of a flowverse's that holds the flows installed out of it.
pub const INSTALLED: &str = "installed";

/// One place flows come from.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Flowverse {
    pub name: String,
    /// Where it is, as its ref says, or "" for one that is nowhere: the user's own flows, and a
    /// directory no ref names any more.
    pub url: String,
    pub source: Option<Source>,
    /// Where its content is read: a clone, an archive or a directory.
    pub at: PathBuf,
    /// Whether there is anything there yet.
    pub fetched: bool,
    /// Whether it is always listed, and cannot be removed.
    pub fixed: bool,
    /// The directory or archive of the ref that names it, or None where none does.
    pub named_by: Option<PathBuf>,
    /// Whether that ref is a project's, in its `.hmz/flows`, and not the user's own.
    pub is_projects: bool,
}

impl Flowverse {
    /// Whether it is one of the two that hold a user's own flows.
    pub fn is_mine(&self) -> bool {
        MINE.contains(&self.name.as_str())
    }

    /// `git`, `archive` or `path`, or "" for one that is nowhere.
    pub fn kind(&self) -> &'static str {
        self.source.as_ref().map_or("", Source::kind)
    }

    /// Who named its own repository.
    fn named(&self) -> git::Named {
        match self.is_projects {
            true => git::Named::ByAuthor,
            false => git::Named::ByUser,
        }
    }

    /// Who named what its refs do: of one on this machine whoever named that, and of what was
    /// fetched its author.
    pub fn refers(&self) -> git::Named {
        match self.kind() {
            "path" => self.named(),
            _ => git::Named::ByAuthor,
        }
    }

    /// Whether anything is written into its clone that fetching it again takes back.
    pub fn is_edited(&self) -> bool {
        self.fetched && self.kind() == "git" && git::is_edited(&self.at)
    }
}

impl Catalog {
    /// The directory of one of the two places a user's own flows are.
    fn mine(&self, name: &str) -> PathBuf {
        if name == LOCAL {
            self.workspace.join(".hmz/flows")
        } else {
            self.places.flows_dir()
        }
    }

    /// The directory one flowverse is kept in: what was fetched of it, and what was installed.
    pub fn kept(&self, name: &str) -> PathBuf {
        self.places.flowverses_dir().join(name)
    }

    fn placed(&self, name: &str, url: &str, base: &Path, by: Option<&Path>) -> Flowverse {
        let source = Source::reached(url).ok();
        let at = match &source {
            Some(Source::Path(written)) => located(written, base),
            _ => {
                let kept = kept_at(name, url).unwrap_or_else(|_| name.into());
                self.places.flowverses_dir().join(kept)
            }
        };
        let fetched = match &source {
            Some(Source::Git(_)) => git::is_clone(&at),
            Some(Source::Archive(_)) => at.is_file(),
            _ => at.exists(),
        };
        Flowverse {
            name: name.to_owned(),
            url: url.to_owned(),
            source,
            at,
            fetched,
            fixed: name == OFFICIAL,
            named_by: by.map(Path::to_owned),
            is_projects: false,
        }
    }

    /// Every flowverse a ref among the user's own flows names, by name, and every such ref passed
    /// over. The user's are read before the workspace's, and the shallowest first.
    fn pointed(&self) -> (BTreeMap<String, Flowverse>, Vec<Skipped>) {
        let mut named = BTreeMap::<String, Flowverse>::new();
        let mut passed = Vec::new();
        for mine in [USER, LOCAL] {
            let mut refs = self.held(&self.mine(mine), true).refs;
            refs.sort_by_cached_key(|(at, _)| (at.components().count(), at.clone()));
            for (at, said) in refs {
                let file = name_of(&at);
                let name = stem(&file).to_owned();
                let why = if !is_name(&name) {
                    format!("{} is not a flowverse name", quoted(&name))
                } else if name == OFFICIAL || MINE.contains(&name.as_str()) {
                    format!("{name} is always a flowverse of its own; name the directory otherwise")
                } else if let Some(taken) = named.get(&name) {
                    let taken = taken.named_by.as_deref().unwrap_or(&taken.at).display();
                    format!("{taken} names a flowverse {name} already")
                } else {
                    let base = if at.is_file() { at.parent() } else { None };
                    let base = base.unwrap_or(&at);
                    let mut one = self.placed(&name, &said.url, base, Some(&at));
                    one.is_projects = mine == LOCAL;
                    named.insert(name, one);
                    continue;
                };
                passed.push(Skipped { at, why });
            }
        }
        (named, passed)
    }

    /// Every place flows come from, in the order they are offered: Humanize's own, those a ref
    /// names, those whose directory no ref names any more, and the user's own flows.
    pub fn flowverses(&self) -> Vec<Flowverse> {
        let official = self.placed(OFFICIAL, OFFICIAL_URL, &self.places.data, None);
        let mut all = vec![official];
        all.extend(self.pointed().0.into_values());
        let names: HashSet<String> = all.iter().map(|one| one.name.clone()).collect();
        let nowhere = |name: &str, at: PathBuf, mine: bool| Flowverse {
            name: name.to_owned(),
            url: String::new(),
            source: None,
            at,
            fetched: mine,
            fixed: mine,
            named_by: None,
            is_projects: false,
        };
        for at in directories(&self.places.flowverses_dir()) {
            let name = name_of(&at);
            if is_name(&name) && !names.contains(&name) && !MINE.contains(&name.as_str()) {
                all.push(nowhere(&name, at, false));
            }
        }
        all.extend(MINE.map(|name| nowhere(name, self.mine(name), true)));
        all
    }

    /// The flowverse called this, or None.
    pub fn flowverse(&self, name: &str) -> Option<Flowverse> {
        self.flowverses().into_iter().find(|one| one.name == name)
    }

    /// The places a bare name is looked for in, the nearest first: the user's own flows, then what
    /// is installed out of each flowverse. Those of a workspace are never said bare.
    pub fn nearest(&self) -> Vec<Flowverse> {
        let mut all = self.flowverses();
        all.retain(|one| one.name != LOCAL);
        all.sort_by_key(|one| one.name != USER);
        all
    }

    /// The directory the flows of one place are run from: what was installed out of it. What a
    /// flowverse merely lists is no flow to run.
    pub fn holds(&self, one: &Flowverse) -> PathBuf {
        if one.is_mine() {
            return one.at.clone();
        }
        self.kept(&one.name).join(INSTALLED)
    }

    /// Every ref to a flowverse that names none, and why.
    pub fn passed_over(&self) -> Vec<Skipped> {
        self.pointed().1
    }

    /// Who named a flowverse: `builtin`, `workspace` or `user`, or "" for the user's own flows.
    pub fn origin(&self, one: &Flowverse) -> &'static str {
        match &one.named_by {
            _ if one.is_mine() => "",
            None if one.name == OFFICIAL => "builtin",
            _ if one.is_projects => "workspace",
            _ => "user",
        }
    }

    /// Where one came from, as it may be shown.
    pub fn whence(&self, one: &Flowverse) -> String {
        if !one.is_mine() {
            return plain(&one.url);
        }
        format!("your own flows in {}", self.shown(&one.name))
    }

    fn shown(&self, name: &str) -> String {
        if name == LOCAL {
            return ".hmz/flows".to_owned();
        }
        tilded(&self.places.flows_dir())
    }

    /// The root of a flowverse's content, and what its `hmz.toml` says; or why it lists nothing.
    pub fn described(&self, one: &Flowverse) -> Result<(PathBuf, Described), String> {
        let url = plain(&one.url);
        if !one.fetched {
            return Err(format!("{} has not been fetched", one.name));
        }
        let (root, inside) = match &one.source {
            Some(Source::Git(of)) if !of.within.is_empty() => {
                let within = &of.within;
                let root = one.at.join(within);
                if !root.is_dir() {
                    return Err(format!("{url} has no directory {within}"));
                }
                (root, format!(" in {within}"))
            }
            Some(Source::Git(_)) => (one.at.clone(), String::new()),
            _ => (opened(&self.places, &one.at)?, String::new()),
        };
        if !root.join(FILE).is_file() {
            return Err(format!("{url} has no {FILE}{inside}"));
        }
        match read(&root)? {
            Manifest::Flowverse(said) => Ok((root, said)),
            Manifest::Ref(said) => Err(format!(
                "the {FILE} of {url} is a ref to a {} itself; a ref is followed once, never on to \
                 another",
                said.of
            )),
            said => Err(format!(
                "the {FILE} of {url} is a {}, not a flowverse",
                said.kind()
            )),
        }
    }

    /// Why one lists nothing, or "" where nothing is wrong: one not fetched yet has nothing wrong.
    pub fn problem(&self, one: &Flowverse) -> String {
        if one.is_mine() {
            return String::new();
        }
        if one.url.is_empty() {
            return "no ref names it any more; remove it".to_owned();
        }
        if !one.fetched && one.kind() == "path" {
            return format!("there is nothing at {}", one.at.display());
        }
        if !one.fetched {
            return String::new();
        }
        self.described(one).err().unwrap_or_default()
    }

    /// Fetches a flowverse, and names it among the user's own flows once it is known to be one.
    /// What fails leaves nothing.
    pub fn add(&self, url: &str, name: &str) -> Result<Flowverse, String> {
        let url = url.trim();
        if url.is_empty() {
            return Err("no flowverse to add".to_owned());
        }
        let source = Source::reached(url)?;
        if matches!(source, Source::Path(_)) && !expanded(url).is_absolute() {
            return Err(format!("{} is a relative path; name it whole", quoted(url)));
        }
        let name = match name {
            "" => Some(source.tail()).filter(|tail| !tail.is_empty()),
            name => Some(name.to_owned()),
        };
        let name = name.unwrap_or_else(|| "flowverse".to_owned());
        if name == OFFICIAL || MINE.contains(&name.as_str()) {
            return Err(format!("{name} is always listed; pick another name"));
        }
        check_name(&name)?;
        let kept = self.kept(&name);
        let _turn = Turn::at(&kept)?;
        if self.flowverse(&name).is_some() {
            let name = quoted(&name);
            return Err(format!("there is already a flowverse called {name}"));
        }
        let by = self.places.flows_dir().join(&name);
        if by.symlink_metadata().is_ok() {
            let by = by.display();
            return Err(format!("{by} is there already; pick another name"));
        }
        let one = self.placed(&name, url, &by, Some(&by));
        // Named first: one that is being fetched is listed as that, and fetched on where this
        // process ends meanwhile.
        let done = refers(&by, url).and_then(|()| self.fetched(&one, git::refresh));
        let done = done.and_then(|()| {
            let one = self.placed(&name, url, &by, Some(&by));
            let problem = self.problem(&one);
            if !problem.is_empty() {
                let url = plain(url);
                return Err(format!("{url} is no flowverse: {problem}"));
            }
            Ok(())
        });
        if let Err(why) = done {
            let _ = fs::remove_dir_all(&by);
            let _ = fs::remove_dir_all(&kept);
            return Err(why);
        }
        Ok(self.placed(&name, url, &by, Some(&by)))
    }

    /// Takes what a flowverse's source says now. What is installed out of it stays as it is.
    pub fn fetch(&self, name: &str) -> Result<Flowverse, String> {
        let turn = Turn::ahead(&self.kept(name))?;
        self.takes(name, turn, true)
    }

    /// Fetches a flowverse, whatever is in its clone where somebody asked for that. What its refs
    /// name is then asked for its tags as they are listed, and at once where nobody did.
    fn takes(&self, name: &str, _turn: Turn, is_asked: bool) -> Result<Flowverse, String> {
        let Some(one) = self.flowverse(name) else {
            return Err(format!("no flowverse called {}", quoted(name)));
        };
        if one.source.is_none() {
            let why = if one.is_mine() {
                format!("a directory of flows of your own, {}", self.shown(name))
            } else {
                "a flowverse nothing names any more; remove it".to_owned()
            };
            return Err(format!("{name} is {why}; there is nothing to fetch"));
        }
        // What an earlier release installed out of it is as the umask had it.
        for installed in [INSTALLED, Kind::Env.dir()] {
            for one in directories(&self.kept(name).join(installed)) {
                let _ = keeps_private(&one);
            }
        }
        let tags = self.kept(name).join(TAGS);
        if is_asked {
            self.fetched(&one, git::refresh)?;
            let _ = fs::remove_file(tags);
        } else {
            self.fetched(&one, git::refresh_unasked)?;
            tags::renews(&tags, one.refers());
        }
        Ok(self.flowverse(name).unwrap_or(one))
    }

    fn fetched(&self, one: &Flowverse, refresh: Refresh) -> Result<(), String> {
        match &one.source {
            // Said again rather than read off the clone: how to sign in may have changed.
            Some(Source::Git(of)) if one.fetched => {
                refresh(one.named(), &one.at, &of.url, of.at.as_deref())
            }
            Some(Source::Git(of)) => git::clone(one.named(), &of.url, &one.at, of.at.as_deref()),
            Some(Source::Archive(url)) => download(url, &one.at),
            _ => Ok(()),
        }
    }

    /// Fetches every flowverse, but for one whose clone somebody changed, or may have, which nobody
    /// asked to have taken back: that is logged. One that cannot be reached stays as it is, and so
    /// does what was known of the repositories its refs name. Nobody waits for it: one that
    /// somebody fetches or removes meanwhile is left to them. What stays so until its user sees to
    /// it is logged.
    pub fn fetch_every(&self) {
        for one in self.flowverses() {
            if one.source.is_some() {
                let done = during(cancelled().child_token(), || {
                    let turn = Turn::unasked(&self.kept(&one.name))?;
                    self.takes(&one.name, turn, false)
                });
                match done {
                    Err(why) if why == git::EDITED => logs(format_args!(
                        "{} is not fetched as the daemon starts: something may have been added, \
                         changed or committed in {}, which fetching it by hand may write over",
                        one.name,
                        one.at.display()
                    )),
                    Err(why) if git::is_theirs(&why) => {
                        logs(format_args!("{} was not fetched: {why}", one.name));
                    }
                    _ => {}
                }
            }
        }
    }

    /// Takes a flowverse away: the ref that names it, what was fetched and what was installed.
    /// Whether there was one.
    pub fn remove(&self, name: &str) -> Result<bool, String> {
        let place = self.kept(name);
        let _turn = Turn::ahead(&place)?;
        let Some(one) = self.flowverse(name) else {
            return Ok(false);
        };
        if one.fixed {
            return Err(format!("{name} is always here; it is not one to take away"));
        }
        if let Some(by) = &one.named_by {
            let file = if by.is_dir() {
                by.join(FILE)
            } else {
                by.clone()
            };
            match fs::remove_file(&file) {
                Err(why) if why.kind() != io::ErrorKind::NotFound => {
                    return Err(whole(&why, &file));
                }
                // What else is in its directory is somebody's own.
                _ => drop(fs::remove_dir(by)),
            }
        }
        if place.is_dir() {
            away(&place)?;
        }
        Ok(true)
    }
}

/// Moves a directory out of its place in one rename, and only then takes it away.
pub fn away(place: &Path) -> Result<(), String> {
    let holding = Holding::beside(place, STALE)?;
    let gone = holding.0.join("gone");
    fs::rename(place, &gone).map_err(|why| unmoved(&why, place, &gone))
}

/// Writes a ref to a flowverse, whole or not at all.
fn refers(by: &Path, url: &str) -> Result<(), String> {
    let holding = Holding::beside(by, STALE)?;
    let made = holding.0.join("ref");
    let url = toml_edit::Value::from(url);
    let text =
        format!("format = \"0\"\ntype = \"ref\"\n\n[ref]\nof = \"flowverse\"\nurl = {url}\n");
    let file = made.join(FILE);
    // Its user's alone: a URL may say how to sign in.
    private(&made)?;
    fs::write(&file, text).map_err(|why| whole(&why, &file))?;
    fs::rename(&made, by).map_err(|why| unmoved(&why, &made, by))
}

/// Every directory directly inside one that is not hidden, by name.
pub fn directories(at: &Path) -> Vec<PathBuf> {
    let all = at.read_dir().into_iter().flatten().flatten();
    let shown = all.filter(|one| !one.file_name().as_encoded_bytes().starts_with(b"."));
    let mut all: Vec<PathBuf> = shown.map(|one| one.path()).collect();
    all.retain(|one| one.is_dir());
    all.sort();
    all
}

/// Whether an entry of a flowverse is an archive rather than a directory.
pub fn is_archive(at: &Path) -> bool {
    !at.is_dir() && archived(&name_of(at))
}
