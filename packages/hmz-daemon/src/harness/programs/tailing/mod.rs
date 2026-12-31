//! A copy here of what a CLI on another machine keeps its conversation in.
//!
//! A CLI of this machine keeps its conversations with those of its run, its paths answered there.
//! One on another machine keeps them under its home over there, so they are copied here as they
//! grow, laid out as that home is: a log of lines by whole lines while the CLI runs, and all of it
//! once it has ended; any other file, a database say, is written in place, so it is copied whole
//! once the CLI has ended and not before.
//!
//! It is done by short commands on that machine, through the controller alone, one that lists the
//! logs of the conversation and one that reads what is new in them ([`scripts`]). Only what the
//! profile's globs name is copied, whatever else a listing holds, and nothing is read or written
//! through a link ([`here`]). A copy that fails is tried again, and said once for each machine: it
//! is no turn's business.

mod globs;
mod here;
mod scripts;

use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, LazyLock, Mutex};
use std::time::Duration;

use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use crate::coganchor::anchor::{Anchor, Start};
use crate::coganchor::running::Status;
use crate::harness::process::Afar;
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;
use crate::session::lock;
use crate::wire::harness::Profile;

/// How long after one copy the next is made: what is new is to be here within 2 seconds.
const EVERY: Duration = Duration::from_millis(1500);
/// How long one of the commands may take.
const ASKING: Duration = Duration::from_secs(30);
/// How long the last copy may take, which the end of the program is not told before.
const LAST: Duration = Duration::from_secs(300);
/// How long the last copy is tried again where it fails, and how long after it did.
const TRYING: Duration = Duration::from_secs(10);
const AGAIN: Duration = Duration::from_millis(500);
/// The most of a log one command reads, so that a long one is read in pieces.
const MOST: u64 = 8 << 20;
/// The longest line that is copied before the CLI has ended.
const LINE: u64 = 64 << 20;
/// The most a listing may come to.
const LISTING: usize = 16 << 20;
/// How many files one command reads at most, whose names are its words.
const FILES: usize = 128;
/// How often the last copy looks again at logs that change as they are read, or are long.
const ROUNDS: usize = 4096;
/// How much of what is here already is read again, to see that the log still goes on from it.
const OVERLAP: u64 = 1 << 10;

/// The machines whose logs could not be copied, as was said already.
static SAID: LazyLock<Mutex<HashSet<String>>> = LazyLock::new(Mutex::default);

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
/// `coganchor cog --tell` has them. Removed with this.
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
/// It comes as it is laid out from the directory the variable names, so where the CLI's home is
/// further in, it is not `kept` that takes it ([`landed`]).
pub(super) fn brings(profile: &Profile, told: &Told, kept: &Path) -> Vec<String> {
    let (within, into) = match profile.home_in.as_deref().unwrap_or_default() {
        "" => (String::new(), kept.to_owned()),
        within => (format!("{within}/"), told.brought()),
    };
    let one = |root| format!("{}/{within}{root}={}", profile.home_var, into.display());
    globs::roots(profile).into_iter().map(one).collect()
}

/// Puts what was brought here of these patterns where the copies are.
fn landed(
    brought: &Path,
    profile: &Profile,
    patterns: &[String],
    kept: &Path,
) -> std::io::Result<()> {
    let home = brought.join(profile.home_in.as_deref().unwrap_or_default());
    let named: Vec<_> = patterns
        .iter()
        .filter_map(|one| globs::matching(one))
        .collect();
    for one in walkdir::WalkDir::new(&home).into_iter().flatten() {
        let path = one.path().strip_prefix(&home).ok().and_then(Path::to_str);
        let Some(path) = path.filter(|_| one.file_type().is_file()) else {
            continue;
        };
        if !named.iter().any(|glob| glob.is_match(path)) {
            continue;
        }
        let mut whole = match here::Whole::of(kept, path) {
            Err(why) if here::is_in_the_way(&why) => continue,
            whole => whole?,
        };
        let mut from = std::fs::File::open(one.path())?;
        let mut some = vec![0; 1 << 20];
        loop {
            match std::io::Read::read(&mut from, &mut some)? {
                0 => break,
                count => whole.adds(&some[..count])?,
            }
        }
        whole.lands()?;
    }
    Ok(())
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
}

/// What copies the conversations of one session, for one program of it after another.
pub(super) struct Copies {
    profile: Arc<Profile>,
    state: tokio::sync::Mutex<State>,
    ended: Mutex<Ended>,
}

