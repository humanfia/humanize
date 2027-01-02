//! What a Mac would say of a tree, put in its place for a test on any system, and rules of random
//! paths in one, each said as on disk and by any other of its names.

use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::ffi::{OsStr, OsString};
use std::path::{Path, PathBuf};

use unicode_normalization::UnicodeNormalization;

use super::{Judged, Kind, Volume as Compares, compared};

/// Where the tree is found by its volume too.
pub(crate) const VOLUME: &str = "/System/Volumes/Data";

thread_local! {
    static DISK: RefCell<Option<Disk>> = const { RefCell::new(None) };
}

/// What a volume takes for one name.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) enum Finds {
    /// Every case of it, a sharp s by any of its ways, and each form of an accent, as APFS.
    Folded,
    /// Every case of it that is one letter for one, and each form of an accent, by a table of its
    /// own, as HFS+.
    Simply,
    /// Every case of the letters of ASCII, as what is mounted from elsewhere.
    Letters,
    /// Each form of an accent, as an APFS that tells cases apart.
    Cased,
    /// That name alone, as what is mounted from elsewhere.
    Exact,
}

impl Finds {
    fn by(self, name: &str) -> String {
        match self {
            Self::Folded => compared(name, Some(true)),
            Self::Simply => {
                let parted = name.chars().flat_map(|one| match one {
                    '\u{c0}'..='\u{17f}' => one.to_string().nfd().collect(),
                    _ => vec![one],
                });
                parted.map(|one| self.lower(one)).collect()
            }
            Self::Letters => name.to_ascii_lowercase(),
            Self::Cased => compared(name, Some(false)),
            Self::Exact => name.to_owned(),
        }
    }

    /// A letter in the one case that it finds both by, where that is one letter too.
    pub(crate) fn lower(self, one: char) -> char {
        let is_folded = match self {
            Self::Folded => one != '\u{1e9e}',
            Self::Simply => matches!(one, 'A'..='Z' | '\u{c0}'..='\u{17f}' | '\u{391}'..='\u{3a9}'
                | '\u{401}'..='\u{42f}'),
            Self::Letters => one.is_ascii(),
            Self::Cased | Self::Exact => false,
        };
        let mut all = one.to_lowercase();
        let lower = all.next().filter(|_| is_folded && all.next().is_none());
        lower.unwrap_or(one)
    }

    fn kind(self) -> Kind {
        match self {
            Self::Folded | Self::Cased => Kind::Apfs,
            Self::Simply => Kind::Hfs,
            Self::Letters | Self::Exact => Kind::Other,
        }
    }
}

/// A directory of this machine, named as `realpath` names it, as a Mac would have it.
pub(crate) struct Disk {
    pub(crate) root: PathBuf,
    /// Whether its names are found in any case, where it says.
    pub(crate) folds: Option<bool>,
    /// By what they are found.
    pub(crate) finds: Finds,
    /// A directory of it that is another volume: whether that folds, where it says, and by what it
    /// finds its names.
    pub(crate) mounted: Option<(PathBuf, Option<bool>, Finds)>,
    /// A directory, and what is said of it in place of its path.
    pub(crate) astray: Option<(PathBuf, PathBuf)>,
    /// What was judged before, of a tree that does not change.
    known: RefCell<HashMap<String, Judged>>,
    /// The names of each directory of it, by what each is found.
    names: RefCell<HashMap<PathBuf, HashMap<String, OsString>>>,
}

impl Disk {
    pub(crate) fn new(root: PathBuf, folds: Option<bool>) -> Self {
        Self {
            root,
            folds,
            finds: match folds {
                Some(false) => Finds::Cased,
                _ => Finds::Folded,
            },
            mounted: None,
            astray: None,
            known: RefCell::default(),
            names: RefCell::default(),
        }
    }

    /// The same, which finds its names otherwise than it says.
    pub(crate) fn by(self, finds: Finds) -> Self {
        Self { finds, ..self }
    }

    /// Whether the volume of the directory `at` folds names, and by what it finds them.
    fn of(&self, at: &Path) -> (Option<bool>, Finds) {
        let mounted = self.mounted.as_ref().filter(|one| at.starts_with(&one.0));
        mounted.map_or((self.folds, self.finds), |(_, folds, finds)| {
            (*folds, *finds)
        })
    }

    /// The name that the directory `at` has for what it finds by `name`.
    fn has(&self, at: &Path, name: &OsStr) -> Option<OsString> {
        let (_, finds) = self.of(at);
        let by = |one: &OsStr| finds.by(&one.to_string_lossy());
        let mut names = self.names.borrow_mut();
        let all = names.entry(at.to_owned()).or_insert_with(|| {
            let all = at.read_dir().into_iter().flatten().flatten();
            all.map(|one| (by(&one.file_name()), one.file_name()))
                .collect()
        });
        all.get(&by(name)).cloned()
    }

