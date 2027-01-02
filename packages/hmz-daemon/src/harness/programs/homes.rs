//! A home of a CLI's own, which stands in for the user's while a program of it runs: what a
//! driver asked of it, and what that comes to for the controller, which builds it.

use std::cell::Cell;
use std::collections::{BTreeMap, BTreeSet};
use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use regex::Regex;
use serde_json::{Value, json};

use super::Of;
use super::program::Program;
use crate::accounts::profile::{credentials, directory};
use crate::coganchor::homes::Home as Kept;
use crate::harness::composing::Place;
use crate::harness::composing::grants::straight as unlinked;
use crate::harness::composing::judged::asks;
use crate::harness::composing::paths::{entries, judged, leads, led, made, opened, real};
use crate::harness::composing::session::{level, reads, reads_opened};
use crate::session::lock;
use crate::wire::Fault;
use crate::wire::harness::{
    Access, Account, ErrorKind, HomeCopy, HomeOpenParams, HomeOwn, HomeWriteParams, Profile,
};

/// The most that is answered of the files of a home, all together.
pub(super) const READ: u64 = 64 << 20;

pub(super) type Environment = BTreeMap<String, String>;

pub(super) struct Home {
    pub id: String,
    /// Where it is, which the controller builds it at for the first program started in it. None on
    /// another machine, where each program has one built as it starts.
    pub at: Option<String>,
    pub kept: tokio::sync::Mutex<Option<Kept>>,
    asked: HomeOpenParams,
    /// Which CLI's it is.
    profile: Arc<Profile>,
    /// The session it is of, where it is of one.
    pub of: Option<Of>,
    state: Mutex<State>,
}

#[derive(Default)]
struct State {
    said: Said,
    /// Whether a program was started in it: it is what it is from then on.
    built: bool,
    user: User,
}

/// What a driver put into it.
#[derive(Default)]
struct Said {
    own: BTreeMap<String, bool>,
    copies: BTreeMap<String, Vec<String>>,
    files: BTreeMap<String, String>,
    /// The directories to be made in the user's on another machine, as a program is started there.
    makes: BTreeSet<String>,
}

/// Who uses it.
#[derive(Default)]
enum User {
    #[default]
    Nobody,
    Starting,
    Program(Arc<Program>),
    /// It is being closed.
    Closing,
}

/// The use of a home by a program about to be started in it.
pub(super) struct Use {
    home: Arc<Home>,
    /// Whether it may have been made by now, for this program or for one before.
    made: bool,
}

impl Drop for Use {
    fn drop(&mut self) {
        let mut state = lock(&self.home.state);
        if matches!(state.user, User::Starting) {
            state.user = User::Nobody;
            state.built = self.made;
        }
    }
}

impl Use {
    pub fn home(&self) -> &Home {
        &self.home
    }

    /// Says whether the controller may have made it. Where it has not, more can be said of it.
    pub fn is_made(&mut self, made: bool) {
        self.made = made;
    }

    /// Has the home be the program's until that has ended.
    pub fn goes_to(self, program: &Arc<Program>) {
        lock(&self.home.state).user = User::Program(program.clone());
    }
}

fn wrong(why: impl Into<String>) -> Fault {
    ErrorKind::InvalidParams.fault(why)
}

/// A path relative to a home, which leads nowhere else.
fn within(path: &str) -> Result<(), Fault> {
    let odd = |name: &str| matches!(name, "" | "." | "..") || name.contains('\0');
    if path.split('/').any(odd) {
        return Err(wrong(format!("{path:?} is no path within a home")));
    }
    Ok(())
}

/// Whether a path, or a directory it is in, is what a glob says, name for name.
fn globbed(path: &str, glob: &str) -> bool {
    let (names, globs) = (path.split('/'), glob.split('/'));
    let mut names = names.map(Some).chain(std::iter::repeat(None));
    globs.into_iter().all(|glob| {
        let name = names.next().flatten();
        name.is_some_and(|name| one_globbed(name, glob))
    })
}

fn one_globbed(name: &str, glob: &str) -> bool {
    let mut said = String::from("(?s)^");
    let mut rest = glob.chars();
    while let Some(one) = rest.next() {
        match one {
            '*' => said.push_str(".*"),
            '?' => said.push('.'),
            '[' => match rest.as_str().find(']').filter(|end| *end > 0) {
                Some(end) => {
                    let (class, after) = rest.as_str().split_at(end);
                    let (not, class) = match class.strip_prefix('!') {
                        Some(class) if !class.is_empty() => ("^", class),
                        _ => ("", class),
                    };
                    let class = class.replace('\\', "\\\\").replace('[', "\\[");
                    let class = class.replace('&', "\\&").replace('~', "\\~");
                    said.push_str(&format!("[{not}{class}]"));
                    rest = after[1..].chars();
                }
                None => said.push_str("\\["),
            },
            one => said.push_str(&regex::escape(one.encode_utf8(&mut [0; 4]))),
        }
    }
    said.push('$');
    Regex::new(&said).is_ok_and(|one| one.is_match(name))
}

