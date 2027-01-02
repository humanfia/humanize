//! A copy here of what a CLI on another machine keeps its conversation in.
//!
//! A CLI of this machine keeps its conversations with those of its run, its paths answered there.
//! One on another machine keeps them under its home over there, so they are copied here as they
//! grow, laid out as that home is: a log of lines by whole lines while the CLI runs, and all of it
//! once it has ended; any other file, a database say, is written in place, so it is copied whole
//! once the CLI has ended and not before, with what is beside it.
//!
//! It is done by short commands on that machine, through the controller alone, one that lists the
//! logs of the conversation and one that reads what is new in them ([`scripts`], run by
//! [`there`]). Only what the profile's globs name is copied, whatever else a listing holds, and
//! nothing is read or written through a link ([`here`]). A copy that fails is tried again, and
//! where that goes on it is said once for each machine in the log of a run: it is no turn's
//! business. A last copy that is given up says so unless that log does of its session already.
//!
//! How long a last copy may take is nowhere said, for all there is may be long: it goes on for as
//! long as something comes of it, up to where each log ended as it began. Only once nobody waits for
//! it any more, its session being closed or its turn given up, it has [`LAST`] left. Nor is said how
//! much it may copy, but that it leaves as much room as it takes, for others to go on beside it.

mod globs;
mod here;
mod scripts;
mod there;

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, LazyLock, Mutex};
use std::time::Duration;

use tokio::sync::watch;
use tokio::task::JoinHandle;
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use crate::coganchor::anchor::Anchor;
use crate::harness::process::Afar;
use crate::lifecycle::logs;
use crate::seam::reach::ControllerSession;
use crate::session::lock;
use crate::wire::harness::Profile;

/// How long after one copy the next is made: what is new is to be here within 2 seconds.
const EVERY: Duration = Duration::from_millis(1500);
/// How long a last copy that fails is tried again, from when it first did since anything last came
/// of it, and how long after each time; and how long one fails beside a CLI before that is said.
const TRYING: Duration = Duration::from_secs(if cfg!(test) { 3 } else { 10 });
const AGAIN: Duration = Duration::from_millis(500);
/// How long the start of a CLI waits for the last copy of what the one before it kept.
const SETTLING: Duration = Duration::from_secs(15);
/// How long a last copy goes on that nobody waits for any more.
pub(super) const LAST: Duration = Duration::from_secs(if cfg!(test) { 5 } else { 300 });
/// The most of a log one command reads, so that a long one is read in pieces, and the least that is
/// asked for where one takes too long.
const MOST: u64 = 8 << 20;
const LEAST: u64 = 64 << 10;
/// The longest line that is copied before the CLI has ended.
const LINE: u64 = 64 << 20;
/// How many files one command reads at most, whose names are its words.
const FILES: usize = 128;
/// How often a last copy begins with a file anew that changes as it is read.
const ANEW: usize = 5;
/// How much of what is here already is read again, to see that the log still goes on from it.
const OVERLAP: u64 = 1 << 10;

/// What the tests say is free where some copies are.
#[cfg(test)]
pub use here::FREE;

/// The machines whose logs could not be copied, as the log of each run says already: once, however
/// often they can be in between, and whichever of its sessions it was.
static SAID: LazyLock<Mutex<HashSet<(PathBuf, String)>>> = LazyLock::new(Mutex::default);
/// The same for the tests, each time it was said.
#[cfg(test)]
pub static SAYS: Mutex<Vec<(PathBuf, String)>> = Mutex::new(Vec::new());

/// Where a home of the CLI is over there.
#[derive(Debug, Clone, PartialEq, Eq)]
struct Home {
    at: String,
    /// The directory under it that the CLI's own is, or "".
    within: String,
    /// Whether a turn moved it into a directory of its own.
    moved: bool,
}

/// Where the turns of a CLI whose account moves its home over there each say where to, as
/// the turn option `--tell` has them. Removed with this.
pub(super) struct Told(PathBuf);

impl Told {
    pub fn made() -> anyhow::Result<Self> {
        let machine = crate::places::Places::resolve()?.machine;
        let all = machine.join("told");
        crate::places::ensure_own_dir(&machine)?;
        crate::places::ensure_own_dir(&all)?;
        let at = all.join(uuid::Uuid::new_v4().simple().to_string());
        crate::places::ensure_own_dir(&at)?;
        Ok(Self(at))
    }

    #[cfg(test)]
    pub fn at_all(at: PathBuf) -> Self {
        std::fs::create_dir(&at).unwrap();
        Self(at)
    }

    pub fn at(&self) -> &Path {
        &self.0
    }

    /// Where what a CLI kept in such a home is brought.
    fn brought(&self) -> PathBuf {
        self.0.join("brought")
    }

    /// Each home a variable was moved to by a turn that runs.
    fn homes(&self, profile: &Profile) -> Vec<Home> {
        let files = std::fs::read_dir(&self.0).into_iter().flatten().flatten();
        let said = files.filter_map(|one| std::fs::read_to_string(one.path()).ok());
        let mut homes = Vec::new();
        for text in said {
            for (name, at) in text.lines().filter_map(|line| line.split_once('=')) {
                if name == profile.home_var && at.starts_with('/') {
                    homes.push(Home {
                        at: at.to_owned(),
                        within: profile.home_in.clone().unwrap_or_default(),
                        moved: true,
                    });
                }
            }
        }
        homes
    }
}