    pub(super) fn found(&self, at: &Path) -> Option<PathBuf> {
        let astray = self.astray.as_ref().filter(|(one, _)| one == at);
        if let Some((_, other)) = astray {
            return Some(other.clone());
        }
        let is_dir = |at: &Path| at.symlink_metadata().is_ok_and(|seen| seen.is_dir());
        let mut names: Vec<&OsStr> = at.iter().skip(1).collect();
        let way: Vec<&str> = VOLUME.split('/').skip(1).collect();
        if names.first().is_some_and(|one| same(one, way[0].as_ref())) {
            let of = names.len().min(way.len());
            if !(names.iter().zip(&way)).all(|(one, other)| same(one, other.as_ref())) {
                return None;
            }
            if names.len() <= way.len() {
                return Some(Path::new("/").join(way[..of].join("/")));
            }
            names.drain(..of);
        }
        let here = Path::new("/").join(names.iter().collect::<PathBuf>());
        let Ok(rest) = here.strip_prefix(&self.root) else {
            let is = here.canonicalize().ok();
            return is.filter(|is| *is == here && is_dir(is));
        };
        let mut is = self.root.clone();
        for name in rest {
            is.push(self.has(&is, name)?);
            is_dir(&is).then_some(())?;
        }
        Some(is)
    }

    /// Of what is no directory, or is one that cannot be opened.
    pub(super) fn named(&self, at: &Path) -> Option<String> {
        let (within, name) = (at.parent()?, at.file_name()?);
        if !at.starts_with(&self.root) {
            return None;
        }
        Some(self.has(within, name)?.to_string_lossy().into_owned())
    }

    pub(super) fn volume(&self, at: &Path) -> Compares {
        let (folds, finds) = match at.starts_with(&self.root) {
            true => self.of(at),
            false => (Some(true), Finds::Folded),
        };
        let kind = finds.kind();
        Compares { folds, kind }
    }
}

fn same(one: &OsStr, other: &OsStr) -> bool {
    let by = |one: &OsStr| Finds::Folded.by(&one.to_string_lossy());
    by(one) == by(other)
}

pub(super) fn with<T>(ask: impl FnOnce(&Disk) -> T) -> Option<T> {
    DISK.with_borrow(|disk| disk.as_ref().map(ask))
}

/// What `ask` says of a path, asked once of each in a [`Disk`].
pub(super) fn once(said: &str, ask: fn(&str) -> Judged) -> Judged {
    if let Some(is) = with(|disk| disk.known.borrow().get(said).cloned()).flatten() {
        return is;
    }
    let is = ask(said);
    with(|disk| disk.known.borrow_mut().insert(said.to_owned(), is.clone()));
    is
}

/// Holds a [`Disk`] in the place of the system for this thread.
pub(crate) struct Put;

impl Drop for Put {
    fn drop(&mut self) {
        DISK.set(None);
    }
}

pub(crate) fn put(disk: Disk) -> Put {
    DISK.set(Some(disk));
    Put
}

/// Directories in `within`, and a file for each name with an extension, as a Mac would have them, or
/// has them; `folds` counts where it is none.
pub(crate) fn tree(
    within: &Path,
    folds: Option<bool>,
    all: &[&str],
) -> (tempfile::TempDir, String, Option<Put>) {
    let held = tempfile::tempdir_in(within).unwrap();
    let root = held.path().canonicalize().unwrap();
    for one in all.iter().map(|one| root.join(one)) {
        if one.extension().is_none() {
            std::fs::create_dir_all(one).unwrap();
            continue;
        }
        std::fs::create_dir_all(one.parent().unwrap()).unwrap();
        std::fs::write(one, "held").unwrap();
    }
    let at = root.to_str().unwrap().to_owned();
    let is_mac = cfg!(target_os = "macos");
    (held, at, (!is_mac).then(|| put(Disk::new(root, folds))))
}

/// Random numbers, the same each time for one seed.
pub(crate) struct Random(pub(crate) u64);

impl Random {
    pub(crate) fn below(&mut self, most: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        usize::try_from(self.0 >> 33).unwrap() % most
    }

    /// Once in `of` times.
    pub(crate) fn once_in(&mut self, of: usize) -> bool {
        self.below(of) == 0
    }

    pub(crate) fn one<'a, T: ?Sized>(&mut self, all: &[&'a T]) -> &'a T {
        all[self.below(all.len())]
    }
}