/// What is known without waiting for a copy.
#[derive(Default)]
struct Ended {
    /// The conversations its CLI said it has.
    named: BTreeSet<String>,
    /// How many programs of the session run.
    running: usize,
    /// Where the last of them kept what it did not take with it.
    afar: Option<Afar>,
    /// The conversations that were copied as that one had ended.
    copied: BTreeSet<String>,
}

#[derive(Default)]
struct State {
    /// The machine, held open between two copies, and as what target.
    anchor: Option<(String, Anchor)>,
    /// Which file each log was as it was last read.
    was: HashMap<String, String>,
    /// How much of a log is read at once, where that is more for a long line of it.
    most: HashMap<String, u64>,
}

/// The copying for one program, as long as it runs.
pub(super) struct Tail {
    copies: Arc<Copies>,
    controller: Arc<dyn ControllerSession>,
    /// Where the program was started: its session may be moved while it still ends there.
    afar: Afar,
    told: Option<Told>,
    /// Set as the program ends, after which only the last copy is made.
    over: CancellationToken,
    /// Whether it is counted no more.
    left: AtomicBool,
}

impl Copies {
    pub fn of(profile: Arc<Profile>) -> Arc<Self> {
        Arc::new(Self {
            profile,
            state: tokio::sync::Mutex::default(),
            ended: Mutex::default(),
        })
    }

    /// Has a conversation copied that the CLI said it has, from the next copy on.
    pub fn names(&self, conversation: &str) {
        lock(&self.ended).named.insert(conversation.to_owned());
    }

    /// Whether the session's CLI has ended, and what it said it had was not all copied then.
    pub fn is_behind(&self) -> bool {
        let ended = lock(&self.ended);
        ended.running == 0 && ended.afar.is_some() && !ended.named.is_subset(&ended.copied)
    }

    /// Copies all there is of what is behind.
    pub async fn catches_up(&self, controller: &Arc<dyn ControllerSession>) {
        let afar = lock(&self.ended).afar.clone();
        if let Some(afar) = afar {
            self.copies_all(controller, &afar, None).await;
        }
    }

    /// Copies all there is, now that the CLI has ended, trying again for a while where it fails.
    async fn copies_all(
        &self,
        controller: &Arc<dyn ControllerSession>,
        afar: &Afar,
        told: Option<&Told>,
    ) {
        let since = Instant::now();
        let mut named = lock(&self.ended).named.clone();
        while !self.copies(controller, afar, told, true, ROUNDS).await {
            if since.elapsed() > TRYING {
                return;
            }
            tokio::time::sleep(AGAIN).await;
            named = lock(&self.ended).named.clone();
        }
        lock(&self.ended).copied.extend(named);
    }

    /// Copies what is new, or all there is, and says whether it could.
    async fn copies(
        &self,
        controller: &Arc<dyn ControllerSession>,
        afar: &Afar,
        told: Option<&Told>,
        whole: bool,
        rounds: usize,
    ) -> bool {
        let mut state = self.state.lock().await;
        let copied = async {
            let mut done = HashSet::new();
            for _ in 0..rounds {
                let goes_on = self.goes_on(&mut state, controller, told, afar, whole, &mut done);
                if !goes_on.await? {
                    break;
                }
            }
            Ok::<_, String>(())
        };
        let within = if whole { LAST } else { ASKING * 2 };
        let copied = tokio::time::timeout(within, copied).await;
        let target = &afar.target;
        let Err(why) = copied.unwrap_or_else(|_| Err("it takes too long".to_owned())) else {
            lock(&SAID).remove(target);
            return true;
        };
        // Opened anew the next time, whatever it is that is wrong with it.
        state.anchor = None;
        if lock(&SAID).insert(target.clone()) {
            let name = &self.profile.name;
            logs(format_args!(
                "the conversations of {name} on {target} could not be copied: {why}"
            ));
        }
        false
    }

    /// Where the conversations are looked for.
    fn patterns(&self) -> Vec<String> {
        let ended = lock(&self.ended);
        let logged = |one: &String| globs::logged(&self.profile, one);
        ended.named.iter().flat_map(logged).collect()
    }

    /// Copies once what is new, and says whether there is more.
    async fn goes_on(
        &self,
        state: &mut State,
        controller: &Arc<dyn ControllerSession>,
        told: Option<&Told>,
        afar: &Afar,
        whole: bool,
        done: &mut HashSet<String>,
    ) -> Result<bool, String> {
        let patterns = self.patterns();
        if patterns.is_empty() {
            return Ok(false);
        }
        let homes = match told {
            Some(told) => told.homes(&self.profile),
            None => vec![Home {
                at: afar.home.clone(),
                within: String::new(),
                moved: false,
            }],
        };
        let mut more = false;
        for home in homes {
            if state.anchor.as_ref().is_none_or(|one| one.0 != afar.target) {
                let opens = Anchor::open(controller, &afar.target, &[("/", "/")], None);
                let anchor = tokio::time::timeout(ASKING, opens).await;
                let anchor = anchor.map_err(|_| "it does not answer")?;
                state.anchor = Some((afar.target.clone(), anchor.map_err(|why| why.message)?));
            }
            let logs = listed(held(state)?, &home, &patterns).await?;
            more |= self.copied(state, &home, afar, logs, whole, done).await?;
        }
        Ok(more)
    }