impl Drop for Told {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// What a CLI whose home its account moves brings back as it ends, before the directory it was
/// moved to goes: `<variable>/<path>=<directory here>` for each it logs conversations under. One
/// that keeps them right in its home, among all else that is there, brings none.
///
/// It comes as it is laid out from the directory the variable names, and to a directory of its own:
/// what of it goes where the copies are is put there here ([`landed`]), beside the CLIs that work
/// there.
pub(super) fn brings(profile: &Profile, told: &Told) -> Vec<String> {
    let within = match profile.home_in.as_deref().unwrap_or_default() {
        "" => String::new(),
        within => format!("{within}/"),
    };
    let into = told.brought();
    let one = |root| format!("{}/{within}{root}={}", profile.home_var, into.display());
    globs::roots(profile).into_iter().map(one).collect()
}

/// Why a file is not copied that does not fit here.
fn lacks(size: u64) -> String {
    format!("this machine has no room for {size} bytes more in one copy")
}

/// Puts what was brought here where the copies are, and says why where some is not.
///
/// All of it is put there that was under the directories the CLI logs conversations under, those
/// nobody named as well, as of the agents it had: the home it was in is gone, so this is the last
/// there is of it. Each goes in place as a copy does, over what is there; but a database of a
/// conversation that is not the session's own over none, which another CLI may be writing.
fn landed(
    brought: &Path,
    profile: &Profile,
    patterns: &[String],
    kept: &Path,
) -> std::io::Result<Option<String>> {
    let home = brought.join(profile.home_in.as_deref().unwrap_or_default());
    let named: Vec<_> = patterns
        .iter()
        .filter_map(|one| globs::matching(one))
        .collect();
    let roots = globs::roots(profile);
    let mut found = BTreeMap::new();
    for one in roots
        .iter()
        .flat_map(|one| walkdir::WalkDir::new(home.join(one)))
    {
        let Ok(one) = one else { continue };
        let path = one.path().strip_prefix(&home).ok().and_then(Path::to_str);
        if let Some(path) = path.filter(|_| one.file_type().is_file()) {
            found.insert(path.to_owned(), one.path().metadata()?.len());
        }
    }
    let copied = |path: &String| {
        let mut whole = here::Whole::of(kept, path)?;
        let mut from = std::fs::File::open(home.join(path))?;
        let mut some = vec![0; 1 << 20];
        loop {
            match std::io::Read::read(&mut from, &mut some)? {
                0 => return Ok(whole),
                count => whole.adds(&some[..count])?,
            }
        }
    };
    // What is beside a database comes with it.
    let all = found.keys().filter(|one| here::database(one).is_none());
    let is_named = |path: &String| named.iter().any(|glob| glob.is_match(path));
    let (own, others): (Vec<_>, Vec<_>) = all.partition(|one| is_named(one));
    let mut missed = None;
    let own = own.into_iter().zip(std::iter::repeat(true));
    let others = others.into_iter().zip(std::iter::repeat(false));
    for (path, is_own) in own.chain(others) {
        let beside = here::beside(path).filter(|one| found.contains_key(one));
        let all: Vec<_> = std::iter::once(path.clone()).chain(beside).collect();
        let size = all.iter().map(|one| found[one]).sum();
        let lands = || {
            if !is_own && here::is_database(kept, path)? {
                return Ok(Some(format!("there is another database at {path}")));
            }
            // All there is for each: it is here already, and twice only until it is in place. What
            // it takes the place of, and what came before it, is room by then.
            let mut room = here::Room::of(kept, false)?;
            if !room.takes(size)? {
                return Ok(Some(lacks(size)));
            }
            let wholes: std::io::Result<Vec<_>> = all.iter().map(copied).collect();
            here::Whole::land(wholes?)?;
            for one in &all {
                // Else it goes with all that was brought.
                let _ = std::fs::remove_file(home.join(one));
            }
            Ok(None)
        };
        match lands() {
            Err(why) if here::is_in_the_way(&why) => {}
            Err(why) => missed = missed.or(Some(why.to_string())),
            Ok(why) => missed = missed.or(why),
        }
    }
    Ok(missed)
}

/// One log of a listing.
#[derive(Debug, Clone, PartialEq, Eq)]
struct Log {
    size: u64,
    /// Its device and inode.
    is: String,
    path: String,
}

/// What of a file is read: from where to where.
struct Piece {
    log: Log,
    from: u64,
    to: u64,
    /// How long its copy was.
    was: u64,
    /// How much of that is taken to be what is there.
    have: u64,
    /// What it is told by among the logs of all homes.
    of: String,
}

/// What copies the conversations of one session, for one program of it after another.
pub(super) struct Copies {
    profile: Arc<Profile>,
    state: tokio::sync::Mutex<State>,
    ended: Mutex<Ended>,
    /// How many last copies are under way.
    lasts: watch::Sender<usize>,
}

/// What is known without waiting for a copy.
#[derive(Default)]
struct Ended {
    /// The conversations its CLI said it has.
    named: BTreeSet<String>,
    /// How many programs of the session run, and how many of them may be its CLI.
    running: usize,
    clis: usize,
    /// Where the last of these kept what it did not take with it.
    afar: Option<Afar>,
    /// The conversations that were copied as that one had ended.
    copied: BTreeSet<String>,
    /// Cancelled as the next CLI is to start, beside which no database is copied: its own end does.
    next: CancellationToken,
    /// Since when these cannot be copied, while the CLI runs, and whether the log of the run says so.
    failing: Option<Instant>,
    said: bool,
}

struct State {
    /// The machine, held open between two copies, and as what target.
    anchor: Option<(String, Anchor)>,
    /// Which file each log was as it was last read.
    was: HashMap<String, String>,
    /// How much one command reads, which is less where that took too long.
    piece: u64,
    /// The same of a log, where that is more for a long line of it.
    most: HashMap<String, u64>,
}

impl Default for State {
    fn default() -> Self {
        Self {
            anchor: None,
            was: HashMap::new(),
            piece: MOST,
            most: HashMap::new(),
        }
    }
}

/// How much one copy takes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Takes {
    /// The whole lines there are new, in one go: there is another soon.
    Some,
    /// All of them there are as it begins.
    Lines,
    /// All there is as it begins, the CLI having ended.
    All,
}

