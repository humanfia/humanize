//! A path as the system judges it, and what such paths are compared by.
//!
//! A Mac finds one thing by many paths: by any case of a name and either form of its accents, by
//! the volume it is on, and by its number. It judges a program by one of them. So a path is turned
//! into that one where it comes in, and [`Judged`] is what each comparison takes. On every other
//! system a path is judged as it is said.
//!
//! `packages/coganchor/src/fence/judged.rs` and
//! `packages/hmz-daemon/src/harness/composing/judged.rs` are one text, as are the `told.rs` beside
//! them, and a test of the daemon's holds them to that: mend both.

use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};

use unicode_normalization::UnicodeNormalization;

/// Where a Mac has each thing by its number.
const NUMBERS: &str = "/.vol/";

/// An absolute path as the system judges it, no link of it followed. Two are equal where they
/// are of one thing, or would be of one that is not there yet.
#[derive(Clone, Debug)]
pub(crate) struct Judged {
    said: String,
    at: String,
    /// `at`, each name as its volume compares it with another.
    key: String,
    /// How much of `at` is there, by the names it has there.
    there: usize,
    /// The volume of what is not there yet.
    volume: Volume,
    /// Whether the system said by what path it judges it.
    is_told: bool,
    /// Whether it is of this machine, and this one asks: of any other it is as it is said.
    is_asked: bool,
}

/// What is known of how a volume compares names. Where that is not enough to tell, a rule that
/// keeps is of every name that may be one with its own, and a grant of none but its own.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Volume {
    /// Whether it finds a name in any case, where it says.
    folds: Option<bool>,
    kind: Kind,
}

/// What a volume is of, as far as that says what it takes for one.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Kind {
    /// Each form of an accent is one.
    Apfs,
    /// The same, by a table of its own, which knows no letter that is newer.
    Hfs,
    /// Nobody knows whether two forms of an accent are one: what is mounted from elsewhere may keep
    /// both.
    Other,
}

impl Kind {
    /// By the name that a Mac has for what a volume is of, which ends in NUL.
    #[cfg(any(test, target_os = "macos"))]
    fn named(name: &[libc::c_char]) -> Self {
        let name = name.iter().flat_map(|one| one.to_ne_bytes());
        let name: Vec<u8> = name.take_while(|one| *one != 0).collect();
        match &name[..] {
            b"apfs" => Self::Apfs,
            b"hfs" => Self::Hfs,
            _ => Self::Other,
        }
    }
}

impl Volume {
    /// One that takes no two names for one.
    const EXACT: Self = Self {
        folds: Some(false),
        kind: Kind::Other,
    };
}

impl Judged {
    /// An absolute path of this machine, with no `..` in it. Of the directories of it that are
    /// there the system is asked; what is beneath them stays as it is said.
    pub(crate) fn of(said: &str) -> Self {
        if !asks() {
            return Self::elsewhere(said);
        }
        #[cfg(test)]
        return told::once(said, Self::asked);
        #[cfg(not(test))]
        Self::asked(said)
    }

    fn asked(said: &str) -> Self {
        let path = Path::new(said);
        let (found, rest) = (path.ancestors())
            .find_map(|at| Some((found(at)?, path.strip_prefix(at).ok()?)))
            .unwrap_or_else(|| (PathBuf::from("/"), path.strip_prefix("/").unwrap_or(path)));
        let mut is = Self {
            said: said.to_owned(),
            at: String::new(),
            key: String::new(),
            there: 0,
            volume: Volume::EXACT,
            is_told: is_one(&found, path, rest),
            is_asked: true,
        };
        let mut at = PathBuf::from("/");
        for name in found.iter().skip(1) {
            is.push(&name.to_string_lossy(), volume(&at).folds);
            at.push(name);
        }
        is.there = is.at.len();
        // What is not there yet will be of the volume it is made on.
        if rest.iter().next().is_some() {
            is.volume = volume(&at);
        }
        let folded = is.volume.folds;
        for (index, name) in rest.iter().enumerate() {
            let name = name.to_string_lossy();
            let same = |one: &String| compared(one, folded) == compared(&name, folded);
            let own = (index == 0).then(|| named(&at.join(&*name))).flatten();
            let own = own.filter(same);
            is.push(own.as_deref().unwrap_or(&name), folded);
            if own.is_some() {
                is.there = is.at.len();
            }
        }
        if is.at.is_empty() {
            (is.at, is.key) = ("/".to_owned(), "/".to_owned());
        }
        is.is_told &= !is.at.starts_with(NUMBERS);
        is
    }