    async fn copied(
        &self,
        state: &mut State,
        home: &Home,
        afar: &Afar,
        logs: Vec<Log>,
        whole: bool,
        done: &mut HashSet<String>,
    ) -> Result<bool, String> {
        let kept = afar.kept.as_path();
        let mut more = false;
        let mut pieces = Vec::new();
        for log in logs {
            // By its path in each home of each machine: two may hold a log of one name.
            let of = format!("{}\0{}\0{}", afar.target, home.at, log.path);
            if !globs::is_lines(&log.path) {
                if whole && !done.contains(&of) {
                    if databased(held(state)?, home, kept, &log).await? {
                        done.insert(of);
                    } else {
                        more = true;
                    }
                }
                continue;
            }
            let was = match blocks(kept, &log.path, |kept, path| here::ends(kept, path, 0)).await {
                Ok((was, _)) => was,
                Err(why) if here::is_in_the_way(&why) => continue,
                Err(why) => return Err(why.to_string()),
            };
            let is_same = state.was.get(&of).is_none_or(|one| *one == log.is);
            // One shorter than its copy, or another file by its name, is written from the start.
            let have = if is_same && log.size >= was { was } else { 0 };
            // What is here whole is looked at once more at the end: it may have been written anew.
            if log.size == have && (have == 0 && was == 0 || !whole || done.contains(&of)) {
                if have == 0 && was != 0 {
                    pieces.push((
                        was,
                        0,
                        Piece {
                            log,
                            from: 0,
                            to: 0,
                        },
                        of,
                    ));
                }
                continue;
            }
            let most = state.most.get(&of).copied().unwrap_or(MOST);
            let piece = Piece {
                from: have.saturating_sub(OVERLAP),
                to: log.size.min(have + most),
                log,
            };
            pieces.push((was, have, piece, of));
        }
        while !pieces.is_empty() {
            let (mut size, mut count) = (0, 0);
            for (_, _, piece, _) in &pieces {
                size += piece.to - piece.from;
                if count > 0 && size > MOST || count == FILES {
                    break;
                }
                count += 1;
            }
            let (mut now, mut asked) = (Vec::new(), Vec::new());
            for (was, have, piece, of) in pieces.drain(..count) {
                now.push((was, have, of));
                asked.push(piece);
            }
            let read = read(held(state)?, home, &asked).await?;
            let Some(read) = read else {
                // Cut short as it was read: read again, now for a last copy, else the next time.
                more = true;
                continue;
            };
            for (((was, have, of), piece), data) in now.into_iter().zip(asked).zip(read) {
                // It is another file by now, or shorter.
                let Some(data) = data else {
                    more = true;
                    continue;
                };
                more |= self
                    .writes(state, kept, (was, have), &piece, &of, data, whole, done)
                    .await?;
            }
        }
        Ok(more)
    }

    /// Writes what was read of a log of lines, and says whether there is more of it.
    #[expect(
        clippy::too_many_arguments,
        reason = "all there is to know of one piece"
    )]
    async fn writes(
        &self,
        state: &mut State,
        kept: &Path,
        (was, have): (u64, u64),
        piece: &Piece,
        of: &str,
        mut data: Vec<u8>,
        whole: bool,
        done: &mut HashSet<String>,
    ) -> Result<bool, String> {
        let path = &piece.log.path;
        let again = data
            .drain(..(have - piece.from) as usize)
            .collect::<Vec<_>>();
        let most = again.len() as u64;
        let last = blocks(kept, path, move |kept, path| here::ends(kept, path, most)).await;
        let last = match last {
            Err(why) if here::is_in_the_way(&why) => return Ok(false),
            last => last.map_err(|why| why.to_string())?.1,
        };
        if last != again {
            // The same file by its name, and not what it was: all of it is copied anew.
            state.was.insert(of.to_owned(), String::new());
            return Ok(true);
        }
        state.was.insert(of.to_owned(), piece.log.is.clone());
        let mut more = piece.to < piece.log.size;
        if !whole {
            let lines = data
                .iter()
                .rposition(|one| *one == b'\n')
                .map_or(0, |at| at + 1);
            data.truncate(lines);
            if lines == 0 && more {
                // One line that is longer than all of this.
                let most = (piece.to - have) * 2;
                more = most <= LINE;
                state.most.insert(of.to_owned(), most.min(LINE));
            } else {
                state.most.remove(of);
            }
        }
        if !more {
            done.insert(of.to_owned());
        }
        if data.is_empty() && was == have {
            return Ok(more);
        }
        let writes = move |kept: &Path, path: &str| here::writes(kept, path, was, have, &data);
        match blocks(kept, path, writes).await {
            Err(why) if !here::is_in_the_way(&why) => Err(why.to_string()),
            _ => Ok(more),
        }
    }
}