/// One copy, however often it goes over the logs.
struct Copying<'a> {
    controller: &'a Arc<dyn ControllerSession>,
    afar: &'a Afar,
    told: Option<&'a Told>,
    takes: Takes,
    /// The conversations it is of, and where they are looked for.
    named: BTreeSet<String>,
    patterns: Vec<String>,
    /// Cancelled once it is to go no further, which ends the command it waits for as well.
    stop: CancellationToken,
    /// Each log as it was first listed, by its home and its path: a last copy goes up to there, for
    /// one that something left behind still writes to have an end.
    first: HashMap<String, HashMap<String, Log>>,
    /// What there is nothing more to do about.
    done: HashSet<String>,
    /// How often each was begun with anew.
    anew: HashMap<String, usize>,
    /// Whether each file is read by itself, as one of several was cut short.
    alone: bool,
    /// Why some file was passed over, all others being copied.
    missed: Option<String>,
    /// What it may write here, once it is to write anything.
    room: Option<here::Room>,
    /// When it first failed since anything last came of it.
    failing: Option<Instant>,
    /// Why some file could not be written here, the last time the logs were gone over, and since
    /// when each could not.
    stuck: Option<String>,
    sticking: HashMap<String, Instant>,
}

impl Copying<'_> {
    /// What of a listing is to be copied, each log as long as it was at first.
    fn goes_to(&mut self, home: &Home, logs: Vec<Log>) -> Vec<Log> {
        if self.takes == Takes::Some {
            return logs;
        }
        let Some(first) = self.first.get(&home.at) else {
            let first = logs.iter().map(|one| (one.path.clone(), one.clone()));
            self.first.insert(home.at.clone(), first.collect());
            self.failing = None;
            return logs;
        };
        let mut first = first.clone();
        let logs = logs.into_iter().filter_map(|mut log| {
            let had = first.get_mut(&log.path)?;
            if had.is == log.is {
                // A database is of no use but whole.
                if globs::is_lines(&log.path) {
                    log.size = log.size.min(had.size);
                }
            } else {
                *had = log.clone();
                self.begins_anew(&self.of(home, &log));
            }
            Some(log)
        });
        let logs = logs.collect();
        self.first.insert(home.at.clone(), first);
        logs
    }

    /// By its path in each home of each machine: two may hold a log of one name.
    fn of(&self, home: &Home, log: &Log) -> String {
        format!("{}\0{}\0{}", self.afar.target, home.at, log.path)
    }

    /// Has a file begun with anew, unless it was too often by now, and says that there is more.
    fn begins_anew(&mut self, of: &str) -> bool {
        let anew = self.anew.entry(of.to_owned()).or_default();
        *anew += 1;
        if *anew > ANEW {
            self.passes(of, "a file changes as it is read".to_owned());
        }
        true
    }

    /// Leaves a file where it is.
    fn passes(&mut self, of: &str, why: String) {
        self.done.insert(of.to_owned());
        self.missed.get_or_insert(why);
    }

    /// Leaves a file that could not be written here for the next time, and where it is once that has
    /// lasted. It is in the way of no other.
    fn sticks(&mut self, of: &str, why: String) {
        let since = self.sticking.entry(of.to_owned());
        if since.or_insert_with(Instant::now).elapsed() > TRYING {
            self.passes(of, why);
        } else {
            self.stuck = Some(why);
        }
    }

    /// Takes room for what is yet to be written of a file, and passes it over where there is none.
    async fn fits(&mut self, of: &str, size: u64) -> Result<bool, String> {
        let room = self.room.take();
        let takes = move |kept: &Path, _: &str| {
            let mut room = match room {
                Some(room) => room,
                None => here::Room::of(kept, true)?,
            };
            Ok((room.takes(size)?, room))
        };
        let (fits, room) = blocks(&self.afar.kept, "", takes).await?;
        self.room = Some(room);
        if !fits {
            self.passes(of, lacks(size));
        }
        Ok(fits)
    }

    fn counts(&mut self, does: impl FnOnce(&mut here::Room)) {
        if let Some(room) = &mut self.room {
            does(room);
        }
    }

    /// Whether what failed is tried again.
    fn tries(&mut self) -> bool {
        let first = *self.failing.get_or_insert_with(Instant::now);
        !self.stop.is_cancelled() && first.elapsed() <= TRYING
    }
}