    /// Puts a name beneath it, of a volume that `folds` names, or does not say.
    fn push(&mut self, name: &str, folds: Option<bool>) {
        for (path, name) in [
            (&mut self.at, name),
            (&mut self.key, &compared(name, folds)),
        ] {
            path.push('/');
            path.push_str(name);
        }
    }

    /// One of another machine, which alone knows by what other paths it finds anything.
    pub(crate) fn elsewhere(said: &str) -> Self {
        Self {
            said: said.to_owned(),
            at: said.to_owned(),
            key: said.to_owned(),
            there: said.len(),
            volume: Volume::EXACT,
            is_told: true,
            is_asked: false,
        }
    }

    /// `rest` beneath it, of which nothing is asked.
    pub(crate) fn join(&self, rest: &str) -> Self {
        let volume = match self.is_asked {
            true => volume(Path::new(&self.at)),
            false => Volume::EXACT,
        };
        let named = |at: &str, rest: &str| format!("{}/{rest}", at.trim_end_matches('/'));
        let key = match self.is_asked {
            true => compared(rest, volume.folds),
            false => rest.to_owned(),
        };
        Self {
            said: named(&self.said, rest),
            at: named(&self.at, rest),
            key: named(&self.key, &key),
            there: self.there,
            volume,
            is_told: self.is_told,
            is_asked: self.is_asked,
        }
    }

    /// The path the system judges it by.
    pub(crate) fn at(&self) -> &str {
        &self.at
    }

    /// What a rule on it is said by, where that which compares it may not know one form of an accent
    /// for the other, as a volume does: the path it is judged by, and the names that are not there
    /// yet in either form, but where something is there by that form alone, which is another. A rule
    /// that gives it is said by a form only where its volume surely takes both for one; one that
    /// keeps it by each way to write a sharp s too that its volume may take for one.
    pub(crate) fn forms(&self, is_kept: bool) -> Vec<String> {
        let (there, rest) = self.at.split_at(self.there.min(self.at.len()));
        let mut all = vec![self.at.clone()];
        if !self.is_asked {
            return all;
        }
        let rests = match is_kept && self.volume.folds != Some(false) {
            true => sharpened(rest),
            false => vec![rest.to_owned()],
        };
        // Where its own name is not there, what is there by the other form is another.
        let is_other = |rest: &str| {
            let first = rest.trim_start_matches('/').split('/').next();
            let at = first.map(|first| Path::new(there).join(first));
            at.and_then(|at| named(&at)).is_some()
        };
        for rest in rests {
            let forms: [String; 2] = [rest.nfc().collect(), rest.nfd().collect()];
            let own = plainly(&rest, self.volume);
            for form in forms {
                let one = format!("{there}{form}");
                let is_one = (is_kept || plainly(&form, self.volume) == own) && !is_other(&form);
                if !all.contains(&one) && is_one {
                    all.push(one);
                }
            }
        }
        all
    }

    /// Whether a rule that keeps it can be said by all that [`Self::forms`] is to say it by: of a name
    /// that is not there yet, and has many a sharp s, those are too many.
    pub(crate) fn is_sayable(&self) -> bool {
        let (_, rest) = self.at.split_at(self.there.min(self.at.len()));
        self.volume.folds == Some(false) || ways(rest) <= WAYS
    }