fn held(state: &State) -> Result<&Anchor, String> {
    let anchor = state.anchor.as_ref().map(|one| &one.1);
    anchor.ok_or_else(|| "it is not open".to_owned())
}

/// Does something with a copy here, which waits for this machine's files.
async fn blocks<T: Send + 'static>(
    kept: &Path,
    path: &str,
    does: impl FnOnce(&Path, &str) -> std::io::Result<T> + Send + 'static,
) -> std::io::Result<T> {
    let (kept, path) = (kept.to_owned(), path.to_owned());
    let done = tokio::task::spawn_blocking(move || does(&kept, &path)).await;
    done.unwrap_or_else(|why| Err(std::io::Error::other(why)))
}

/// What one of the scripts wrote, run there with these words, or why it did not.
async fn ran(
    anchor: &Anchor,
    script: &str,
    home: &Home,
    words: Vec<String>,
    most: usize,
) -> Result<Vec<u8>, String> {
    let moved = if home.moved { "moved" } else { "" };
    let argv = [
        "/bin/sh",
        "-c",
        script,
        "humanize",
        &home.at,
        &home.within,
        moved,
    ];
    let argv = argv.map(str::to_owned).into_iter().chain(words);
    let runs = async {
        let running = anchor.start(Start::new(argv, "/")).await?;
        running.collect(b"", most).await
    };
    let ran = tokio::time::timeout(ASKING, runs).await;
    let ran: Result<_, Failure> = ran.map_err(|_| "it takes too long")?;
    let ran = ran.map_err(|why| why.message)?;
    match ran.status {
        Status::Exited(0) if !ran.cut => Ok(ran.stdout),
        Status::Exited(0) => Err("it says more than is read".to_owned()),
        Status::Lost => Err("the way there is gone".to_owned()),
        status => {
            let said = String::from_utf8_lossy(&ran.stderr);
            Err(format!(
                "the shell there ended with {}: {}",
                status.code(),
                said.trim()
            ))
        }
    }
}

/// The logs there are of these patterns under a home.
async fn listed(anchor: &Anchor, home: &Home, patterns: &[String]) -> Result<Vec<Log>, String> {
    let roots: BTreeSet<_> = patterns
        .iter()
        .map(|one| match globs::root(one) {
            "" => ".".to_owned(),
            root => root.to_owned(),
        })
        .collect();
    let text = |one: &str| one.to_owned();
    let mut words: Vec<String> = roots.into_iter().collect();
    words.extend(["-type", "f", "("].map(text));
    for (at, one) in patterns.iter().enumerate() {
        words.extend((at > 0).then(|| text("-o")));
        words.extend([text("-path"), one.clone()]);
    }
    words.push(text(")"));
    let said = ran(anchor, scripts::LIST, home, words, LISTING).await?;
    let matching: Vec<_> = patterns
        .iter()
        .filter_map(|one| globs::matching(one))
        .collect();
    let logs = said.split(|one| *one == b'\n').filter_map(|line| {
        let mut parts = std::str::from_utf8(line).ok()?.splitn(3, ' ');
        let log = Log {
            size: parts.next()?.parse().ok()?,
            is: parts.next()?.to_owned(),
            path: parts.next()?.to_owned(),
        };
        // A name may be made to read as more than one line.
        let leads_away = log.path.starts_with('/') || log.path.split('/').any(|one| one == "..");
        let is_named = matching.iter().any(|one| one.is_match(&log.path));
        (is_named && !leads_away).then_some(log)
    });
    Ok(logs.collect())
}