/// A last copy that is under way.
pub(super) struct Last {
    copies: Arc<Copies>,
    /// Cancelled as the next CLI starts.
    next: CancellationToken,
}

impl Drop for Last {
    fn drop(&mut self) {
        self.copies.lasts.send_modify(|count| *count -= 1);
    }
}

impl Copies {
    pub fn of(profile: Arc<Profile>) -> Arc<Self> {
        Arc::new(Self {
            profile,
            state: tokio::sync::Mutex::default(),
            ended: Mutex::default(),
            lasts: watch::Sender::new(0),
        })
    }

    /// Has a conversation copied that the CLI said it has, from the next copy on.
    pub fn names(&self, conversation: &str) {
        lock(&self.ended).named.insert(conversation.to_owned());
    }

    /// Whether the session's CLI has ended, and what it said it had was not all copied then.
    pub fn is_behind(&self) -> bool {
        let ended = lock(&self.ended);
        ended.clis == 0 && ended.afar.is_some() && !ended.named.is_subset(&ended.copied)
    }

    /// Whether no program of the session runs.
    pub fn is_idle(&self) -> bool {
        lock(&self.ended).running == 0
    }

    /// Waits for the last copy of what a CLI kept that has ended, which the next would write in: not
    /// for ever, as its machine may not answer.
    pub async fn settles(&self) {
        let mut lasts = self.lasts.subscribe();
        let settled = lasts.wait_for(|count| *count == 0);
        let _ = tokio::time::timeout(SETTLING, settled).await;
    }

    fn lasts(self: &Arc<Self>, ended: &Ended) -> Last {
        self.lasts.send_modify(|count| *count += 1);
        Last {
            copies: self.clone(),
            next: ended.next.clone(),
        }
    }

    /// Copies all there is of what is behind, until its time is over.
    pub async fn catches_up(
        self: &Arc<Self>,
        controller: &Arc<dyn ControllerSession>,
        lapses: impl Future<Output = ()>,
    ) {
        let behind = {
            let ended = lock(&self.ended);
            // The next CLI may run by now, whose end does this.
            let afar = ended.afar.clone().filter(|_| ended.clis == 0);
            afar.map(|afar| (afar, self.lasts(&ended)))
        };
        if let Some((afar, last)) = behind {
            self.copies_all(controller, &afar, None, &last, lapses)
                .await;
        }
    }

    /// Copies all there is, now that the CLI has ended, until its time is over.
    async fn copies_all(
        &self,
        controller: &Arc<dyn ControllerSession>,
        afar: &Afar,
        told: Option<&Told>,
        last: &Last,
        lapses: impl Future<Output = ()>,
    ) {
        let stop = last.next.child_token();
        let mut copying = self.copying(controller, afar, told, Takes::All, stop);
        if self.finishes(&mut copying, lapses).await {
            lock(&self.ended).copied.append(&mut copying.named);
        }
    }