    /// The path it came in as.
    pub(crate) fn said(&self) -> &str {
        &self.said
    }

    /// Whether it is `root`, or beneath it.
    pub(crate) fn is_under(&self, root: &Self) -> bool {
        holds(&root.key, &self.key)
    }

    /// Whether it is surely `root`, or beneath it, as a grant of that has to be one of it. Two names
    /// that are both there are one only where they are the same. Of the others it is sure where the
    /// volume of what is not there is known to take them for one; where that does not fold names,
    /// one that is there and one that is not are two.
    pub(crate) fn is_granted_by(&self, root: &Self) -> bool {
        let is_one = |((one, is_there), (other, is_other_there)): ((&str, bool), (&str, bool))| {
            let folding = |volume: Volume| (volume.folds == Some(true)).then_some(volume);
            let volume = match (is_there, is_other_there) {
                (true, true) => None,
                (false, false) => (self.volume == root.volume).then_some(root.volume),
                (false, true) => folding(root.volume),
                (true, false) => folding(self.volume),
            };
            let is_same = |volume| plainly(one, volume) == plainly(other, volume);
            one == other || volume.is_some_and(is_same)
        };
        self.is_under(root) && root.names().zip(self.names()).all(is_one)
    }

    /// Whether it is surely `other` itself.
    pub(crate) fn is_surely(&self, other: &Self) -> bool {
        self.depth() == other.depth() && self.is_granted_by(other)
    }

    /// Each name of it, and whether that is there.
    fn names(&self) -> impl Iterator<Item = (&str, bool)> {
        let mut end = 0;
        let names = self.at.split('/').map(move |name| {
            end += name.len() + 1;
            (name, end <= self.there + 1)
        });
        names.filter(|(name, _)| !name.is_empty())
    }

    /// The names of it beneath `root`, where it is that or beneath it.
    pub(crate) fn beneath(&self, root: &Self) -> Option<Vec<&str>> {
        let names = self.at.split('/').filter(|one| !one.is_empty());
        self.is_under(root)
            .then(|| names.skip(root.depth()).collect())
    }

    /// How many names deep it is.
    pub(crate) fn depth(&self) -> usize {
        self.key.split('/').filter(|one| !one.is_empty()).count()
    }

    /// Whether the system tells by what path it judges it, and not its number alone, nor a path
    /// that is none of its own.
    pub(crate) fn is_told(&self) -> bool {
        self.is_told
    }

    /// Where it came in by way of a volume the system does not judge it on, as a Mac's users are
    /// found at `/System/Volumes/Data/Users` and judged at `/Users`: that volume and each
    /// directory above it but `/`. What is carved out there holds what is asked for by way of it.
    pub(crate) fn way(&self) -> Vec<Self> {
        let names: Vec<&str> = self.said.split('/').filter(|one| !one.is_empty()).collect();
        let is = |at: usize, name: &str| {
            names
                .get(at)
                .is_some_and(|one| compared(one, Some(true)) == name)
        };
        if !(self.is_asked && names.len() > 3 && is(0, "system") && is(1, "volumes")) {
            return Vec::new();
        }
        let way = (1..=3).map(|to| Self::of(&format!("/{}", names[..to].join("/"))));
        let way: Vec<Self> = way.collect();
        match way.last().is_some_and(|volume| self.is_under(volume)) {
            true => Vec::new(),
            false => way,
        }
    }
}

impl PartialEq for Judged {
    fn eq(&self, other: &Self) -> bool {
        self.key == other.key
    }
}

impl Eq for Judged {}

impl Hash for Judged {
    fn hash<H: Hasher>(&self, state: &mut H) {
        self.key.hash(state);
    }
}

/// What the levels of a fence are read off: its paths, each judged once.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Levels {
    /// Each path, whether it grants, and the level it gives or holds to: nothing, reading or
    /// writing. The shallowest first, and at one depth a carve-out before a grant.
    over: Vec<(Judged, bool, usize)>,
}