/// Names of which no two are one on any volume, though some are near.
const NAMES: &[&str] = &[
    "Code",
    "src",
    "Caf\u{e9}",
    "Cafe",
    "Stra\u{df}e",
    "ix",
    "\u{131}x",
    "\u{c5}ngstrom",
];

/// A volume of a tree: whether it says that it folds names, what it finds them by, and names near to
/// others that it has beside them.
type Volume = (Option<bool>, Finds, &'static [&'static str]);

const VOLUMES: &[Volume] = &[
    (Some(true), Finds::Folded, &[]),
    (
        Some(false),
        Finds::Cased,
        &["code", "CAF\u{c9}", "Strasse", "IX"],
    ),
    (None, Finds::Cased, &["code", "CAF\u{c9}", "Strasse", "IX"]),
    (
        Some(true),
        Finds::Simply,
        &["Strasse", "\u{1f7}x", "\u{1bf}x", "\u{212b}ngstrom"],
    ),
    (
        Some(true),
        Finds::Letters,
        &["Strasse", "Cafe\u{301}", "\u{e5}ngstrom"],
    ),
    (Some(false), Finds::Exact, &["code", "Cafe\u{301}"]),
];

/// A tree, some of whose paths are there, and where a session is placed in it.
pub(crate) struct World {
    _held: tempfile::TempDir,
    pub(crate) root: String,
    pub(crate) volume: Volume,
    /// Every path of it, from its root, and whether it is there.
    pub(crate) paths: BTreeMap<String, bool>,
    pub(crate) work: String,
    pub(crate) home: String,
    pub(crate) second: String,
    _put: Option<Put>,
}

/// What is drawn, by the names one saying of it has: [`World::draws`].
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Said {
    pub(crate) rules: Vec<(String, String)>,
    pub(crate) work: String,
    pub(crate) home: String,
    pub(crate) second: String,
    /// What a CLI writes whatever the rules.
    pub(crate) state: String,
}

impl Said {
    /// The same by the volume, each path of it that `other` has so.
    pub(crate) fn by_the_ways_of(&self, other: &Self) -> Self {
        let by = |plain: &String, other: &String| {
            let is_by = other.starts_with(VOLUME) && !plain.starts_with(VOLUME);
            format!("{}{plain}", if is_by { VOLUME } else { "" })
        };
        let rules = self.rules.iter().zip(&other.rules);
        Self {
            rules: rules
                .map(|((plain, access), (other, _))| (by(plain, other), access.clone()))
                .collect(),
            work: by(&self.work, &other.work),
            home: by(&self.home, &other.home),
            second: by(&self.second, &other.second),
            state: by(&self.state, &other.state),
        }
    }

    /// Where a rule lies, by what it is said as.
    fn lies(&self, rule: &str) -> String {
        let (head, rest) = rule.split_at(rule.find('/').unwrap_or(rule.len()));
        match head {
            "." => format!("{}{rest}", self.work),
            "~" => format!("{}{rest}", self.home),
            _ => rule.to_owned(),
        }
    }
}

/// Whether `path` is `root`, or beneath it, by the very names of both.
pub(crate) fn beneath(path: &str, root: &str) -> bool {
    let rest = path.strip_prefix(root.trim_end_matches('/'));
    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
}

/// What rules come to by the names on disk alone, which nothing of what judges a path has a part in.
pub(crate) struct Plainly<'a> {
    plain: &'a Said,
    /// Each rule that is left once the later ones took away what they are of: its path as on disk,
    /// what it is said as, and what it gives.
    laid: Vec<(String, String, usize)>,
    /// What is written besides, which the rule at its path does not take back.
    written: Vec<String>,
    is_work_by_volume: bool,
}

impl<'a> Plainly<'a> {
    /// Of rules as on disk, and of the same as they are `said`.
    pub(crate) fn of(plain: &'a Said, said: &Said) -> Self {
        let rank = |access: &str| {
            ["none", "read", "write"]
                .iter()
                .position(|one| *one == access)
        };
        let laid = |is_of: fn(&str) -> bool| {
            let mut laid: Vec<(String, String, usize)> = Vec::new();
            for ((path, access), (by, _)) in plain.rules.iter().zip(&said.rules) {
                let path_of = plain.lies(path);
                if is_of(path) {
                    laid.retain(|(one, ..)| !beneath(one, &path_of));
                    laid.push((path_of, said.lies(by), rank(access).unwrap()));
                }
            }
            laid
        };
        let gives = |laid: &[(String, String, usize)], at: &str| over(laid, at).1;
        let (all, homed) = (laid(|_| true), laid(|path| !path.starts_with('.')));
        let mut written = Vec::new();
        if gives(&all, &plain.work) == 2 {
            written.push(plain.work.clone());
        }
        // With the home goes all that its user may write, which for most is for the system to say.
        if gives(&all, &plain.home) == 2 && gives(&homed, &plain.home) == 2 {
            written.push("/".to_owned());
        }
        Self {
            plain,
            laid: all,
            written,
            is_work_by_volume: said.work.starts_with(VOLUME),
        }
    }