    fn copying<'a>(
        &self,
        controller: &'a Arc<dyn ControllerSession>,
        afar: &'a Afar,
        told: Option<&'a Told>,
        takes: Takes,
        stop: CancellationToken,
    ) -> Copying<'a> {
        let named = lock(&self.ended).named.clone();
        let logged = |one: &String| globs::logged(&self.profile, one);
        Copying {
            controller,
            afar,
            told,
            takes,
            patterns: named.iter().flat_map(logged).collect(),
            named,
            stop,
            first: HashMap::new(),
            done: HashSet::new(),
            anew: HashMap::new(),
            alone: false,
            missed: None,
            room: None,
            failing: None,
            stuck: None,
            sticking: HashMap::new(),
        }
    }

    /// Copies to its end or until its time is over, and says whether it could. Where it could not,
    /// the log does as well, unless it was the next CLI that it was given up for.
    async fn finishes(&self, copying: &mut Copying<'_>, lapses: impl Future<Output = ()>) -> bool {
        let (stop, mut lapsed) = (copying.stop.clone(), false);
        let ended = {
            let ends = async {
                loop {
                    match self.copies(copying).await {
                        Err(_) if copying.tries() => tokio::time::sleep(AGAIN).await,
                        Ok(()) if copying.stuck.is_some() => tokio::time::sleep(AGAIN).await,
                        ended => return ended,
                    }
                }
            };
            tokio::pin!(ends);
            tokio::select! {
                biased;
                ended = &mut ends => ended,
                () = lapses => {
                    lapsed = true;
                    stop.cancel();
                    ends.await
                }
            }
        };
        let why = match ended {
            Ok(()) => copying.missed.take(),
            Err(_) if lapsed => {
                let within = LAST.as_secs();
                Some(format!(
                    "that was not done {within} s after nobody waited for it any more"
                ))
            }
            Err(_) if stop.is_cancelled() => return false,
            Err(why) => Some(why),
        };
        if let Some(why) = &why {
            self.gives_up(copying.afar, why);
        } else {
            self.went(copying);
        }
        why.is_none()
    }

    /// Copies what is new: where that fails, there is another try soon.
    async fn follows(&self, copying: &mut Copying<'_>) {
        let copied = self.copies(copying).await;
        if copying.stop.is_cancelled() {
            return;
        }
        let here = copying.missed.take().or_else(|| copying.stuck.take());
        match copied.err().or(here) {
            Some(why) => {
                let since = *lock(&self.ended).failing.get_or_insert_with(Instant::now);
                // What passes is made up for.
                if since.elapsed() > TRYING {
                    self.says(copying.afar, &why);
                }
            }
            None => self.went(copying),
        }
    }

    /// Takes it that a copy could be made, of whatever there is.
    fn went(&self, copying: &Copying<'_>) {
        if !copying.patterns.is_empty() {
            let mut ended = lock(&self.ended);
            (ended.failing, ended.said) = (None, false);
        }
    }

    /// Copies what there is, or answers why it could not.
    async fn copies(&self, copying: &mut Copying<'_>) -> Result<(), String> {
        let mut state = tokio::select! {
            biased;
            () = copying.stop.cancelled() => return Err("it was given up".to_owned()),
            state = self.state.lock() => state,
        };
        let copied = loop {
            match self.goes_on(&mut state, copying).await {
                Ok(true) if copying.takes != Takes::Some => {}
                copied => break copied,
            }
        };
        if copied.is_err() || self.is_idle() {
            // Opened anew the next time, whatever it is that is wrong with it.
            state.anchor = None;
        }
        copied.map(|_| ())
    }

    /// Has the log say that a machine's could not be copied, where it does not yet.
    fn says(&self, afar: &Afar, why: &str) {
        if lock(&SAID).insert((afar.kept.clone(), afar.target.clone())) {
            self.logs(afar, why);
        }
    }

    /// Has the log say that the conversations of this session could not be, whatever it says of
    /// others, or said before some were.
    fn gives_up(&self, afar: &Afar, why: &str) {
        if !lock(&self.ended).said {
            lock(&SAID).insert((afar.kept.clone(), afar.target.clone()));
            self.logs(afar, why);
        }
    }

    fn logs(&self, afar: &Afar, why: &str) {
        lock(&self.ended).said = true;
        #[cfg(test)]
        lock(&SAYS).push((afar.kept.clone(), why.to_owned()));
        let (name, target) = (&self.profile.name, &afar.target);
        logs(format_args!(
            "the conversations of {name} on {target} could not be copied: {why}"
        ));
    }

    /// Copies once what is new, and says whether there is more.
    async fn goes_on(&self, state: &mut State, copying: &mut Copying<'_>) -> Result<bool, String> {
        if copying.patterns.is_empty() {
            return Ok(false);
        }
        // What failed before wrote no more.
        copying.counts(here::Room::ends);
        copying.stuck = None;
        let homes = match copying.told {
            Some(told) => told.homes(&self.profile),
            None => vec![Home {
                at: copying.afar.home.clone(),
                within: String::new(),
                moved: false,
            }],
        };
        let mut more = false;
        for home in homes {
            opens(state, copying).await?;
            let anchor = held(state)?;
            let logs = there::listed(anchor, &home, &copying.patterns, &copying.stop).await?;
            let logs = copying.goes_to(&home, logs);
            let (lines, others) = logs.into_iter().partition(|one| globs::is_lines(&one.path));
            more |= copied(state, &home, lines, copying).await?;
            if copying.takes == Takes::All {
                more |= databased(state, &home, others, copying).await?;
            }
        }
        Ok(more)
    }
}

fn held(state: &State) -> Result<&Anchor, String> {
    let anchor = state.anchor.as_ref().map(|one| &one.1);
    anchor.ok_or_else(|| "it is not open".to_owned())
}

/// Opens the machine, where it is not.
async fn opens(state: &mut State, copying: &Copying<'_>) -> Result<(), String> {
    let target = &copying.afar.target;
    if state.anchor.as_ref().is_none_or(|one| one.0 != *target) {
        let anchor = there::opened(copying.controller, target, &copying.stop).await?;
        state.anchor = Some((target.clone(), anchor));
    }
    Ok(())
}

/// Reads these with one command, and has the next ask for less where it took too long, or for more
/// again where it was soon done.
async fn reads(
    state: &mut State,
    home: &Home,
    pieces: &[Piece],
    copying: &mut Copying<'_>,
) -> Result<Option<Vec<Option<Vec<u8>>>>, String> {
    let size: u64 = pieces.iter().map(|one| one.to - one.from).sum();
    let since = Instant::now();
    match there::read(held(state)?, home, pieces, &copying.stop).await {
        Ok(read) => {
            if size >= state.piece / 2 && since.elapsed() < there::ASKING / 4 {
                state.piece = MOST.min(state.piece * 2);
            }
            Ok(read)
        }
        Err(failed) => {
            let less = LEAST.max(size.min(state.piece) / 2);
            if failed.is_slow && less < state.piece {
                state.piece = less;
                for one in pieces {
                    state.most.remove(&one.of);
                }
                // What it asks for now it never failed at.
                copying.failing = None;
            }
            Err(failed.why)
        }
    }
}

/// Does something with a copy here, which waits for this machine's files, to its end.
async fn blocking<T: Send + 'static>(
    does: impl FnOnce() -> std::io::Result<T> + Send + 'static,
) -> std::io::Result<T> {
    let done = tokio::task::spawn_blocking(does).await;
    done.unwrap_or_else(|why| Err(std::io::Error::other(why)))
}