impl Levels {
    /// Of what is kept out of reach and kept to reading, and what is granted to read and to write.
    pub(crate) fn of(
        (deny, keep): (Vec<Judged>, Vec<Judged>),
        (read, write): (Vec<Judged>, Vec<Judged>),
    ) -> Self {
        let all = [
            (deny, false, 0),
            (keep, false, 1),
            (read, true, 1),
            (write, true, 2),
        ];
        let over = all.into_iter().flat_map(|(roots, grants, level)| {
            let roots = roots.into_iter();
            roots.map(move |root| (root, grants, level))
        });
        let mut over: Vec<_> = over.collect();
        over.sort_by_key(|(is, grants, _)| (is.depth(), *grants));
        Self { over }
    }

    fn add(&mut self, one: (Judged, bool, usize)) {
        let place = (one.0.depth(), one.1);
        let after = |(is, grants, _): &(Judged, bool, usize)| (is.depth(), *grants) <= place;
        self.over.insert(self.over.partition_point(after), one);
    }

    /// Grants `root` to `level`.
    pub(crate) fn grant(&mut self, root: &Judged, level: usize) {
        self.add((root.clone(), true, level));
    }

    /// Carves `root` out, held to `level`.
    pub(crate) fn carve(&mut self, root: &Judged, level: usize) {
        self.add((root.clone(), false, level));
    }

    /// Whether `path` is surely itself granted to write.
    pub(crate) fn writes(&self, path: &Judged) -> bool {
        let mut over = self.over.iter();
        over.any(|(is, grants, level)| *grants && *level == 2 && path.is_surely(is))
    }

    /// The level of `path`: 0 for nothing, 1 for reading and 2 for writing. By the paths it is at or
    /// beneath, the shallowest first, each grant raising it and each carve-out holding it down.
    /// Nothing, once anything is carved out, where the system does not say by what it judges that
    /// or `path`.
    pub(crate) fn rank(&self, path: &Judged) -> usize {
        let mut cuts = self.over.iter().filter(|(_, grants, _)| !grants);
        if cuts.any(|(cut, ..)| !(path.is_told() && cut.is_told())) {
            return 0;
        }
        let over = self.over.iter().filter(|(root, grants, _)| match grants {
            true => path.is_granted_by(root),
            false => path.is_under(root),
        });
        read(over, 0)
    }

    /// The most that `path` may be had at, where that which it is asked of knows none of its other
    /// names: no carve-out holds it down but one that is surely of it. What is to have less than
    /// this is carved out itself.
    pub(crate) fn most(&self, path: &Judged) -> usize {
        let over = self.over.iter();
        read(over.filter(|(root, ..)| path.is_granted_by(root)), 0)
    }

    /// The level of `path` for who asks for it by that path: what came by way of a volume is held
    /// to what is carved out on that way too ([`Judged::way`]), but beneath a grant that is said by
    /// that way itself.
    pub(crate) fn asked(&self, path: &Judged) -> usize {
        let (is, way) = (self.rank(path), path.way());
        if way.is_empty() {
            return is;
        }
        let said = |one: &Judged| compared(&one.said, Some(true));
        let by = said(path);
        let over = self.over.iter().filter(|(root, grants, _)| {
            let is_again = || path.is_granted_by(root) && holds(&said(root), &by);
            way.contains(root) || *grants && is_again()
        });
        let mut over: Vec<_> = over.collect();
        let depth = |one: &str| one.split('/').filter(|name| !name.is_empty()).count();
        over.sort_by_key(|(root, grants, _)| (depth(&root.said), *grants));
        is.min(read(over.into_iter(), 2))
    }

    pub(crate) fn allows(&self, path: &Judged, write: bool) -> bool {
        self.rank(path) >= if write { 2 } else { 1 }
    }
}

/// The level that is left of `from` once each of `over` is read, in order.
fn read<'a>(over: impl Iterator<Item = &'a (Judged, bool, usize)>, from: usize) -> usize {
    over.fold(from, |level, (_, grants, given)| match grants {
        true => level.max(*given),
        false => level.min(*given),
    })
}

