//! Picking an epic up: whether one can be, and holding it so that one run alone does.
//!
//! A run picked up goes on in an epic of its own. A second pick-up of one epic would be two runs
//! going on from one state, each acting on whatever the run acts on outside: so it is checked and
//! made under a lock of the directory the epics are kept in (`.picking`), held until the new epic
//! is in place, which then claims the one it goes on from in that one's directory (`.taken`). What
//! cannot be told refuses a pick-up, and never reads as nothing in its way.

use std::fs::OpenOptions;
use std::io::{self, ErrorKind};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::files::{Locked, creates, locked, strerror, synced, whole};
use super::json::text;
use super::lineage::{certified, first, line, outlay, plain, unlined};
use super::reading::{Event, is, record};
use super::replay::{LOST, replays};
use super::spend::Spent;
use super::{Liveness, MIGRATED, RESUME, journal, liveness, name_of, under};
use crate::api::workspace::resolved;
use crate::catalog::git::git_told;
use crate::catalog::names;
use crate::places::Places;
use crate::seam::Failure;
use crate::session::lock;

/// The file that claims an epic for the one that goes on from it, whose name it holds.
pub const TAKEN: &str = ".taken";
/// The file a pick-up holds locked, in the directory the epics of a workspace are kept in.
pub const PICKING: &str = ".picking";

/// How long `git` may take to say whether a repository holds a commit.
const LOOKING: Duration = Duration::from_secs(20);

/// Why an epic cannot be picked up: nothing is left of the run that asked, and the epic is as it
/// was.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Uncarried {
    /// Something stands in the way.
    Stands(String),
    /// Its record is there and cannot be read now, so what it is is not known.
    Unreadable(String),
    /// It saved no progress. The one refusal the run may be started afresh after.
    Unsaved(String),
}

impl From<Uncarried> for Failure {
    fn from(why: Uncarried) -> Self {
        match why {
            Uncarried::Stands(why) => Self::refused(409, why),
            Uncarried::Unreadable(why) => Self::refused(503, why).with("unreadable", json!(true)),
            Uncarried::Unsaved(why) => Self::refused(409, why).with("unsaved", json!(true)),
        }
    }
}

/// What a run picking an epic up asks of it.
#[derive(Debug, Clone, Copy, Default)]
pub struct Check<'a> {
    /// Where the run runs, or None for the workspace the epic ran in.
    pub workspace: Option<&'a Path>,
    /// The flow it is of, as its canonical reference and as it was named, or none for whichever.
    pub flows: &'a [String],
    /// Whether what picked it up already is left unsaid, of a session that may not be told.
    pub unnamed: bool,
    /// Whether its run goes, as looked at already.
    pub live: Option<Liveness>,
}