/// The same with the copy of one file.
async fn blocks<T: Send + 'static>(
    kept: &Path,
    path: &str,
    does: impl FnOnce(&Path, &str) -> std::io::Result<T> + Send + 'static,
) -> Result<T, String> {
    let (kept, path) = (kept.to_owned(), path.to_owned());
    let done = blocking(move || does(&kept, &path)).await;
    done.map_err(|why| why.to_string())
}

/// The same, None where something other than a copy is in its way.
async fn unless_in_the_way<T: Send + 'static>(
    kept: &Path,
    path: &str,
    does: impl FnOnce(&Path, &str) -> std::io::Result<T> + Send + 'static,
) -> Result<Option<T>, String> {
    let does = |kept: &Path, path: &str| match does(kept, path) {
        Err(why) if here::is_in_the_way(&why) => Ok(None),
        done => done.map(Some),
    };
    blocks(kept, path, does).await
}

/// Copies once what is new in the logs of lines, and says whether there is more.
async fn copied(
    state: &mut State,
    home: &Home,
    logs: Vec<Log>,
    copying: &mut Copying<'_>,
) -> Result<bool, String> {
    let kept = copying.afar.kept.as_path();
    let mut more = false;
    let mut pieces = Vec::new();
    for log in logs {
        let of = copying.of(home, &log);
        if copying.done.contains(&of) {
            continue;
        }
        let ends = |kept: &Path, path: &str| here::ends(kept, path, 0);
        let was = match unless_in_the_way(kept, &log.path, ends).await {
            Ok(Some((was, _))) => was,
            Ok(None) => continue,
            Err(why) => {
                copying.sticks(&of, why);
                continue;
            }
        };
        if log.size == 0 {
            // There is nothing to be asked for.
            if was != 0 {
                let empties = move |kept: &Path, path: &str| here::writes(kept, path, was, 0, &[]);
                match unless_in_the_way(kept, &log.path, empties).await {
                    Ok(_) => _ = state.was.insert(of, log.is),
                    Err(why) => copying.sticks(&of, why),
                }
            }
            continue;
        }
        let is_same = state.was.get(&of).is_none_or(|one| *one == log.is);
        // One shorter than its copy, or another file by its name, is written from the start.
        let have = if is_same && log.size >= was { was } else { 0 };
        // What is here whole is looked at once more at the end: it may have been written anew. Only
        // its last bytes are, here as each time it grew, and which file it is: a log of lines is one
        // that its CLI adds to, as its profile says by naming it so, and does not change before that.
        if log.size == have && copying.takes != Takes::All {
            continue;
        }
        let to = log
            .size
            .min(have + state.most.get(&of).copied().unwrap_or(state.piece));
        let rest = match copying.takes {
            Takes::Some => to - have,
            _ => log.size - have,
        };
        if copying.fits(&of, rest).await? {
            pieces.push(Piece {
                from: have.saturating_sub(OVERLAP),
                to,
                log,
                was,
                have,
                of,
            });
        }
    }
    while !pieces.is_empty() {
        let (mut size, mut count) = (0, 0);
        for piece in &pieces {
            size += piece.to - piece.from;
            if count > 0 && (size > state.piece || copying.alone) || count == FILES {
                break;
            }
            count += 1;
        }
        let asked: Vec<_> = pieces.drain(..count).collect();
        let Some(read) = reads(state, home, &asked, copying).await? else {
            // Cut short as it was read: read again, now for a last copy, else the next time.
            more = true;
            if copying.alone || count == 1 {
                asked.iter().for_each(|one| {
                    copying.begins_anew(&one.of);
                });
            }
            copying.alone = true;
            continue;
        };
        for (piece, data) in asked.into_iter().zip(read) {
            more |= match data {
                Some(data) => writes(state, piece, data, copying).await,
                // It is another file by now, or shorter.
                None => copying.begins_anew(&piece.of),
            };
        }
    }
    copying.counts(here::Room::ends);
    Ok(more)
}

/// Writes what was read of a log of lines, and says whether there is more of it.
async fn writes(
    state: &mut State,
    piece: Piece,
    mut data: Vec<u8>,
    copying: &mut Copying<'_>,
) -> bool {
    let Piece {
        log,
        from,
        to,
        was,
        have,
        of,
    } = piece;
    let kept = copying.afar.kept.as_path();
    let again: Vec<_> = data.drain(..(have - from) as usize).collect();
    let most = again.len() as u64;
    let ends = move |kept: &Path, path: &str| here::ends(kept, path, most);
    let last = match unless_in_the_way(kept, &log.path, ends).await {
        Ok(Some((_, last))) => last,
        Ok(None) => return false,
        Err(why) => {
            copying.sticks(&of, why);
            return false;
        }
    };
    if last != again {
        // The same file by its name, and not what it was: all of it is copied anew.
        state.was.insert(of.clone(), String::new());
        return copying.begins_anew(&of);
    }
    state.was.insert(of.clone(), log.is);
    let mut more = to < log.size;
    if more || copying.takes != Takes::All {
        let lines = data.iter().rposition(|one| *one == b'\n');
        let lines = lines.map_or(0, |at| at + 1);
        if lines > 0 || copying.takes != Takes::All {
            data.truncate(lines);
        }
        if lines == 0 && more && copying.takes != Takes::All {
            // One line that is longer than all of this.
            let most = (to - have) * 2;
            more = most <= LINE;
            state.most.insert(of.clone(), most.min(LINE));
        } else {
            state.most.remove(&of);
        }
    }
    if !data.is_empty() || was != have {
        copying.failing = None;
        let size = data.len() as u64;
        let writes = move |kept: &Path, path: &str| here::writes(kept, path, was, have, &data);
        if let Err(why) = unless_in_the_way(kept, &log.path, writes).await {
            copying.sticks(&of, why);
            return false;
        }
        copying.counts(|one| one.writes(size));
        copying.sticking.remove(&of);
    }
    if !more {
        copying.done.insert(of);
    }
    more
}