/// A path as a Mac may take it for another, where that is all there is to tell by: with the names
/// of it in one case and one form, and not by way of the volume of its users.
pub(crate) fn folded(path: &str) -> String {
    taken(path, true)
}

/// The same, its names in one case only where the volume `folds` them.
pub(crate) fn taken(path: &str, folds: bool) -> String {
    const USERS: &str = "/system/volumes/data";
    let path = compared(path, Some(folds));
    let way = path.get(..USERS.len());
    let is_way = way.is_some_and(|way| way.eq_ignore_ascii_case(USERS));
    match path.get(USERS.len()..).filter(|_| is_way) {
        Some("") => "/".to_owned(),
        Some(rest) if rest.starts_with('/') => rest.to_owned(),
        _ => path,
    }
}

/// A name as a volume surely has it: two that come to one are one there. An APFS that folds names
/// has in one case what has had one other case since before there was any; of others that is known of
/// the letters of ASCII alone.
fn plainly(name: &str, volume: Volume) -> String {
    let is_folded = volume.folds == Some(true);
    if name.is_ascii() {
        return match is_folded {
            true => name.to_ascii_lowercase(),
            false => name.to_owned(),
        };
    }
    let name: String = match volume.kind {
        Kind::Apfs => name.nfd().collect(),
        Kind::Hfs => parted(name),
        Kind::Other => name.to_owned(),
    };
    let lower = |one: char| {
        let mut all = one.to_lowercase();
        let lower = all.next().filter(|_| all.next().is_none());
        let is_old = u32::from(one) < 0x530;
        let is_simple = |lower: &char| {
            let fold = caseless::default_case_fold_str(one.encode_utf8(&mut [0; 4]));
            fold.chars().eq([*lower])
        };
        lower.filter(|_| is_old).filter(is_simple).unwrap_or(one)
    };
    match (is_folded, volume.kind) {
        (true, Kind::Apfs) => name.chars().map(lower).collect(),
        (true, _) => name.to_ascii_lowercase(),
        (false, _) => name,
    }
}

/// A name with its accents apart, of those letters alone that HFS+ has had apart in each of its
/// tables: of Latin, of Cyrillic, of Japanese and of Korean.
fn parted(name: &str) -> String {
    let mut all = String::new();
    for one in name.chars() {
        match one {
            '\u{c0}'..='\u{17f}'
            | '\u{401}'
            | '\u{403}'
            | '\u{407}'
            | '\u{40c}'
            | '\u{40e}'
            | '\u{419}'
            | '\u{439}'
            | '\u{451}'
            | '\u{453}'
            | '\u{457}'
            | '\u{45c}'
            | '\u{45e}'
            | '\u{304c}'..='\u{30fe}'
            | '\u{ac00}'..='\u{d7a3}' => all.extend(std::iter::once(one).nfd()),
            _ => all.push(one),
        }
    }
    all
}

/// By how many ways to write its sharp s a path may be said, which are those of five of them.
const WAYS: usize = 243;

/// A path in parts: each run of the letter s, with how long it is where a sharp one is the two that
/// a volume may take it for, and what is between those, which has none.
fn runs(path: &str) -> Vec<(String, usize)> {
    let mut all: Vec<(String, usize)> = Vec::new();
    for one in path.chars() {
        let long = match one {
            's' | 'S' => 1,
            '\u{df}' | '\u{1e9e}' => 2,
            _ => 0,
        };
        match all.last_mut().filter(|last| (last.1 > 0) == (long > 0)) {
            Some(last) => {
                last.0.push(one);
                last.1 += long;
            }
            None => all.push((one.to_string(), long)),
        }
    }
    all
}

/// How many ways there are to write a run of the letter s with sharp ones, each in either case.
fn many(long: usize) -> usize {
    let next = |(last, now): (usize, usize), _| (now, now.saturating_add(last.saturating_mul(2)));
    (1..long).fold((1, 1), next).1
}