/// Refuses an epic a run cannot pick up now, and answers its journal otherwise: what a run going
/// on from it replays, and no line a process left half written.
///
/// That it saved nothing is told last, since a run started afresh after that must have nothing
/// else in its way.
pub fn checked(places: &Places, epic: &Path, asks: &Check) -> Result<Vec<u8>, Uncarried> {
    let name = name_of(epic);
    let stands = |why: String| Err(Uncarried::Stands(why));
    let unread = |why: String| {
        Uncarried::Unreadable(format!("The record of epic {name} cannot be read: {why}."))
    };
    let live = asks.live.unwrap_or_else(|| liveness(epic));
    let none = format!(
        "{name} cannot be resumed: no epic is kept at {}",
        epic.display()
    );
    let read = match record(&journal(epic)) {
        Ok(read) => read,
        Err(why) if why.kind() == ErrorKind::NotFound => return stands(none),
        Err(why) => return Err(unread(strerror(&why))),
    };
    let events = read.whole().map_err(unread)?.events;
    let Some(began) = events.first() else {
        return stands(none);
    };
    let resumable = match began.get("resumable") {
        None => false,
        Some(Value::Bool(resumable)) => *resumable,
        Some(_) => {
            let why = "it says not whether its flow can be picked up";
            return Err(unread(why.to_owned()));
        }
    };
    // Read once its run is seen stopped, so that it is all it saved.
    let kept = match saved(epic, resumable) {
        Err(why @ Uncarried::Stands(_)) => return Err(why),
        kept => kept,
    };
    let why = elsewhere(&events);
    if !why.is_empty() {
        return stands(format!("{name} cannot be resumed here: {why}"));
    }
    if let Some(workspace) = asks.workspace {
        let here = resolved(workspace);
        let own = under(&places.epics_dir(), Path::new(&here));
        let beside = epic.parent().unwrap_or(epic);
        if resolved(beside) != resolved(&own)
            || began.get("workspace").and_then(Value::as_str) != Some(&here)
        {
            return stands(format!(
                "{name} cannot be resumed here: it is not an epic of {here}"
            ));
        }
    }
    if let Some(asked) = asks.flows.first() {
        let mut of = text(began.get("ref"));
        if of.is_empty() {
            of = text(began.get("flow"));
        }
        if !asks.flows.contains(&of) {
            let [asked, of] = [asked, &of].map(|one| names::plain(one));
            return stands(format!(
                "{name} cannot be resumed by {asked}: it is an epic of {of}"
            ));
        }
    }
    let why = unlined(epic);
    if !why.is_empty() {
        return stands(format!(
            "{name} cannot be resumed: its line is not one: {why}"
        ));
    }
    match live {
        Liveness::Running => {
            return stands(format!("{name} cannot be resumed: it is still going"));
        }
        Liveness::Unknown => {
            return stands(format!(
                "{name} cannot be resumed: nothing can tell whether it is still going"
            ));
        }
        Liveness::Stopped => {}
    }
    let why = taken(epic, began.get("workspace"), !asks.unnamed)?;
    if !why.is_empty() {
        return stands(format!("{name} cannot be resumed: {why}"));
    }
    kept
}

/// Whether a run can pick one epic up now.
pub fn picks_up(places: &Places, epic: &Path) -> bool {
    checked(places, epic, &Check::default()).is_ok()
}

/// An epic's journal as a run going on from it replays it: whole, and holding a flow call.
///
/// A `resumable` flow's epic keeps its journal from the moment it is made, so that one with none,
/// or with no line in it, has lost what it held.
pub(super) fn saved(epic: &Path, resumable: bool) -> Result<Vec<u8>, Uncarried> {
    let name = name_of(epic);
    let lost = |why: String| {
        let why = format!("{name} cannot be resumed: {why}");
        Err(Uncarried::Stands(why))
    };
    if epic.join(LOST).exists() {
        return lost("what it saved of its progress could not all be written down".to_owned());
    }
    let mut kept = match std::fs::read(epic.join(RESUME)) {
        Ok(kept) => kept,
        Err(why) if why.kind() == ErrorKind::NotFound && !resumable => Vec::new(),
        Err(why) if why.kind() == ErrorKind::NotFound => {
            return lost(format!(
                "its saved progress cannot be read: {RESUME} is not there"
            ));
        }
        Err(why) => {
            return lost(format!(
                "its saved progress cannot be read ({})",
                strerror(&why)
            ));
        }
    };
    let read = replays(&kept[..]).unwrap_or_else(|why| Err(strerror(&why)));
    let (past, holds) = match read {
        Ok(read) => read,
        Err(why) => return lost(format!("its saved progress cannot be read whole ({why})")),
    };
    if resumable && !holds {
        return lost(format!(
            "its saved progress cannot be read: {RESUME} holds no line"
        ));
    }
    if past.root.is_none() {
        let why = format!("{name} has no saved progress to resume from");
        return Err(Uncarried::Unsaved(why));
    }
    let end = kept.iter().rposition(|one| *one == b'\n');
    kept.truncate(end.map_or(0, |end| end + 1));
    Ok(kept)
}

/// Why a run cannot be picked up on this machine: it was copied as history, or imported from a
/// workspace that is not here, at that very path, holding the commit it was on. "" for one that
/// can be.
pub fn foreign(epic: &Path) -> String {
    record(&journal(epic)).map_or(String::new(), |read| elsewhere(&read.events))
}