    /// What a path of the tree may be had as: `None` where the state of a CLI, or a second directory,
    /// says so and no rule. In that state a rule does where it keeps something out of reach.
    pub(crate) fn level(&self, at: &str) -> Option<usize> {
        let (path, level) = over(&self.laid, at);
        let state = &self.plain.state;
        let is_kept = level == 0 && path != state && beneath(path, state);
        if beneath(at, &self.plain.second) || beneath(at, state) && !is_kept {
            return None;
        }
        let mut written = self.written.iter();
        let is_written = written.any(|one| beneath(at, one) && one.len() >= path.len());
        Some(if is_written { 2 } else { level })
    }

    /// And what of that where it is asked for by its volume: no more than the rules on the way give,
    /// but where one says it by that way itself.
    pub(crate) fn by_volume(&self, at: &str) -> Option<usize> {
        let (_, mut now) = over(&self.laid, "/");
        if self.written.iter().any(|one| one == "/") {
            now = 2;
        }
        let mut most = 2;
        for way in ["/System", "/System/Volumes", VOLUME] {
            let Some((.., level)) = self.laid.iter().find(|(path, ..)| path == way) else {
                continue;
            };
            most = match level.cmp(&now) {
                std::cmp::Ordering::Less => *level.min(&most),
                std::cmp::Ordering::Equal => most,
                std::cmp::Ordering::Greater => *level.max(&most),
            };
            now = *level;
        }
        for (path, said, level) in &self.laid {
            if said.len() > VOLUME.len() && said.starts_with(VOLUME) && beneath(at, path) {
                most = most.max(*level);
            }
        }
        let is_worked = self.written.contains(&self.plain.work) && beneath(at, &self.plain.work);
        if self.is_work_by_volume && is_worked {
            most = 2;
        }
        self.level(at).map(|level| level.min(most))
    }
}

/// The deepest rule that holds a path, and what it gives.
fn over<'a>(laid: &'a [(String, String, usize)], at: &str) -> (&'a str, usize) {
    let over = laid.iter().filter(|(path, ..)| beneath(at, path));
    let deepest = over.max_by_key(|(path, ..)| path.len());
    deepest.map_or(("", 0), |(path, _, level)| (path, *level))
}

impl World {
    /// One in `within`, which no fence grants for what it is. On a Mac it is as the volume there
    /// has it, and elsewhere as a Mac would.
    pub(crate) fn new(within: &Path, random: &mut Random) -> Self {
        let held = tempfile::tempdir_in(within).unwrap();
        let root = held.path().canonicalize().unwrap();
        let is_mac = cfg!(target_os = "macos");
        let volume = match is_mac || random.once_in(2) {
            true => VOLUMES[0],
            false => VOLUMES[random.below(VOLUMES.len())],
        };
        let (folds, finds, near) = volume;
        let names: Vec<&str> = NAMES.iter().chain(near).copied().collect();
        let mut paths = BTreeMap::new();
        for _ in 0..10 {
            let (mut at, mut is_there) = (String::new(), true);
            for _ in 0..=random.below(4) {
                at = format!("{at}/{}", random.one(&names));
                let is_new = !paths.contains_key(&at);
                let is_made = || is_there && !random.once_in(3);
                is_there = *paths.entry(at.clone()).or_insert_with(is_made);
                if is_there && is_new {
                    std::fs::create_dir(root.join(&at[1..])).unwrap();
                }
            }
        }
        let all: Vec<String> = paths.keys().cloned().collect();
        let mut any = || all[random.below(all.len())].clone();
        let (work, home, second) = (any(), any(), any());
        // Some of it is files.
        let is_last = |one: &String| !all.iter().any(|other| other != one && beneath(other, one));
        for one in all.iter().filter(|one| paths[*one] && is_last(one)) {
            if ![&work, &home, &second].contains(&one) && random.once_in(2) {
                let at = root.join(&one[1..]);
                std::fs::remove_dir(&at).unwrap();
                std::fs::write(at, "held").unwrap();
            }
        }
        let root_of = root.to_str().unwrap().to_owned();
        let disk = Disk::new(root, folds).by(finds);
        Self {
            _held: held,
            _put: (!is_mac).then(|| put(disk)),
            root: root_of,
            volume,
            paths,
            work,
            home,
            second,
        }
    }

    /// Whether its names are found in any case.
    fn folds(&self) -> bool {
        !matches!(self.volume.1, Finds::Cased | Finds::Exact)
    }