/// A path by every way to write a sharp s, which has one letter in either case and is two without;
/// of more ways than [`WAYS`] as it is alone.
fn sharpened(path: &str) -> Vec<String> {
    fn written(head: &str, long: usize, all: &mut Vec<String>) {
        if long == 0 {
            all.push(head.to_owned());
            return;
        }
        written(&format!("{head}s"), long - 1, all);
        for one in ["\u{df}", "\u{1e9e}"].iter().filter(|_| long > 1) {
            written(&format!("{head}{one}"), long - 2, all);
        }
    }
    if ways(path) > WAYS {
        return vec![path.to_owned()];
    }
    let mut all = vec![String::new()];
    for (part, long) in runs(path) {
        let mut each = Vec::new();
        match long {
            0 | 1 => each.push(part),
            _ => written("", long, &mut each),
        }
        let longer = |head: &String| -> Vec<String> {
            let each = each.iter();
            each.map(|part| format!("{head}{part}")).collect()
        };
        all = all.iter().flat_map(longer).collect();
    }
    all
}

/// How many [`sharpened`] comes to.
fn ways(path: &str) -> usize {
    let runs = runs(path).into_iter();
    runs.fold(1, |all, (_, long)| all.saturating_mul(many(long)))
}

/// A name as a volume compares it with another: with its accents in one form, and, but where the
/// volume says that it does not fold names, in one case.
fn compared(name: &str, folds: Option<bool>) -> String {
    if name.is_ascii() {
        return match folds {
            Some(false) => name.to_owned(),
            _ => name.to_ascii_lowercase(),
        };
    }
    let name: String = name.nfd().collect();
    match folds {
        Some(false) => name,
        _ => caseless::default_case_fold_str(&name).nfd().collect(),
    }
}

/// Whether `path` is `root`, or beneath it, both by names that are compared as they are.
fn holds(root: &str, path: &str) -> bool {
    let rest = path.strip_prefix(root.trim_end_matches('/'));
    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
}

/// Whether what the system said of `path` without `rest` is a path that may be of it.
fn is_one(found: &Path, path: &Path, rest: &Path) -> bool {
    let asked = path.ancestors().nth(rest.iter().count());
    let folded = |one: &Path| folded(&one.to_string_lossy());
    let is_numbered = path.starts_with(NUMBERS);
    found.is_absolute() && (is_numbered || asked.is_some_and(|one| folded(one) == folded(found)))
}

/// Whether this system has a thing by more paths than one, and judges it by one of them.
pub(crate) fn asks() -> bool {
    #[cfg(test)]
    if told::with(|_| ()).is_some() {
        return true;
    }
    cfg!(target_os = "macos")
}

/// The path the system judges the directory `at` by, or what is there by its number; `None` where
/// that is no directory, is reached through a link, or may not be opened.
fn found(at: &Path) -> Option<PathBuf> {
    #[cfg(test)]
    if let Some(is) = told::with(|disk| disk.found(at)) {
        return is;
    }
    system::found(at)
}

/// The name that the directory of `at`, which has no link on the way, has for what is there.
fn named(at: &Path) -> Option<String> {
    #[cfg(test)]
    if let Some(is) = told::with(|disk| disk.named(at)) {
        return is;
    }
    system::named(at)
}

/// What is known of the volume that the directory `at` is on.
fn volume(at: &Path) -> Volume {
    #[cfg(test)]
    if let Some(is) = told::with(|disk| disk.volume(at)) {
        return is;
    }
    system::volume(at)
}

#[cfg(target_os = "macos")]
mod system {
    use std::ffi::{CStr, CString};
    use std::os::unix::ffi::OsStrExt;
    use std::path::{Path, PathBuf};

    use nix::fcntl::{FcntlArg, OFlag, fcntl, open};
    use nix::sys::stat::Mode;