/// Copies the files that are written in place, each whole and with what is beside it, and says
/// whether there is more.
async fn databased(
    state: &mut State,
    home: &Home,
    logs: Vec<Log>,
    copying: &mut Copying<'_>,
) -> Result<bool, String> {
    let mut more = false;
    let logs: BTreeMap<_, _> = logs
        .into_iter()
        .map(|one| (one.path.clone(), one))
        .collect();
    for (path, log) in &logs {
        let of = copying.of(home, log);
        // What is beside a database comes with it, and is nothing without.
        if copying.done.contains(&of) || here::database(path).is_some() {
            continue;
        }
        let beside = here::beside(path).filter_map(|one| logs.get(&one));
        let all: Vec<_> = std::iter::once(log).chain(beside).collect();
        let wrote = copying.room.as_ref().map_or(0, here::Room::wrote);
        // As the other machine says, which may be anything.
        let size = all
            .iter()
            .fold(0, |sum: u64, one| sum.saturating_add(one.size));
        if !copying.fits(&of, size).await? {
            continue;
        }
        let mut wholes = Vec::new();
        let mut stuck = None;
        for log in &all {
            match whole(state, home, log, copying).await {
                Ok(Some(whole)) => wholes.push(whole),
                Ok(None) => break,
                Err(Fails::Here(why)) => {
                    stuck = Some(why);
                    break;
                }
                Err(Fails::There(why)) => return Err(why),
            }
        }
        if let Some(why) = stuck {
            copying.counts(|one| one.undoes(wrote));
            copying.sticks(&of, why);
            continue;
        }
        if wholes.len() < all.len() {
            copying.counts(|one| one.undoes(wrote));
            more |= copying.begins_anew(&of);
            continue;
        }
        copying.counts(here::Room::ends);
        let lands = move |_: &Path, _: &str| {
            let wholes: Option<Vec<_>> = wholes.into_iter().collect();
            wholes.map_or(Ok(()), here::Whole::land)
        };
        match unless_in_the_way(&copying.afar.kept, path, lands).await {
            Ok(_) => _ = copying.done.insert(of),
            Err(why) => {
                copying.counts(|one| one.undoes(wrote));
                copying.sticks(&of, why);
            }
        }
    }
    Ok(more)
}

/// Why a file could not be copied whole: what is wrong with this machine, or with the other.
enum Fails {
    Here(String),
    There(String),
}

/// Reads all of a file, None where it is another by now, or shorter, and nothing in it where
/// something is in the way of its copy. Where a part of it fails, that part is tried again: from the
/// start, a long one might never be read to its end.
async fn whole(
    state: &mut State,
    home: &Home,
    log: &Log,
    copying: &mut Copying<'_>,
) -> Result<Option<Option<here::Whole>>, Fails> {
    let kept = copying.afar.kept.as_path();
    let begun = unless_in_the_way(kept, &log.path, here::Whole::of).await;
    let Some(mut whole) = begun.map_err(Fails::Here)? else {
        return Ok(Some(None));
    };
    while whole.size < log.size {
        let piece = Piece {
            from: whole.size,
            to: log.size.min(whole.size + state.piece),
            log: log.clone(),
            was: 0,
            have: 0,
            of: String::new(),
        };
        let said = match opens(state, copying).await {
            Ok(()) => reads(state, home, &[piece], copying).await,
            why => why.map(|()| None),
        };
        let said = match said {
            Err(_) if copying.tries() => {
                state.anchor = None;
                tokio::time::sleep(AGAIN).await;
                continue;
            }
            said => said.map_err(Fails::There)?,
        };
        let Some(data) = said.and_then(|mut all| all.pop().flatten()) else {
            return Ok(None);
        };
        let size = data.len() as u64;
        let adds = move |_: &Path, _: &str| whole.adds(&data).map(|()| whole);
        copying.failing = None;
        whole = blocks(kept, &log.path, adds).await.map_err(Fails::Here)?;
        copying.counts(|one| one.writes(size));
    }
    Ok(Some(Some(whole)))
}

/// The copying for one program, as long as it runs.
pub(super) struct Tail {
    copies: Arc<Copies>,
    controller: Arc<dyn ControllerSession>,
    /// Where the program was started: its session may be moved while it still ends there.
    afar: Afar,
    told: Option<Told>,
    /// Whether the program may be the CLI of its session.
    is_cli: bool,
    /// What was copied of the conversations of the CLI before it, and whether a last copy of that
    /// was stopped for it.
    copied: BTreeSet<String>,
    stopped: bool,
    /// Set as the program ends, after which only the last copy is made.
    over: CancellationToken,
    /// What copies until then.
    ticks: Mutex<Option<JoinHandle<()>>>,
    /// Whether it is counted no more.
    left: AtomicBool,
}