    /// Whether all that it takes for one is told apart from what it does not.
    pub(crate) fn is_known(&self) -> bool {
        matches!(
            self.volume,
            (Some(true), Finds::Folded, _) | (Some(false), Finds::Cased, _)
        )
    }

    /// A path of it by each form of the accents of what is not there yet that is one name with it.
    pub(crate) fn forms(&self, path: &str) -> Vec<String> {
        let (there, rest) = path.split_at(self.there(path).len());
        let by = |one: &str| self.volume.1.by(one);
        let forms: [String; 2] = [rest.nfc().collect(), rest.nfd().collect()];
        let forms = forms
            .into_iter()
            .filter(|one| one != rest && by(one) == by(rest));
        let all = [rest.to_owned()].into_iter().chain(forms);
        all.map(|one| self.at(&format!("{there}{one}"))).collect()
    }

    /// A path of it as on disk.
    pub(crate) fn at(&self, path: &str) -> String {
        format!("{}{path}", self.root)
    }

    /// What of a path of it is there.
    pub(crate) fn there<'a>(&self, path: &'a str) -> &'a str {
        let ways = path
            .match_indices('/')
            .map(|(at, _)| at)
            .chain([path.len()]);
        let there = ways.filter(|to| Path::new(&self.at(&path[..*to])).exists());
        &path[..there.max().unwrap_or(0)]
    }

    /// Names beneath a directory `above` of it by any others its volume takes for them, and is known
    /// to. Of what is not there yet, nobody knows that a sharp s is one with two.
    pub(crate) fn again(&self, random: &mut Random, above: &str, names: &str) -> String {
        let (mut at, mut said) = (above.to_owned(), String::new());
        for name in names.split('/').skip(1) {
            at = format!("{at}/{name}");
            let is_there = self.paths.get(&at) == Some(&true);
            let is_sharp = is_there && self.volume.1 == Finds::Folded;
            said.push('/');
            said.push_str(&self.respelled(random, name, is_sharp));
        }
        said
    }

    fn respelled(&self, random: &mut Random, name: &str, is_sharp: bool) -> String {
        let mut said = String::new();
        for one in name.chars() {
            let case = match self.folds() {
                true => random.below(4),
                false => 0,
            };
            match (case, one) {
                (1, '\u{df}') if is_sharp => {
                    said.push_str(random.one(&["ss", "SS", "\u{1e9e}"]));
                }
                (1, '\u{131}' | '\u{df}') => said.push(one),
                (1, one) => said.extend(one.to_uppercase()),
                (2, one) => said.extend(one.to_lowercase()),
                _ => said.push(one),
            }
        }
        let said = match (self.volume.1, random.once_in(2)) {
            (Finds::Exact, _) => said,
            (_, true) => said.nfd().collect(),
            (_, false) => said.nfc().collect(),
        };
        let is_one = self.volume.1.by(&said) == self.volume.1.by(name);
        if is_one { said } else { name.to_owned() }
    }

    /// A path of it by another name of it, by its volume where `way`.
    pub(crate) fn other(&self, random: &mut Random, path: &str, way: bool) -> String {
        let volume = if way { VOLUME } else { "" };
        format!("{volume}{}{}", self.root, self.again(random, "", path))
    }

    /// A random set of rules, each on a path as on disk, and the same with each said anyhow.
    pub(crate) fn draws(&self, random: &mut Random) -> [Said; 2] {
        let mut rules: [Vec<(String, String)>; 2] = Default::default();
        let mut add = |access: &str, two: [String; 2]| {
            for (all, path) in rules.iter_mut().zip(two) {
                all.push((path, access.to_owned()));
            }
        };
        let preset: &[(&str, &str)] = random.one(&[
            &[("/", "read")][..],
            &[("/", "read"), (".", "write")],
            &[("/", "write")],
            &[("/", "none"), (".", "write")],
        ]);
        for (path, access) in preset {
            add(access, [*path, *path].map(str::to_owned));
        }
        let all: Vec<&str> = self.paths.keys().map(String::as_str).collect();
        for _ in 0..=random.below(5) {
            let access = random.one(&["none", "read", "write"]);
            let path = random.one(&all);
            match random.below(12) {
                0 => {
                    let way = random.one(&["/System", "/System/Volumes", VOLUME]);
                    add(access, [way, way].map(str::to_owned));
                }
                1 => add(access, ["~", "~"].map(str::to_owned)),
                at @ 2..=4 => {
                    let anchor = if at == 2 { "~" } else { "." };
                    let of = if at == 2 { &self.home } else { &self.work };
                    let rest = path
                        .strip_prefix(of.as_str())
                        .filter(|one| one.starts_with('/'));
                    let rest = rest.unwrap_or("/src");
                    let again = self.again(random, of, rest);
                    add(
                        access,
                        [format!("{anchor}{rest}"), format!("{anchor}{again}")],
                    );
                }
                _ => {
                    let way = random.once_in(5);
                    add(access, [self.at(path), self.other(random, path, way)]);
                }
            }
        }
        let [plain, other] = rules;
        let state = random.one(&all);
        let mut any = |path: &str| {
            let way = random.once_in(5);
            self.other(random, path, way)
        };
        [
            Said {
                rules: plain,
                work: self.at(&self.work),
                home: self.at(&self.home),
                second: self.at(&self.second),
                state: self.at(state),
            },
            Said {
                rules: other,
                work: any(&self.work),
                home: any(&self.home),
                second: any(&self.second),
                state: any(state),
            },
        ]
    }

    /// What is asked of a fence: each path of the tree, and one beneath it, as on disk.
    pub(crate) fn asked(&self) -> BTreeSet<String> {
        let beneath = [&self.work, &self.home, &self.second].map(|one| format!("{one}/src"));
        let all = self.paths.keys().chain(&beneath);
        all.flat_map(|one| [one.clone(), format!("{one}/new")])
            .collect()
    }
}

