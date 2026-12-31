//! How epics follow one another: each picked up once by the next, which names it in its `began`
//! (`picked_up`), beside it and of its workspace; and what a line of them spent.

use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value};
use unicode_general_category::{GeneralCategory, get_general_category};

use super::files::{strerror, whole};
use super::json::object;
use super::reading::{Event, is, record};
use super::spend::{Spent, dollars, owed, says};
use super::{JOURNAL, journal, name_of};
use crate::seam::money::Counting;

/// The rule what an epic spent is written under, which its `began` says (`cost_accounting`).
///
/// Raised whenever the rule comes to count more. A cost written before it may leave out what
/// could not be priced, price it short, or be accounted and not say so.
pub const ACCOUNTING: u64 = 4;
/// Where a `began` says what its line spent before it, beside a null `spent_before`, where some
/// of that is accounted rather than exact.
pub(super) const SPENT_BEFORE_ACCOUNTED: &str = "spent_before_accounted";

/// An epic's `began`, its first line. None for no epic: no record, or no line in it.
pub fn first(epic: &Path) -> io::Result<Option<Event>> {
    let opened = match File::open(epic.join(JOURNAL)) {
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            return Ok(None);
        }
        opened => opened?,
    };
    let mut reading = BufReader::new(opened);
    let mut line = Vec::new();
    // An empty line is no line.
    while line.is_empty() || line == b"\n" {
        line.clear();
        if reading.read_until(b'\n', &mut line)? == 0 {
            return Ok(None);
        }
    }
    let began = line.ends_with(b"\n").then(|| object(&line)).flatten();
    match began.filter(|one| is(one, "began")) {
        Some(began) => Ok(Some(began)),
        None => Err(io::Error::new(
            ErrorKind::InvalidData,
            "its record does not begin as an epic's does",
        )),
    }
}

/// Why the first line of an epic could not be read, as a sentence takes it.
pub(super) fn unread(why: &io::Error, epic: &Path) -> String {
    whole(why, &epic.join(JOURNAL))
}

/// Whether text can be an epic's name: one directory's, with nothing in it that does not show.
pub(super) fn plain(said: &str) -> bool {
    use GeneralCategory as Of;
    let shows = |one: char| {
        one == ' '
            || !matches!(
                get_general_category(one),
                Of::Control
                    | Of::Format
                    | Of::Surrogate
                    | Of::PrivateUse
                    | Of::Unassigned
                    | Of::LineSeparator
                    | Of::ParagraphSeparator
                    | Of::SpaceSeparator
            )
    };
    let shown = said.chars().all(|one| shows(one) && !"/\\".contains(one));
    !said.is_empty() && !said.starts_with('.') && shown
}

/// An epic's name as a record says one, or "" for what is none.
pub(super) fn named(said: Option<&Value>) -> &str {
    let said = said.and_then(Value::as_str);
    said.filter(|one| plain(one)).unwrap_or("")
}

fn picked_up(began: &Event) -> &str {
    named(began.get("picked_up"))
}

/// The epics of the line one is of, oldest first; none for a directory that holds no epic that
/// can be read.
///
/// At an epic two picked up, as an import going on from one another had claimed does, the line
/// is not one any more, and stops.
pub fn line(epic: &Path) -> Vec<PathBuf> {
    let (known, own) = (beside(epic), name_of(epic));
    let Some(began) = known.get(&own) else {
        return Vec::new();
    };
    let mut before = vec![own.as_str()];
    let mut at = picked_up(began);
    while let Some(began) = known.get(at)
        && !before.contains(&at)
    {
        before.push(at);
        at = picked_up(began);
    }
    before.reverse();
    let mut chain = before;
    let mut after: HashMap<&str, Vec<&str>> = HashMap::new();
    for (name, began) in &known {
        after.entry(picked_up(began)).or_default().push(name);
    }
    while let Some([next]) = chain
        .last()
        .and_then(|last| after.get(last))
        .map(Vec::as_slice)
        && !chain.contains(next)
    {
        chain.push(next);
    }
    chain
        .into_iter()
        .map(|name| epic.with_file_name(name))
        .collect()
}

/// The name of the first epic of the line one is of: the oldest that is named by those going on
/// from it, be it that it is no longer there or cannot be read.
pub fn origin(epic: &Path) -> String {
    let mut known = vec![name_of(epic)];
    let mut at = epic.to_owned();
    while let Ok(Some(began)) = first(&at) {
        let before = picked_up(&began);
        if before.is_empty() || known.iter().any(|one| one == before) {
            break;
        }
        at.set_file_name(before);
        known.push(before.to_owned());
    }
    known.pop().unwrap_or_default()
}