impl Tail {
    /// Copies for one program from now on.
    pub fn of(
        copies: Arc<Copies>,
        controller: Arc<dyn ControllerSession>,
        afar: Afar,
        told: Option<Told>,
        is_cli: bool,
    ) -> Arc<Self> {
        let (mut copied, mut stopped) = (BTreeSet::new(), false);
        {
            let mut ended = lock(&copies.ended);
            ended.running += 1;
            ended.named.extend(afar.conversation.clone());
            if is_cli {
                ended.clis += 1;
                copied = std::mem::take(&mut ended.copied);
                stopped = *copies.lasts.borrow() > 0;
                std::mem::take(&mut ended.next).cancel();
            }
        }
        let over = CancellationToken::new();
        let tail = Arc::new(Self {
            copies,
            controller,
            afar,
            told,
            is_cli,
            copied,
            stopped,
            over: over.clone(),
            ticks: Mutex::default(),
            left: AtomicBool::new(false),
        });
        let ticks = Arc::downgrade(&tail);
        let ticks = tokio::spawn(async move {
            let mut next = Instant::now() + EVERY;
            loop {
                tokio::select! {
                    () = over.cancelled() => return,
                    () = tokio::time::sleep_until(next) => {}
                }
                let Some(tail) = ticks.upgrade() else {
                    return;
                };
                // From when it began: how long a copy takes is not to be waited beside.
                next = Instant::now() + EVERY;
                let mut copying = tail.copying(Takes::Some, over.clone());
                tail.copies.follows(&mut copying).await;
            }
        });
        *lock(&tail.ticks) = Some(ticks);
        tail
    }

    fn copying(&self, takes: Takes, stop: CancellationToken) -> Copying<'_> {
        let (controller, told) = (&self.controller, self.told.as_ref());
        self.copies
            .copying(controller, &self.afar, told, takes, stop)
    }

    /// Copies all there is, now that the program has ended and was counted out ([`Self::leaves`]);
    /// or, beside a CLI of its session that still runs, all that is copied of one that does. It ends
    /// however far it is once `lapses` does.
    pub async fn ends(&self, last: Option<Last>, lapses: impl Future<Output = ()>) {
        // The copy under way is given up at once, and lets go of what this needs.
        let ticks = lock(&self.ticks).take();
        if let Some(ticks) = ticks {
            let _ = ticks.await;
        }
        if let Some(told) = &self.told {
            self.lands(told).await;
        }
        let Some(last) = last else {
            let mut copying = self.copying(Takes::Lines, CancellationToken::new());
            self.copies.finishes(&mut copying, lapses).await;
            return;
        };
        // One whose home is gone with it has left nothing to be copied later.
        if self.told.is_none() {
            lock(&self.copies.ended).afar = Some(self.afar.clone());
        }
        let (controller, told) = (&self.controller, self.told.as_ref());
        let copies = &self.copies;
        copies
            .copies_all(controller, &self.afar, told, &last, lapses)
            .await;
    }

    /// Counts out one whose program never was, and says whether what the CLI before it kept is not
    /// all here, the last copy of that having been stopped for nothing.
    pub fn is_for_nothing(&self) -> bool {
        self.leaves();
        let mut ended = lock(&self.copies.ended);
        if ended.clis == 0 {
            ended.copied.extend(self.copied.iter().cloned());
        }
        let is_all = ended.named.is_subset(&ended.copied);
        ended.clis == 0 && !is_all && (ended.afar.is_some() || self.stopped)
    }

    /// Makes the copy again that was stopped for a program that never was.
    pub async fn makes_up(&self, lapses: impl Future<Output = ()>) {
        if lock(&self.copies.ended).afar.is_none() {
            let why = "that was stopped for a CLI that did not start, and its home is gone";
            return self.copies.gives_up(&self.afar, why);
        }
        self.copies.catches_up(&self.controller, lapses).await;
    }

    async fn lands(&self, told: &Told) {
        let (brought, kept) = (told.brought(), self.afar.kept.clone());
        let copying = self.copying(Takes::All, CancellationToken::new());
        let (profile, patterns) = (self.copies.profile.clone(), copying.patterns);
        let landed = blocking(move || landed(&brought, &profile, &patterns, &kept));
        if let Some(why) = landed.await.unwrap_or_else(|why| Some(why.to_string())) {
            self.copies.gives_up(&self.afar, &why);
        }
    }

    /// Counts it no more, now that the program has ended: before whoever is told of that may start
    /// the next. Answers what the last copy is made with, where no CLI is left.
    pub fn leaves(&self) -> Option<Last> {
        self.over.cancel();
        let mut ended = lock(&self.copies.ended);
        if !self.left.swap(true, Ordering::Relaxed) {
            ended.running -= 1;
            ended.clis -= usize::from(self.is_cli);
        }
        (ended.clis == 0).then(|| self.copies.lasts(&ended))
    }
}

impl Drop for Tail {
    fn drop(&mut self) {
        self.leaves();
    }
}