/// A case, its rules, and the level that they give of some paths.
type Given = (
    &'static str,
    &'static [(&'static str, &'static str)],
    &'static [(&'static str, &'static str)],
);

/// What the rules give of each path, whatever each is said as: the work is in `u/code/proj`, and the
/// second directory is `u/ref`, where there is one.
pub(crate) const GIVEN: &[Given] = &[
    (
        "the work is beneath a rule said in another case",
        &[("/", "read"), ("@/u", "write"), ("@/u/CODE", "none")],
        &[("@/u/code/proj/x", "none"), ("@/u/x", "write")],
    ),
    (
        "the work is beneath a rule said by the volume",
        &[("/", "write"), ("%/u/code", "read")],
        &[("@/u/code/proj/x", "read"), ("@/u/x", "write")],
    ),
    (
        "the home is kept in another case beneath what is written",
        &[("/", "read"), ("@/u", "write"), ("@/U/ME", "none")],
        &[("@/elsewhere/x", "read"), ("@/u/me/x", "none")],
    ),
    (
        "a later rule is above the volume, and not above what is on it",
        &[("/", "write"), ("%/u/secret", "none"), ("/System", "read")],
        &[("@/u/secret/x", "none")],
    ),
    (
        "an earlier rule is above the volume",
        &[
            ("/", "read"),
            ("/System/Volumes", "none"),
            ("%/u/secret", "none"),
        ],
        &[("@/u/secret/x", "none"), ("@/u/x", "read")],
    ),
    (
        "a rule on the system's own does not hold the volume's",
        &[("/", "write"), ("/System", "read"), ("%/u/secret", "read")],
        &[("@/u/secret/x", "read"), ("@/u/x", "write")],
    ),
    (
        "what is asked for by the volume is held by a rule on that",
        &[("/", "read"), ("/System/Volumes/Data", "none")],
        &[("%/u/x", "none"), ("@/u/x", "read")],
    ),
    (
        "what is asked for by the volume is held by a rule above that",
        &[("/", "write"), ("/System/Volumes", "read")],
        &[("%/u/x", "read"), ("@/u/x", "write")],
    ),
    (
        "the later of two rules of one path decides",
        &[
            ("/", "read"),
            ("@/u/secret", "none"),
            ("@/U/SECRET", "write"),
        ],
        &[("@/u/secret/x", "write")],
    ),
    (
        "and where that gives less",
        &[
            ("/", "read"),
            ("@/U/SECRET", "write"),
            ("@/u/secret", "none"),
        ],
        &[("@/u/secret/x", "none")],
    ),
    (
        "what is asked for by the volume is given by what is said by that",
        &[("/", "write"), ("/System", "read"), ("%/u/secret", "write")],
        &[
            ("%/u/secret/x", "write"),
            ("%/u/x", "read"),
            ("@/u/x", "write"),
        ],
    ),
    (
        "and to read, where nothing is to be had on the way",
        &[
            ("/", "read"),
            ("/System/Volumes", "none"),
            ("%/U/secret", "read"),
        ],
        &[("%/u/secret/x", "read"), ("%/u/x", "none")],
    ),
    (
        "a file in another case, beside one that is near to it",
        &[("/", "read"), ("@/u", "write"), ("@/u/PRIVATE.ini", "none")],
        &[
            ("@/u/private.ini", "none"),
            ("@/u/Private.INI", "none"),
            ("@/u/pr\u{131}vate.ini", "write"),
        ],
    ),
    (
        "what is given by a name with a sharp s is given by no other, before it is there",
        &[("/", "read"), ("@/u/stra\u{df}en", "write")],
        &[("@/u/stra\u{df}en/x", "write"), ("@/u/strassen/x", "read")],
    ),
    (
        "nor takes it anything from a rule that keeps the other",
        &[
            ("/", "read"),
            ("@/u", "write"),
            ("@/u/stra\u{df}en", "none"),
            ("@/u/strassen", "write"),
        ],
        &[("@/u/stra\u{df}en/x", "none"), ("@/u/strassen/x", "write")],
    ),
    (
        "a name that folds to two letters, and is not there yet",
        &[("/", "read"), (".", "write"), ("./Stra\u{df}e", "none")],
        &[
            ("@/u/code/proj/STRA\u{1e9e}E/key", "none"),
            ("@/u/code/proj/strasse", "none"),
        ],
    ),
    (
        "a name with many a sharp s, each written in a way of its own",
        &[
            ("/", "read"),
            ("@/u", "write"),
            ("@/u/ssassbssc\u{df}d", "none"),
        ],
        &[
            ("@/u/\u{df}assb\u{1e9e}cSSd/x", "none"),
            ("@/u/SSa\u{1e9e}b\u{df}c\u{df}d/x", "none"),
            ("@/u/ssasbsscssd/x", "write"),
        ],
    ),
    (
        "and one beside another letter s",
        &[("/", "read"), ("@/u", "write"), ("@/u/asssb", "none")],
        &[
            ("@/u/a\u{df}sb/x", "none"),
            ("@/u/as\u{df}b/x", "none"),
            ("@/u/assb/x", "write"),
        ],
    ),
    (
        "what every program needs opens nothing that is kept beneath it",
        &[("/", "none"), (".", "write"), ("/usr/lib/kept", "none")],
        &[
            ("/usr/lib/kept/x", "none"),
            ("/usr/lib/x", "read"),
            ("@/u/x", "none"),
        ],
    ),
    (
        "the state of a CLI opens nothing that is kept in it",
        &[
            ("/", "none"),
            (".", "write"),
            ("@/STATE/kept", "none"),
            ("%/state/kept/given", "read"),
        ],
        &[
            ("@/state/x", "write"),
            ("@/state/kept/x", "none"),
            ("@/state/kept/given/x", "read"),
            ("@/u/x", "none"),
        ],
    ),
    (
        "a name near to another is not that one",
        &[("/", "read"), ("@/u", "write"), ("@/u/PRIVATE", "none")],
        &[
            ("@/u/private/key", "none"),
            ("@/u/pr\u{131}vate/key", "write"),
        ],
    ),
];