/// The `began` of every epic kept beside one, it among them, of the workspace it ran in, by name.
/// One that cannot be read is left out.
fn beside(epic: &Path) -> HashMap<String, Event> {
    let mut known = HashMap::new();
    let (Ok(Some(own)), Some(kept)) = (first(epic), epic.parent()) else {
        return known;
    };
    for one in std::fs::read_dir(kept).into_iter().flatten().flatten() {
        let at = one.path();
        let name = name_of(&at);
        if name.starts_with('.') {
            continue;
        }
        if let Ok(Some(began)) = first(&at)
            && began.get("workspace") == own.get("workspace")
        {
            known.insert(name, began);
        }
    }
    known
}

/// The epic one goes on from, kept in `beside` and of its workspace. None where it goes on from
/// none, or none such is there; an error in words where that cannot be told.
pub fn predecessor(epic: &Path, beside: &Path) -> Result<Option<PathBuf>, String> {
    let name = name_of(epic);
    let began = first(epic).map_err(|why| match why.kind() {
        ErrorKind::InvalidData => why.to_string(),
        _ => format!("{name} cannot be read ({})", strerror(&why)),
    })?;
    let Some(began) = began else {
        return Ok(None);
    };
    let named = picked_up(&began);
    if named.is_empty() {
        return Ok(None);
    }
    let at = beside.join(named);
    let before = first(&at).map_err(|why| {
        format!(
            "{name} cannot be imported: whether it goes on from {named} here cannot be told, as \
             that epic cannot be read ({})",
            unread(&why, &at)
        )
    })?;
    let same = before.is_some_and(|one| one.get("workspace") == began.get("workspace"));
    Ok(same.then_some(at))
}

/// The epics an epic's spend is counted over, newest first, and whether they end the count: at
/// the first that says what its line spent before it, or that began its line.
///
/// Walked back as far as each can be read, the whole line even past where the count ends.
struct Back {
    counting: Vec<PathBuf>,
    counted: bool,
    /// Why its line is not one, or "".
    why: &'static str,
}

fn back(epic: &Path) -> Back {
    let mut held = Back {
        counting: Vec::new(),
        counted: false,
        why: "",
    };
    let mut seen: Vec<String> = Vec::new();
    let mut workspace = None;
    let mut at = epic.to_owned();
    while let Ok(Some(began)) = first(&at) {
        let of = began.get("workspace").cloned();
        if !seen.is_empty() && of != workspace {
            held.why = "it goes on from an epic of another workspace";
            break;
        }
        workspace = of;
        seen.push(name_of(&at));
        if !held.counted {
            held.counting.push(at.clone());
        }
        let goes_on = says(&began, "picked_up");
        let before = picked_up(&began);
        if goes_on && before.is_empty() {
            held.why = "it says it goes on from no epic it could";
            break;
        }
        if seen.iter().any(|one| one == before) {
            held.why = "it goes on from itself";
            break;
        }
        held.counted |= says_before(&began) || !goes_on;
        if !goes_on {
            break;
        }
        at.set_file_name(before);
    }
    held
}

/// Why the line an epic is of is not one, or "".
pub(super) fn unlined(epic: &Path) -> &'static str {
    back(epic).why
}

fn says_before(began: &Event) -> bool {
    began.contains_key("spent_before") || began.contains_key(SPENT_BEFORE_ACCOUNTED)
}

/// What a `began` says its line spent before it. None where that is not known: a null alone, a
/// sum under both keys, or what is no sum of dollars.
pub(super) fn before(began: &Event) -> Option<Spent> {
    let said = began.get("spent_before");
    let (cost, counting) = match (said, began.get(SPENT_BEFORE_ACCOUNTED)) {
        (Some(cost), None) => (cost, Counting::Exact),
        (Some(Value::Null), Some(cost)) => (cost, Counting::Accounted),
        _ => return None,
    };
    let cost = dollars(Some(cost))?;
    Some(Spent { cost, counting })
}

/// What a line of epics spent up to one, it included, in US dollars. None where that cannot be
/// counted.
pub fn outlay(epic: &Path) -> Option<Spent> {
    let back = back(epic);
    if !back.why.is_empty() || !back.counted {
        return None;
    }
    let mut whole = Spent::NOTHING;
    let mut began = Map::new();
    for at in back.counting {
        let mut events = record(&journal(&at)).ok()?.whole().ok()?.events;
        whole = whole.and(owed(&events)?);
        if !events.is_empty() {
            began = events.swap_remove(0);
        }
    }
    if says_before(&began) {
        whole = whole.and(before(&began)?);
    }
    whole.counted()
}

/// Whether what a line of epics spent up to one is counted under [`ACCOUNTING`] throughout.
pub fn certified(epic: &Path) -> bool {
    let back = back(epic);
    let rule = |at: &PathBuf| {
        let began = first(at).ok().flatten();
        let said = began.as_ref().and_then(|one| one.get("cost_accounting"));
        said.is_some_and(|said| said.as_u64() == Some(ACCOUNTING))
    };
    back.why.is_empty() && back.counted && back.counting.iter().all(rule)
}