fn has_glob(name: &str) -> bool {
    name.contains(['*', '?', '['])
}

/// Whether two paths of a home, `*` standing for any characters within a name, may name one.
fn overlap(one: &str, other: &str) -> bool {
    let alike = |one: &str, other: &str| {
        one.split('/').count() == other.split('/').count() && globbed(one, other)
    };
    alike(one, other) || alike(other, one)
}

/// The directory a path is in, "" for the home itself, and its name there.
fn parted(path: &str) -> (&str, &str) {
    path.rsplit_once('/').unwrap_or(("", path))
}

/// What is in a home that a path with globs names.
pub(in crate::harness) fn expanded(home: &Path, path: &str) -> Vec<String> {
    let mut found = vec![String::new()];
    for glob in path.split('/') {
        let below = |at: String| {
            let names: Vec<String> = match has_glob(glob) {
                false => vec![glob.to_owned()],
                true => std::fs::read_dir(home.join(&at))
                    .into_iter()
                    .flatten()
                    .filter_map(|one| one.ok()?.file_name().into_string().ok())
                    .filter(|name| one_globbed(name, glob))
                    .collect(),
            };
            names.into_iter().map(move |name| match at.as_str() {
                "" => name,
                at => format!("{at}/{name}"),
            })
        };
        found = found.into_iter().flat_map(below).collect();
    }
    found.retain(|one| home.join(one).symlink_metadata().is_ok());
    found
}

/// A name as the glob that names it alone.
fn literally(name: &str) -> String {
    let of = |one: char| match one {
        '*' | '?' | '[' => format!("[{one}]"),
        one => one.to_string(),
    };
    name.chars().map(of).collect()
}

/// The directories a path is in, the outermost first.
fn above(path: &str) -> impl Iterator<Item = &str> {
    path.match_indices('/').map(|(end, _)| &path[..end])
}

/// The path said, or where that of an account is where it is one of its credentials.
fn answered(at: PathBuf, profile: &Profile, account: Option<&Account>) -> PathBuf {
    let theirs = account.and_then(|one| one.directory.as_ref());
    let Some(theirs) = theirs else {
        return at;
    };
    // Where a thing has more than one path, by any that leads to one of them.
    let (is, to) = (judged(&at), asks().then(|| led(&at)));
    for (real, instead) in credentials(profile) {
        let by_link = || to.as_ref()?.beneath(&led(&real));
        if let Some(rest) = is.beneath(&judged(&real)).or_else(by_link) {
            let instead = Path::new(theirs).join(instead);
            return match rest.is_empty() {
                true => instead,
                false => instead.join(rest.join("/")),
            };
        }
    }
    at
}

/// What a file of a home holds, as text. One that is there and is none is refused, and not told as
/// one that is missing: a driver would write another in its place, without what the user has in it.
pub(super) fn as_text(at: &str, held: Vec<u8>) -> Result<String, Fault> {
    String::from_utf8(held).map_err(|_| {
        let why = format!("{at} is no text in UTF-8: correct it.");
        ErrorKind::HarnessUnrecoverable.fault(why)
    })
}

/// What a file holds, or None where there is none, or it is not to be read, by where it leads. One
/// longer than `most` is refused, as is one that cannot be read or is no text.
fn text(at: &Path, most: u64, may: &dyn Fn(&File, &Path) -> bool) -> Result<Option<String>, Fault> {
    let failed = |why: std::io::Error| {
        let why = format!("{} cannot be read: {why}", at.display());
        ErrorKind::HarnessUnrecoverable.fault(why)
    };
    let Some((file, leads)) = opened(at).map_err(failed)? else {
        return Ok(None);
    };
    if !may(&file, &leads) || !file.metadata().is_ok_and(|one| one.is_file()) {
        return Ok(None);
    }
    let mut held = Vec::new();
    let mut file = file.take(most + 1);
    file.read_to_end(&mut held).map_err(failed)?;
    if held.len() as u64 > most {
        let at = at.display();
        let why = format!("With {at}, more than {READ} bytes of the home are read at once.");
        return Err(ErrorKind::TooLarge.fault(why));
    }
    as_text(&at.to_string_lossy(), held).map(Some)
}