fn elsewhere(events: &[Event]) -> String {
    if events.iter().any(|one| is(one, MIGRATED)) {
        return "the run was copied as history from an earlier release".to_owned();
    }
    // The last: one imported, exported again and imported here is on the commit it was exported
    // from the second time.
    let Some(imported) = events.iter().rev().find(|one| is(one, "imported")) else {
        return String::new();
    };
    let began = events.iter().find(|one| is(one, "began"));
    let ran_in = text(began.and_then(|one| one.get("workspace")));
    let at = Path::new(&ran_in);
    if ran_in.is_empty() || !at.is_dir() {
        let said = if ran_in.is_empty() { "unsaid" } else { &ran_in };
        return format!("the workspace it ran in, {said}, is not on this machine");
    }
    let here = resolved(at);
    if Path::new(&here) != at {
        return format!("the workspace it ran in, {ran_in}, is {here} here");
    }
    let head = text(imported.get("head"));
    if !head.is_empty() && !holds(at, &head) {
        let head: String = head.chars().take(12).collect();
        return format!("the workspace it ran in, {ran_in}, has no commit {head}");
    }
    String::new()
}

/// Whether a workspace holds a commit, or is no repository to hold one in, or there is no git to
/// ask.
fn holds(at: &Path, head: &str) -> bool {
    let commit = format!("{head}^{{commit}}");
    looks(at, &["cat-file", "-e", &commit]) || !looks(at, &["rev-parse", "--git-dir"])
}

/// Whether git says yes, run so that it reaches no other machine: with no transport allowed, and
/// no lazy fetch of what a partial clone left out. True where it cannot be asked.
fn looks(at: &Path, said: &[&str]) -> bool {
    let ran = git_told()
        .arg("-C")
        .arg(at)
        .args(said)
        .env("GIT_ALLOW_PROTOCOL", "")
        .env("GIT_NO_LAZY_FETCH", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();
    let Ok(mut ran) = ran else {
        return true;
    };
    let until = Instant::now() + LOOKING;
    loop {
        match ran.try_wait() {
            Ok(Some(status)) => return status.success(),
            Ok(None) if Instant::now() < until => std::thread::sleep(Duration::from_millis(5)),
            _ => {
                let _ = ran.kill();
                let _ = ran.wait();
                return true;
            }
        }
    }
}

/// Why an epic was picked up already, or cannot be said not to have been. "" for neither.
///
/// Its claim says so, and so does the first line of any epic beside it: one an older Humanize
/// made, which claimed nothing, or an import that went on from it after another claimed it.
fn taken(epic: &Path, workspace: Option<&Value>, name: bool) -> Result<String, Uncarried> {
    let claim_at = epic.join(TAKEN);
    let claim = match std::fs::read_to_string(&claim_at) {
        Ok(claim) => Some(claim),
        Err(why) if why.kind() == ErrorKind::NotFound => None,
        Err(why) => {
            return Ok(format!(
                "whether it was picked up cannot be told: its claim, {}, cannot be read ({})",
                claim_at.display(),
                whole(&why, &claim_at)
            ));
        }
    };
    let own = name_of(epic);
    let kept = epic.parent().unwrap_or(epic);
    let beside = listed(kept).map_err(|why| {
        Uncarried::Stands(format!(
            "{own} cannot be resumed: the epics beside it cannot be listed ({})",
            strerror(&why)
        ))
    })?;
    let claimant = claim.as_deref().map_or("", claimant);
    let mut after: Vec<String> = Vec::new();
    if !claimant.is_empty() {
        after.push(claimant.to_owned());
    }
    for one in beside {
        let its = name_of(&one);
        if its == own {
            continue;
        }
        let Ok(began) = first(&one) else {
            let which = if name {
                format!(
                    "{} cannot be read; repair it, or remove it where it is no epic",
                    one.display()
                )
            } else {
                "an epic beside it cannot be read".to_owned()
            };
            return Ok(format!(
                "whether another epic picked it up cannot be told: {which}"
            ));
        };
        if began.is_some_and(|began| {
            began.get("workspace") == workspace
                && began.get("picked_up").and_then(Value::as_str) == Some(&own)
        }) && !after.contains(&its)
        {
            after.push(its);
        }
    }
    if claim.is_none() && after.is_empty() {
        return Ok(String::new());
    }
    if !name || after.is_empty() {
        return Ok("it was picked up already".to_owned());
    }
    if after.len() > 1 {
        let all = after.join(", ");
        return Ok(format!(
            "it was picked up already by {all}: its line forks there"
        ));
    }
    let successor = &after[0];
    if !kept.join(successor).is_dir() {
        return Ok(format!(
            "it was picked up already by {successor}, which is not here: take away {} to pick it \
             up again",
            claim_at.display()
        ));
    }
    let newest = line(&kept.join(successor));
    let newest = newest.last().map_or(successor.clone(), |one| name_of(one));
    Ok(format!(
        "it was picked up already by {successor}; the newest epic of its line is {newest}"
    ))
}

/// What a directory epics are kept in holds, by name, less what is named with a dot: no epic,
/// but the directory one is made in before it is put in place.
pub(super) fn listed(kept: &Path) -> io::Result<Vec<PathBuf>> {
    let mut held = Vec::new();
    for one in std::fs::read_dir(kept)? {
        held.push(one?.path());
    }
    held.retain(|one| !name_of(one).starts_with('.'));
    held.sort();
    Ok(held)
}

/// The epics kept in one directory, held still while one of them is picked up.
pub struct Still {
    // Let go of before `_here`, which the next of this process to wait for it holds first.
    _held: Locked,
    _here: MutexGuard<'static, ()>,
}

/// Holds the epics kept in one directory still, which a pick-up does for moments and any other
/// waits for. An error says, in words, why they cannot be held.
///
/// Within one process by a lock of its own: one a file system carries between machines may be
/// held by the process rather than by what opened it.
pub fn picking(kept: &Path) -> Result<Still, String> {
    static HERE: Mutex<()> = Mutex::new(());
    let here = lock(&HERE);
    let at = kept.join(PICKING);
    let failed = |what: &str, why: &io::Error| {
        format!("{} cannot be {what} ({})", at.display(), strerror(why))
    };
    let held = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&at)
        .map_err(|why| failed("opened", &why))?;
    Ok(Still {
        _held: locked(held, libc::LOCK_EX).map_err(|why| failed("locked", &why))?,
        _here: here,
    })
}