/// What a volume says and what it finds names by, a name that a rule gives to write before it is
/// there, another, and whether that is given too.
pub(crate) type Missing = (Option<bool>, Finds, [&'static str; 2], bool);

/// Of volumes of each kind.
pub(crate) const MISSING: &[Missing] = &[
    (
        Some(false),
        Finds::Exact,
        ["caf\u{e9}", "cafe\u{301}"],
        false,
    ),
    (
        Some(false),
        Finds::Exact,
        ["cafe\u{301}", "caf\u{e9}"],
        false,
    ),
    (None, Finds::Exact, ["caf\u{e9}", "cafe\u{301}"], false),
    (
        Some(true),
        Finds::Letters,
        ["caf\u{e9}", "cafe\u{301}"],
        false,
    ),
    (
        Some(true),
        Finds::Letters,
        ["cafe\u{301}", "caf\u{e9}"],
        false,
    ),
    (Some(true), Finds::Letters, ["\u{e9}", "\u{c9}"], false),
    (Some(true), Finds::Letters, ["Caf\u{e9}", "cAF\u{e9}"], true),
    (Some(true), Finds::Simply, ["\u{1f7}", "\u{1bf}"], false),
    (Some(true), Finds::Simply, ["\u{212b}", "\u{c5}"], false),
    (Some(true), Finds::Simply, ["\u{c5}", "\u{212b}"], false),
    (
        Some(true),
        Finds::Simply,
        ["caf\u{e9}", "cafe\u{301}"],
        true,
    ),
    (Some(true), Finds::Simply, ["Caf\u{e9}", "CAF\u{c9}"], true),
    (
        Some(true),
        Finds::Folded,
        ["cafe\u{301}", "caf\u{e9}"],
        true,
    ),
    (Some(true), Finds::Folded, ["Caf\u{e9}", "CAF\u{c9}"], true),
    (
        Some(false),
        Finds::Cased,
        ["caf\u{e9}", "cafe\u{301}"],
        true,
    ),
    (Some(false), Finds::Cased, ["Cafe", "cafe"], false),
];

/// The tree that [`GIVEN`] is of.
pub(crate) const TREE: &[&str] = &[
    "u/code/proj",
    "u/me",
    "u/secret",
    "u/ref/kept",
    "u/private",
    "u/pr\u{131}vate",
    "u/private.ini",
    "u/pr\u{131}vate.ini",
    "elsewhere",
    "state/kept/given",
];

/// One of [`GIVEN`]'s paths: `@` is the tree, and `%` the same by its volume.
pub(crate) fn placed(root: &str, path: &str) -> String {
    let path = path.replace('%', &format!("{VOLUME}{root}"));
    path.replace('@', root)
}

pub(crate) fn said(root: &str, rules: &[(&str, &str)], second: &str) -> Said {
    let rules = rules.iter();
    Said {
        rules: rules
            .map(|(path, access)| (placed(root, path), (*access).to_owned()))
            .collect(),
        work: format!("{root}/u/code/proj"),
        home: format!("{root}/u/me"),
        second: format!("{root}/{second}"),
        state: format!("{root}/state"),
    }
}

/// A volume is of what its system has for it, by all of that name, and of no other that begins so.
#[test]
fn a_volume_is_of_the_kind_that_its_system_names() {
    for (name, kind) in [
        ("apfs\0", Kind::Apfs),
        ("apfs\0hfs\0", Kind::Apfs),
        ("hfs\0\0\0", Kind::Hfs),
        ("hfs", Kind::Hfs),
        ("apfsx\0", Kind::Other),
        ("ap\0fs", Kind::Other),
        ("APFS\0", Kind::Other),
        ("exfat\0", Kind::Other),
        ("nfs\0", Kind::Other),
        ("\0apfs\0", Kind::Other),
        ("\u{e9}\0", Kind::Other),
        ("", Kind::Other),
    ] {
        let said = name.bytes().map(|one| libc::c_char::from_ne_bytes([one]));
        assert_eq!(Kind::named(&said.collect::<Vec<_>>()), kind, "{name:?}");
    }
}

/// And so a Mac has each volume: its own, and one of each kind that was made on it.
#[cfg(all(test, target_os = "macos"))]
#[test]
fn a_volume_of_a_mac_is_of_the_kind_that_it_was_made_as() {
    let program = std::env::current_exe().unwrap();
    let within = program.ancestors().nth(2).unwrap();
    assert_eq!(super::volume(Path::new("/")).kind, Kind::Apfs);
    for (made, kind, folds) in [
        (Image::CASED, Kind::Apfs, Some(false)),
        (Image::HFS, Kind::Hfs, Some(true)),
        (Image::EXFAT, Kind::Other, None),
    ] {
        let image = Image::new(within, made);
        let is = super::volume(Path::new(&image.root()));
        assert_eq!(is.kind, kind, "{made}");
        // What one of elsewhere says of cases is its own to say.
        assert!(folds.is_none() || is.folds == folds, "{made}: {is:?}");
    }
}

/// A volume of a test's own, made as one of these.
#[cfg(all(test, target_os = "macos"))]
pub(crate) struct Image(tempfile::TempDir);

#[cfg(all(test, target_os = "macos"))]
impl Image {
    /// One that tells the cases of a name apart.
    pub(crate) const CASED: &str = "Case-sensitive APFS";
    pub(crate) const HFS: &str = "HFS+";
    pub(crate) const EXFAT: &str = "ExFAT";

    pub(crate) fn new(within: &Path, kind: &str) -> Self {
        let at = Self(tempfile::tempdir_in(within).unwrap());
        std::fs::create_dir(at.0.path().join("on")).unwrap();
        let made = [
            "create", "-quiet", "-size", "16m", "-type", "SPARSE", "-fs", kind, "-volname",
            "hmz-case", "one",
        ];
        let put = [
            "attach",
            "-quiet",
            "-nobrowse",
            "-mountpoint",
            "on",
            "one.sparseimage",
        ];
        for how in [&made[..], &put] {
            assert!(at.runs(how), "{how:?}");
        }
        at
    }

    fn runs(&self, how: &[&str]) -> bool {
        let mut runs = std::process::Command::new("/usr/bin/hdiutil");
        let runs = runs.args(how).current_dir(self.0.path());
        runs.status().is_ok_and(|one| one.success())
    }

    pub(crate) fn root(&self) -> String {
        let on = self.0.path().join("on").canonicalize().unwrap();
        on.to_str().unwrap().to_owned()
    }
}

#[cfg(all(test, target_os = "macos"))]
impl Drop for Image {
    fn drop(&mut self) {
        self.runs(&["detach", "-quiet", "-force", "on"]);
    }
}