/// Checks what a home is to be opened with, before anything is made for it.
pub(super) fn checked(asked: &HomeOpenParams, profile: &Profile) -> Result<(), Fault> {
    let bare = asked.bare == Some(true);
    let within_other = profile.home_in.as_ref().is_some_and(|one| !one.is_empty());
    let flag = profile.home_flag.as_deref().unwrap_or_default();
    let moves = match bare {
        true => !profile.home_var.is_empty(),
        false => !within_other && !(profile.home_var.is_empty() && flag.is_empty()),
    };
    if !moves {
        let why = format!("{} has no home that can be moved", profile.name);
        return Err(ErrorKind::UnsupportedOperation.fault(why));
    }
    for path in [&asked.reads, &asked.rewrites, &asked.without] {
        path.iter().flatten().try_for_each(|one| within(one))?;
    }
    for (name, to) in asked.scoped.iter().flatten() {
        within(name)?;
        if name.contains('/') || !Path::new(to).is_absolute() || to.contains('\0') {
            return Err(cannot_be(name, to));
        }
    }
    Ok(())
}

fn cannot_be(name: &str, to: &str) -> Fault {
    wrong(format!("{name:?} cannot be {to:?} in a home"))
}

/// Checks that each directory a home is to have is named straight, once it is known to be none
/// that a session may not have: by whatever name, that is refused as such.
pub(super) fn straight(asked: &HomeOpenParams) -> Result<(), Fault> {
    let mut scoped = asked.scoped.iter().flatten();
    let odd = scoped.find(|(_, to)| to.split('/').any(|one| one == ".."));
    odd.map_or(Ok(()), |(name, to)| Err(cannot_be(name, to)))
}

/// Refuses what no home of a session's can have where its CLI runs.
pub(super) fn checked_for(asked: &HomeOpenParams, profile: &Profile, of: &Of) -> Result<(), Fault> {
    if asked.account.is_some() {
        let why = "A home of a session has the account of that, and `account` says another.";
        return Err(wrong(why));
    }
    of.composer.starts()?;
    for (_, to) in asked.scoped.iter().flatten() {
        of.composer.refuses("scoped", to, &[])?;
    }
    straight(asked)?;
    if of.composer.place != Place::There {
        return Ok(());
    }
    let refused = |what: &str| {
        let why = format!("A home on another machine cannot be given {what}.");
        Err(ErrorKind::UnsupportedOperation.fault(why))
    };
    if profile.home_var.is_empty() {
        return refused("to a CLI that only a flag moves");
    }
    if asked.scoped.iter().flatten().next().is_some() {
        return refused("a directory of this one");
    }
    if asked.without.iter().flatten().any(|one| one.contains('/')) {
        return refused("a directory of the user's without all of it");
    }
    Ok(())
}