    use super::{Kind, Volume};

    pub(super) fn found(at: &Path) -> Option<PathBuf> {
        let opened = |how: i32| {
            let how = how | libc::O_NOFOLLOW_ANY | libc::O_CLOEXEC;
            open(at, OFlag::from_bits_retain(how), Mode::empty()).ok()
        };
        let by_number = at
            .as_os_str()
            .as_bytes()
            .starts_with(super::NUMBERS.as_bytes());
        // A file by its number alone: to open a pipe or a device is to do something to it.
        let is_file = || by_number && at.symlink_metadata().is_ok_and(|seen| seen.is_file());
        let held = opened(libc::O_SEARCH | libc::O_DIRECTORY);
        let held = held.or_else(|| opened(is_file().then_some(libc::O_RDONLY)?));
        let mut is = PathBuf::new();
        fcntl(held?, FcntlArg::F_GETPATH(&mut is)).ok()?;
        Some(is)
    }

    pub(super) fn named(at: &Path) -> Option<String> {
        /// What `getattrlist` fills in for `ATTR_CMN_NAME`: the name is at `name.attr_dataoffset`
        /// from `name`, and ends in NUL.
        #[repr(C, packed(4))]
        struct Said {
            length: u32,
            name: libc::attrreference_t,
            held: [u8; 1024],
        }
        let at = CString::new(at.as_os_str().as_bytes()).ok()?;
        // SAFETY: both are of integers alone, for which zeroes are a value.
        let (mut asked, mut said): (libc::attrlist, Said) = unsafe { std::mem::zeroed() };
        asked.bitmapcount = libc::ATTR_BIT_MAP_COUNT;
        asked.commonattr = libc::ATTR_CMN_NAME;
        // SAFETY: `at` ends in NUL, and the call writes no more than the size it is given.
        let got = unsafe {
            libc::getattrlist(
                at.as_ptr(),
                (&raw mut asked).cast(),
                (&raw mut said).cast(),
                std::mem::size_of::<Said>(),
                libc::FSOPT_NOFOLLOW,
            )
        };
        let name = said.name;
        let from = usize::try_from(name.attr_dataoffset).ok()?;
        let from = from.checked_sub(std::mem::size_of::<libc::attrreference_t>())?;
        let name = said.held.get(from..)?;
        let name = CStr::from_bytes_until_nul(name).ok()?.to_str().ok()?;
        (got == 0 && !name.is_empty() && !name.contains('/')).then(|| name.to_owned())
    }

    pub(super) fn volume(at: &Path) -> Volume {
        let Ok(at) = CString::new(at.as_os_str().as_bytes()) else {
            let (folds, kind) = (None, Kind::Other);
            return Volume { folds, kind };
        };
        // SAFETY: `at` is a string that ends in NUL, and lives through the call.
        let folds = match unsafe { libc::pathconf(at.as_ptr(), libc::_PC_CASE_SENSITIVE) } {
            0 => Some(true),
            1 => Some(false),
            _ => None,
        };
        // SAFETY: it is of integers alone, for which zeroes are a value.
        let mut seen: libc::statfs = unsafe { std::mem::zeroed() };
        // SAFETY: `at` ends in NUL, and `seen` is what the call fills in.
        let is_seen = unsafe { libc::statfs(at.as_ptr(), &raw mut seen) } == 0;
        let kind = match is_seen {
            true => Kind::named(&seen.f_fstypename),
            false => Kind::Other,
        };
        Volume { folds, kind }
    }
}

#[cfg(not(target_os = "macos"))]
mod system {
    use std::path::{Path, PathBuf};

    pub(super) fn found(_: &Path) -> Option<PathBuf> {
        None
    }

    pub(super) fn named(_: &Path) -> Option<String> {
        None
    }

    pub(super) fn volume(_: &Path) -> super::Volume {
        super::Volume::EXACT
    }
}

#[cfg(test)]
#[path = "told.rs"]
pub(crate) mod told;