/// An epic being picked up, as it was found once it was checked, the epics beside it held still
/// for as long as this is.
pub struct Taking {
    pub source: PathBuf,
    /// What the new epic goes on from.
    pub journal: Vec<u8>,
    /// What its line spent, it included, or None where that cannot be counted.
    pub spent: Option<Spent>,
    /// Whether that is counted under [`super::ACCOUNTING`].
    pub certified: bool,
    _still: Still,
}

/// Checks an epic to pick up in `workspace`, for a run of `flows`, and holds the epics beside it
/// still.
pub fn taking(
    places: &Places,
    source: &Path,
    workspace: &Path,
    flows: &[String],
) -> Result<Taking, Uncarried> {
    let still = picking(source.parent().unwrap_or(source)).map_err(|why| {
        Uncarried::Stands(format!("{} cannot be resumed: {why}", name_of(source)))
    })?;
    let asks = Check {
        workspace: Some(workspace),
        flows,
        ..Check::default()
    };
    let journal = checked(places, source, &asks)?;
    Ok(Taking {
        source: source.to_owned(),
        journal,
        // Read once its run is known to have stopped: the last it wrote.
        spent: outlay(source),
        certified: certified(source),
        _still: still,
    })
}

/// The epic a claim names, or "" for what is none.
fn claimant(claim: &str) -> &str {
    let name = claim.strip_suffix('\n');
    name.filter(|one| plain(one)).unwrap_or("")
}

/// Whether an epic is known not to be claimed by the one named: there is no claim, or it is
/// another's. One cut short may be the claim made, and proves nothing.
pub fn unclaimed(epic: &Path, name: &str) -> bool {
    match std::fs::read_to_string(epic.join(TAKEN)) {
        Ok(claim) => !["", name].contains(&claimant(&claim)),
        Err(why) => why.kind() == ErrorKind::NotFound,
    }
}

/// Claims an epic for the one named that goes on from it, whole and lasting a crash, and says
/// whether it did: false where one had claimed it already.
///
/// Made once that one is in place, while [`picking`] holds the epics still.
pub fn claims(epic: &Path, name: &str) -> io::Result<bool> {
    match creates(&epic.join(TAKEN), format!("{name}\n").as_bytes(), 0o600) {
        Err(why) if why.kind() == ErrorKind::AlreadyExists => return Ok(false),
        made => made?,
    }
    synced(epic).map(|()| true)
}