/// What the files a driver asks for hold, for a home of no session.
pub(super) fn read(
    asked: &HomeOpenParams,
    profile: &Profile,
) -> Result<BTreeMap<String, Option<String>>, Fault> {
    let account = asked.account.as_ref().and_then(Option::as_ref);
    if let Some(account) = account {
        unlinked(account, profile, None)?;
    }
    let theirs = account.and_then(|one| one.directory.as_ref());
    let theirs = theirs.map(|one| (Path::new(one), real(Path::new(one))));
    let given = account
        .and_then(|one| one.env.as_ref())
        .into_iter()
        .flatten();
    let given: BTreeMap<_, _> = given
        .map(|(name, value)| (name.clone(), Some(value.clone())))
        .collect();
    let real = directory(profile, &given);
    let moved = match given.get(&profile.home_var) {
        Some(moved) => moved.as_ref().is_some_and(|one| !one.is_empty()),
        None => std::env::var_os(&profile.home_var).is_some_and(|one| !one.is_empty()),
    };
    let outside = profile.outside.iter().flatten();
    let outside: BTreeMap<_, _> = outside.filter(|_| !moved).cloned().collect();
    let mut files = BTreeMap::new();
    let mut left = READ;
    for name in asked.reads.iter().flatten() {
        if files.contains_key(name) {
            continue;
        }
        let at = match (outside.get(name), crate::places::home()) {
            (Some(there), Some(home)) => home.join(there),
            _ => real.join(name),
        };
        let at = answered(at, profile, account);
        // One of the account's is read where it is, and through no link that was left in it.
        let within = theirs.as_ref().and_then(|(named, is)| {
            let rest = at.strip_prefix(named).ok()?;
            Some(is.join(rest))
        });
        let is_led = Cell::new(false);
        let may = |_: &File, leads: &Path| {
            let is_it = |within: &PathBuf| judged(within) == judged(leads);
            is_led.set(!within.as_ref().is_none_or(is_it));
            !is_led.get()
        };
        let held = text(&at, left, &may)?;
        if is_led.get() {
            let why = format!(
                "cannot read the selected sign-in: {} is or is in a link",
                at.display()
            );
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        left -= held.as_ref().map_or(0, |held| held.len() as u64);
        files.insert(name.clone(), held);
    }
    Ok(files)
}

/// The same for one of a session whose CLI runs here: null too where its permission keeps a file
/// from it, whatever leads there.
pub(super) fn read_for(
    asked: &HomeOpenParams,
    profile: &Profile,
    of: &Of,
) -> Result<BTreeMap<String, Option<String>>, Fault> {
    let composer = &of.composer;
    let env = composer.env();
    let moved = env
        .get(&profile.home_var)
        .is_some_and(|one| !one.is_empty());
    let outside = profile.outside.iter().flatten();
    let outside: BTreeMap<_, _> = outside.filter(|_| !moved).cloned().collect();
    let home = env.get("HOME").filter(|one| !one.is_empty());
    let home = home.map(PathBuf::from).or_else(crate::places::home);
    let own = PathBuf::from(composer.runs.home.as_deref().unwrap_or("/"));
    let sees = composer.sees(&of.own)?;
    let may = |file: &File, leads: &Path| {
        let is_own = composer.refuses_opened("reads", file, leads);
        is_own.is_ok() && reads_opened(sees.as_ref(), file, leads)
    };
    let mut files = BTreeMap::new();
    let mut left = READ;
    for name in asked.reads.iter().flatten() {
        if files.contains_key(name) {
            continue;
        }
        let at = match (outside.get(name), &home) {
            (Some(there), Some(home)) => home.join(there),
            _ => own.join(name),
        };
        // By the name the CLI has for it as well, where the account's own is in its place.
        let found = match reads(sees.as_ref(), &leads(&at)) {
            true => text(
                &answered(at, profile, composer.account.as_ref()),
                left,
                &may,
            )?,
            false => None,
        };
        left -= found.as_ref().map_or(0, |held| held.len() as u64);
        files.insert(name.clone(), found);
    }
    Ok(files)
}

impl Home {
    pub fn new(
        id: String,
        kept: Option<Kept>,
        asked: HomeOpenParams,
        (profile, of): (Arc<Profile>, Option<Of>),
    ) -> Self {
        Self {
            id,
            at: kept.as_ref().map(|one| one.at.clone()),
            kept: tokio::sync::Mutex::new(kept),
            asked,
            profile,
            of,
            state: Mutex::default(),
        }
    }

    /// Where its CLI runs.
    fn place(&self) -> Place {
        let of = self.of.as_ref();
        of.map_or(Place::Here, |one| one.composer.place)
    }

    /// Whether it is of this session.
    pub fn is_of(&self, session: &str) -> bool {
        self.of.as_ref().is_some_and(|one| one.session == session)
    }

    fn is_bare(&self) -> bool {
        self.asked.bare == Some(true)
    }

    /// Has it be used by a program about to be started, `of` a session as that is placed now, which
    /// it is by no other then.
    pub fn uses(self: &Arc<Self>, of: Option<&Of>) -> Result<Use, Fault> {
        let is_here = of.is_none_or(|one| one.composer.place.is_here());
        if is_here != self.place().is_here() {
            let why = "The home was opened where the session does not run its CLI any more.";
            return Err(ErrorKind::Conflict.fault(why));
        }
        let mut state = lock(&self.state);
        state.frees()?;
        state.user = User::Starting;
        let made = state.built;
        drop(state);
        let home = self.clone();
        Ok(Use { home, made })
    }

    /// Whether something of it is there: where the controller could not make it, nothing is.
    pub fn is_there(&self) -> bool {
        let held = self.at.as_ref().map(std::fs::read_dir);
        held.is_some_and(|held| held.is_ok_and(|mut held| held.next().is_some()))
    }

    /// Has it be used by none any more, as it is being closed.
    pub fn closes(&self) -> Result<(), Fault> {
        let mut state = lock(&self.state);
        if !matches!(state.user, User::Closing) {
            state.frees()?;
        }
        state.user = User::Closing;
        Ok(())
    }

    /// Has it be there again, as it could not be closed.
    pub fn stays(&self) {
        lock(&self.state).user = User::Nobody;
    }

    /// Makes what is to be there in the user's home, and says what else is in this one. Nothing of
    /// it is taken where some of it cannot be.
    pub fn writes(&self, mut asked: HomeWriteParams) -> Result<(), Fault> {
        let makes = asked.makes.take().unwrap_or_default();
        makes.iter().try_for_each(|one| within(one))?;
        self.carries(&asked, &makes)?;
        // Made without anybody waiting for it at the lock, so what else is said is looked at again.
        self.says(&asked, &mut lock(&self.state))?;
        self.makes(&makes)?;
        let mut state = lock(&self.state);
        self.says(&asked, &mut state)?;
        let said = &mut state.said;
        for HomeOwn { path, back } in asked.own.into_iter().flatten() {
            said.own.insert(path, back == Some(true));
        }
        for HomeCopy { path, less } in asked.copies.into_iter().flatten() {
            said.copies.insert(path, less.unwrap_or_default());
        }
        for one in asked.files.into_iter().flatten() {
            said.files.insert(one.path, one.text);
        }
        if !self.place().is_here() {
            said.makes.extend(makes);
        }
        Ok(())
    }

    /// Refuses what a home on another machine cannot hold.
    fn carries(&self, asked: &HomeWriteParams, makes: &[String]) -> Result<(), Fault> {
        let refused = |what: &str| {
            let why = format!("A home on another machine cannot be given {what}.");
            Err(ErrorKind::UnsupportedOperation.fault(why))
        };
        let place = self.place();
        if place.is_here() {
            return Ok(());
        }
        if makes.iter().any(|one| one.contains('/')) {
            return refused("a directory made in one of the user's");
        }
        let has = |given: bool| given && place == Place::There;
        if has(asked.own.iter().flatten().next().is_some()) {
            return refused("directories of its own");
        }
        if has(asked.copies.iter().flatten().next().is_some()) {
            return refused("copies");
        }
        if has(asked.files.iter().flatten().next().is_some()) {
            return refused("files");
        }
        let named = asked.own.iter().flatten().map(|one| &one.path);
        let mut named = named.chain(asked.copies.iter().flatten().map(|one| &one.path));
        if named.any(|one| has_glob(parted(one).0)) {
            return refused("what is in a directory that a glob names");
        }
        Ok(())
    }

    /// Checks what else is said to be in it, beside all that was.
    fn says(&self, asked: &HomeWriteParams, state: &mut State) -> Result<(), Fault> {
        if state.built || !matches!(state.user, User::Nobody) {
            let why = format!("The program of the home {} was started.", self.id);
            return Err(ErrorKind::Conflict.fault(why));
        }
        let own = asked.own.as_deref().unwrap_or_default();
        let copies = asked.copies.as_deref().unwrap_or_default();
        let files = asked.files.as_deref().unwrap_or_default();
        let named = own.iter().map(|one| &one.path);
        let named = named.chain(copies.iter().map(|one| &one.path));
        let named: Vec<_> = named.chain(files.iter().map(|one| &one.path)).collect();
        for path in &named {
            within(path)?;
            let first = path.split('/').next().unwrap_or_default();
            let mut scoped = self.asked.scoped.iter().flatten();
            if scoped.any(|(name, _)| name == first) {
                return Err(wrong(format!("{path:?} is in {first:?}, which is scoped")));
            }
        }
        for path in own
            .iter()
            .map(|one| &one.path)
            .chain(copies.iter().map(|one| &one.path))
        {
            if path.contains(['?', '[']) {
                return Err(wrong(format!(
                    "{path:?} is no glob served here, which has only `*`"
                )));
            }
        }
        for one in copies.iter().flat_map(|one| one.less.iter().flatten()) {
            within(one)?;
        }
        let said = &state.said;
        for path in copies.iter().map(|one| &one.path).chain(said.copies.keys()) {
            let mut owned = own.iter().map(|one| &one.path).chain(said.own.keys());
            if owned.any(|one| overlap(one, path)) {
                return Err(wrong(format!("{path:?} is both in own and in copies")));
            }
        }
        for path in files.iter().map(|one| &one.path).chain(said.files.keys()) {
            let mut owned = own.iter().map(|one| &one.path).chain(said.own.keys());
            if owned.any(|one| one == path) {
                return Err(wrong(format!("{path:?} is both in own and in files")));
            }
        }
        Ok(())
    }

    /// Makes directories in the user's home, where they are not there: of a session's, those that
    /// its permission lets be written.
    fn makes(&self, all: &[String]) -> Result<(), Fault> {
        if let Some(of) = &self.of {
            if !of.composer.place.is_here() || all.is_empty() {
                return Ok(());
            }
            let sees = of.composer.sees(&of.own)?;
            let own = PathBuf::from(of.composer.runs.home.as_deref().unwrap_or("/"));
            for one in all {
                let at = own.join(one);
                let leads = leads(&at);
                let is_free = level(sees.as_ref(), &leads) == Access::Write;
                let said = leads.to_string_lossy();
                if at.is_dir() || !is_free || of.composer.refuses("makes", &said, &[]).is_err() {
                    continue;
                }
                let done = match &sees {
                    Some(fence) => {
                        let written = entries(fence.writes.iter().map(String::as_str));
                        made(&at, Some(&written))
                    }
                    None => std::fs::create_dir_all(&at),
                };
                done.map_err(|why| {
                    let why = format!("{} cannot be made: {why}", at.display());
                    ErrorKind::HarnessUnrecoverable.fault(why)
                })?;
            }
            return Ok(());
        }
        let account = self.asked.account.as_ref().and_then(Option::as_ref);
        let given = account
            .and_then(|one| one.env.as_ref())
            .into_iter()
            .flatten();
        let given = given.map(|(name, value)| (name.clone(), Some(value.clone())));
        let real = directory(&self.profile, &given.collect());
        for one in all {
            let at = real.join(one);
            std::fs::create_dir_all(&at).map_err(|why| {
                let why = format!("{} cannot be made: {why}", at.display());
                ErrorKind::HarnessUnrecoverable.fault(why)
            })?;
        }
        Ok(())
    }

    /// What the controller is to build it of for a program with this environment, which it is
    /// built by from now on, and the words that go before the program's own: what `unset` names
    /// goes with them where the home itself brings it.
    pub fn built(&self, env: &mut Environment, unset: &[String]) -> (Value, Vec<String>) {
        let of = &*self.profile;
        let said = |name: &str| (name.to_owned(), env.get(name).cloned());
        let there = self.of.as_ref().filter(|one| !one.composer.place.is_here());
        let there = there.and_then(|one| one.composer.runs.home.as_ref());
        let real = there.map(PathBuf::from).unwrap_or_else(|| {
            directory(
                of,
                &[said("HOME"), said(&of.home_var)].into_iter().collect(),
            )
        });
        let mut state = lock(&self.state);
        state.built = true;
        let mut before = Vec::new();
        let secures = of.secures.clone().unwrap_or_default();
        if self.is_bare() {
            // Moved all the same, the program is told by the one started ahead of it where the
            // user's is.
            let theirs = env.insert(of.home_var.clone(), real.to_string_lossy().into_owned());
            let theirs = theirs.filter(|_| !unset.contains(&of.home_var));
            before = match theirs {
                Some(theirs) => vec![format!("{}={theirs}", of.home_var)],
                None => vec!["-u".to_owned(), of.home_var.clone()],
            };
        } else {
            for name in [&of.home_var, &secures] {
                if !name.is_empty() && unset.contains(name) {
                    before.extend(["-u".to_owned(), name.clone()]);
                }
            }
        }
        (self.composed(&state.said, &real, secures), before)
    }

    fn composed(&self, said: &Said, real: &Path, secures: String) -> Value {
        let (of, bare, place) = (&*self.profile, self.is_bare(), self.place());
        let composer = self.of.as_ref().map(|one| &one.composer);
        // On another machine, a directory an account is in is this home's own, and what of the
        // user's it stands for is not among the user's there.
        let is_moved = composer.is_some_and(|one| {
            let projects = one.projects().unwrap_or_default();
            projects.iter().any(|(name, _)| *name == of.home_var)
        });
        // What is in the user's home on another machine is not to be looked at here.
        let expanded = |path: &str| match place.is_here() {
            true => expanded(real, path),
            false => vec![path.to_owned()],
        };
        let listed = |all: &Option<Vec<String>>| all.clone().unwrap_or_default();
        let without = listed(&self.asked.without);
        let is_there = |path: &String| !without.iter().any(|one| globbed(path, one));
        let mut rewrites = if bare {
            Vec::new()
        } else {
            listed(&of.rewrites)
        };
        for one in listed(&self.asked.rewrites) {
            if !rewrites.contains(&one) {
                rewrites.push(one);
            }
        }
        rewrites.retain(is_there);
        // One in a directory is copied as what a driver names so is, for all beside it there to
        // lead to the user's.
        let is_outside = |path: &String| of.outside.iter().flatten().any(|(one, _)| one == path);
        let is_nested = |path: &String| {
            // On another machine all it can be told is that it is copied.
            place != Place::There && path.contains('/') && !is_outside(path)
        };
        let nested: Vec<_> = rewrites.extract_if(.., |one| is_nested(one)).collect();
        let owned = |path: &String| said.own.keys().any(|one| overlap(one, path));
        let mut copies: BTreeSet<String> = nested.into_iter().filter(|one| !owned(one)).collect();
        let mut private = without.clone();
        for (path, less) in &said.copies {
            // What is left out of a directory that is copied is not in it; one that is left out
            // of those copied is the user's as before.
            let is_beneath = |one: &&String| one.split('/').count() > path.split('/').count();
            let (beneath, beside): (Vec<_>, Vec<_>) = less.iter().partition(is_beneath);
            private.extend(beneath.into_iter().cloned());
            let mut all = vec![path.clone()];
            if has_glob(parted(path).0) || (has_glob(path) && !beside.is_empty()) {
                all = expanded(path);
            }
            all.retain(|one| !beside.iter().any(|glob| globbed(one, glob)));
            copies.extend(all);
        }
        let sessions = if bare {
            Vec::new()
        } else {
            listed(&of.sessions)
        };
        let mut names: Vec<String> = Vec::new();
        for one in &sessions {
            let first = one.split('/').next().unwrap_or_default().to_owned();
            if !names.contains(&first) && is_there(&first) {
                names.push(first);
            }
        }
        let (kept, made): (Vec<_>, Vec<_>) = names.into_iter().partition(|one| has_glob(one));

        // The controller takes a path only in a directory it is told of by name.
        let mut own = BTreeMap::new();
        for (path, back) in &said.own {
            let all = match has_glob(parted(path).0) {
                true => expanded(path),
                false => vec![path.clone()],
            };
            own.extend(all.into_iter().map(|one| (one, *back)));
        }
        // What is in a directory the user's home has is only reached where that is the home's
        // own: all else in it leads to the user's as before, and what is new there goes there.
        // Of a bare one, nothing of either is.
        let alike = |one: &str, glob: &str| {
            one.split('/').count() == glob.split('/').count() && globbed(one, glob)
        };
        let named: Vec<String> = own.keys().chain(&copies).cloned().collect();
        let mut opens = |path: &str, always: bool| {
            for dir in above(path) {
                let (all, always) = match has_glob(dir) {
                    true => (expanded(dir), false),
                    false => (vec![dir.to_owned()], always),
                };
                for dir in all {
                    let mut brought = copies.iter().chain(&rewrites);
                    let is_brought = brought.any(|one| globbed(&dir, one));
                    let is_named = own.keys().any(|one| alike(&dir, one));
                    let is_there = !place.is_here() || real.join(&dir).is_dir();
                    if !is_brought && !is_named && (always || is_there) {
                        own.insert(dir, !bare);
                    }
                }
            }
        };
        for path in &named {
            opens(path, true);
        }
        for path in said.files.keys().chain(&without) {
            opens(path, false);
        }
        if bare {
            private.push("*".to_owned());
            for dir in own.keys() {
                let mut copied = copies.iter().map(|one| parted(one).0);
                if !copied.any(|one| alike(one, dir)) {
                    private.push(format!("{dir}/*"));
                    continue;
                }
                // The controller copies nothing that is private.
                let all = expanded(&format!("{dir}/*")).into_iter();
                let rest = all.filter(|one| !copies.iter().any(|copy| alike(one, copy)));
                private.extend(rest.map(|one| literally(&one)));
            }
        }

        let own: Vec<_> = own
            .into_iter()
            .map(|(path, back)| (path, if back { "back" } else { "" }))
            .collect();
        let files: Vec<_> = said
            .files
            .iter()
            .map(|(path, text)| (path, STANDARD.encode(text)))
            .collect();
        let flag = of.home_flag.as_deref().unwrap_or_default();
        let nothing = Vec::new();
        let (mut made, mut kept) = (made, kept);
        let mut records = if bare { None } else { of.records.as_ref() };
        if is_moved && !bare {
            let creds = of.creds.iter().flatten();
            let creds = creds.filter(|one| !one.starts_with("~/") && !one.starts_with("config/"));
            let creds = creds.map(|one| one.split('/').next().unwrap_or_default().to_owned());
            let creds: BTreeSet<_> = creds.collect();
            rewrites.retain(|one| !creds.contains(one));
            copies.retain(|one| !creds.contains(one));
            private.extend(made.drain(..).chain(kept.drain(..)).chain(creds));
            records = None;
        }
        for one in &said.makes {
            if !private.contains(one) && !made.contains(one) {
                made.push(one.clone());
            }
        }
        // Those of a session alone: there are none to put in the home of any other.
        let lodges = match composer.is_some() && self.asked.lodges != Some(false) {
            true => of.lodges.clone().unwrap_or_default(),
            false => String::new(),
        };
        let skills = composer.filter(|_| !lodges.is_empty());
        let skills: Vec<_> = skills.into_iter().flat_map(|one| one.skills()).collect();
        // Where nothing answers for the paths of a conversation, they are links to where it is kept.
        let keeps = composer.filter(|one| place.is_here() && !one.runs.answers && !bare);
        let keeps = keeps
            .and_then(|one| one.kept())
            .map(Path::to_string_lossy)
            .unwrap_or_default();
        let mut home = json!({
            "variable": of.home_var,
            "default": of.home_dir,
            "flag": if of.home_var.is_empty() { flag } else { "" },
            "rewrites": rewrites,
            "outside": if bare { &nothing } else { of.outside.as_ref().unwrap_or(&nothing) },
            "lodges": lodges,
            "skills": skills,
            "keeps": keeps,
            "secures": if bare { "" } else { &secures },
            "private": private,
            "made": made,
            "kept": kept,
            "records": records.unwrap_or(&Vec::new()),
            "own": own,
            "copies": copies,
            "scoped": self.asked.scoped.as_ref().unwrap_or(&nothing),
            "files": files,
        });
        if let Some(at) = &self.at {
            home["at"] = json!(at);
        }
        home
    }
}

impl State {
    /// Fails where somebody uses it.
    fn frees(&mut self) -> Result<(), Fault> {
        let why = match &self.user {
            User::Nobody => return Ok(()),
            User::Program(one) if one.running.status().is_some() => return Ok(()),
            User::Program(_) | User::Starting => "A program runs in the home.",
            User::Closing => "The home is being closed.",
        };
        Err(ErrorKind::Conflict.fault(why))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::harness::composing::judged::told::tree;

    #[test]
    fn a_glob_names_what_it_says_and_all_beneath() {
        for (path, glob, is) in [
            ("a.db", "*.db", true),
            ("a.db-wal", "*.db", false),
            ("x/a.db", "*.db", false),
            ("x/a.db", "x", true),
            ("x/a.db", "x/*", true),
            ("x", "x/*", false),
            ("log1", "log[0-9]", true),
            ("logs", "log[!0-9]", true),
            ("log1", "log[!0-9]", false),
            ("a+b", "a+b", true),
            ("ab", "a?", true),
            ("[a", "[a", true),
        ] {
            assert_eq!(globbed(path, glob), is, "{path} {glob}");
        }
    }

    /// A session on an account is answered its sign-in from that, by any name of the file.
    #[test]
    fn a_sign_in_is_answered_from_its_account_by_any_name() {
        let here = tempfile::tempdir().unwrap();
        let (_tree, root, _put) = tree(here.path(), Some(true), &["home/.x", "account"]);
        let profile: Profile = serde_json::from_value(serde_json::json!({
            "name": "x", "aliases": ["x"], "home_var": "X_HOME", "home_dir": ".x", "logs": [],
            "efforts": [], "creds": [format!("{root}/home/.x/auth.json")],
        }))
        .unwrap();
        let real = credentials(&profile).pop().unwrap().0;
        let account = Account {
            directory: Some(format!("{root}/account")),
            ..Account::default()
        };
        let other = PathBuf::from(real.to_str().unwrap().to_uppercase());
        for one in [real, other] {
            let found = answered(one.clone(), &profile, Some(&account));
            assert!(
                found.starts_with(format!("{root}/account")),
                "{}",
                one.display()
            );
        }
        let beside = PathBuf::from(format!("{root}/home/.x/other"));
        assert_eq!(answered(beside.clone(), &profile, Some(&account)), beside);

        // By where a link leads too: that of the profile, and that of what is asked for.
        std::os::unix::fs::symlink(format!("{root}/home"), format!("{root}/link")).unwrap();
        let account_of = |creds: &str, asked: &str| {
            let mut profile = profile.clone();
            profile.creds = Some(vec![format!("{root}/{creds}/.x/auth.json")]);
            let asked = PathBuf::from(format!("{root}/{asked}"));
            answered(asked, &profile, Some(&account)).starts_with(format!("{root}/account"))
        };
        for (creds, asked) in [("link", "home"), ("home", "link"), ("link", "HOME")] {
            assert!(account_of(creds, &format!("{asked}/.x/auth.json")));
            assert!(!account_of(creds, &format!("{asked}/.x/other")));
        }
    }

    #[test]
    fn a_path_of_a_home_stays_within_it() {
        for path in ["", "/a", "a/", "a//b", "../a", "a/..", "./a", "a\0"] {
            assert!(within(path).is_err(), "{path:?}");
        }
        for path in ["a", "a/b", "..a", "*", ".a"] {
            assert!(within(path).is_ok(), "{path:?}");
        }
    }
}