/// What there is of each of these, None for one that is no longer the file it was or so long; or
/// None for all of them, where one was cut short as it was read.
async fn read(
    anchor: &Anchor,
    home: &Home,
    pieces: &[Piece],
) -> Result<Option<Vec<Option<Vec<u8>>>>, String> {
    let (mut words, mut sizes) = (Vec::new(), Vec::new());
    for one in pieces {
        let (from, to) = (one.from.to_string(), one.to.to_string());
        words.extend([one.log.path.clone(), one.log.is.clone(), from, to]);
        sizes.push((one.to - one.from) as usize);
    }
    let most = sizes.iter().sum::<usize>() + sizes.len() * 2;
    let said = ran(anchor, scripts::READ, home, words, most).await?;
    let mut rest = said.as_slice();
    let mut all = Vec::new();
    for size in sizes {
        if let Some(after) = rest.strip_prefix(b"-\n") {
            rest = after;
            all.push(None);
            continue;
        }
        let Some((data, after)) = rest
            .strip_prefix(b"+\n")
            .and_then(|rest| rest.split_at_checked(size))
        else {
            return Ok(None);
        };
        rest = after;
        all.push(Some(data.to_vec()));
    }
    Ok(rest.is_empty().then_some(all))
}

/// Copies a file that is written in place, whole, and says whether it was the same to its end.
async fn databased(anchor: &Anchor, home: &Home, kept: &Path, log: &Log) -> Result<bool, String> {
    let of = log.path.clone();
    let mut whole = match blocks(kept, &log.path, here::Whole::of).await {
        Err(why) if here::is_in_the_way(&why) => return Ok(true),
        whole => whole.map_err(|why| why.to_string())?,
    };
    while whole.size < log.size {
        let piece = Piece {
            log: log.clone(),
            from: whole.size,
            to: log.size.min(whole.size + MOST),
        };
        let said = read(anchor, home, &[piece]).await?;
        let Some(data) = said.and_then(|mut all| all.pop().flatten()) else {
            return Ok(false);
        };
        whole = blocks(kept, &of, move |_, _| whole.adds(&data).map(|()| whole))
            .await
            .map_err(|why| why.to_string())?;
    }
    match blocks(kept, &of, move |_, _| whole.lands()).await {
        Err(why) if !here::is_in_the_way(&why) => Err(why.to_string()),
        _ => Ok(true),
    }
}

impl Tail {
    /// Copies for one program from now on.
    pub fn of(
        copies: Arc<Copies>,
        controller: Arc<dyn ControllerSession>,
        afar: Afar,
        told: Option<Told>,
    ) -> Arc<Self> {
        {
            let mut ended = lock(&copies.ended);
            ended.running += 1;
            ended.named.extend(afar.conversation.clone());
            ended.copied.clear();
        }
        let over = CancellationToken::new();
        let tail = Arc::new(Self {
            copies,
            controller,
            afar,
            told,
            over: over.clone(),
            left: AtomicBool::new(false),
        });
        let ticks = Arc::downgrade(&tail);
        tokio::spawn(async move {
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
                tail.copies(1).await;
            }
        });
        tail
    }

    /// Copies what is new of what is copied while the CLI runs.
    async fn copies(&self, rounds: usize) {
        let (controller, told) = (&self.controller, self.told.as_ref());
        let copies = self
            .copies
            .copies(controller, &self.afar, told, false, rounds);
        copies.await;
    }

    /// Copies all there is, now that the program has ended; or, where another of its session still
    /// runs, all that is copied of one that does.
    pub async fn ends(&self) {
        self.over.cancel();
        let is_last = self.leaves();
        if let Some(told) = &self.told {
            self.lands(told).await;
        }
        if !is_last {
            return self.copies(ROUNDS).await;
        }
        // One whose home is gone with it has left nothing to be copied later.
        if self.told.is_none() {
            lock(&self.copies.ended).afar = Some(self.afar.clone());
        }
        let (controller, told) = (&self.controller, self.told.as_ref());
        self.copies.copies_all(controller, &self.afar, told).await;
    }

    async fn lands(&self, told: &Told) {
        let (brought, kept) = (told.brought(), self.afar.kept.clone());
        let (profile, patterns) = (self.copies.profile.clone(), self.copies.patterns());
        let lands = move || landed(&brought, &profile, &patterns, &kept);
        let landed = tokio::task::spawn_blocking(lands).await;
        if let Ok(Err(why)) = landed {
            let name = &self.copies.profile.name;
            logs(format_args!(
                "the conversations of {name} that were brought back could not be kept: {why}"
            ));
        }
    }

    /// Counts it no more, and says whether none is left.
    fn leaves(&self) -> bool {
        let mut ended = lock(&self.copies.ended);
        if !self.left.swap(true, Ordering::Relaxed) {
            ended.running -= 1;
        }
        ended.running == 0
    }
}

impl Drop for Tail {
    fn drop(&mut self) {
        self.over.cancel();
        self.leaves();
    }
}
