//! A failure as a report says it: what kind, and where in Humanize.

use std::collections::BTreeSet;
use std::panic::PanicHookInfo;
use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Value, json};

use super::scrub::plainer;
use crate::seam::Failure;

/// What a file is called that is not Humanize's nor installed beside it.
const THEIRS: &str = "<not Humanize>";

/// Where Python's traceback says a call was.
static CALL: LazyLock<Regex> =
    LazyLock::new(|| pattern(r#"^  File "([^"]+)", line (\d+), in (.+)"#));
/// What Python begins a traceback with, and that of a group before it, whose lines stand after a
/// margin.
const TRACEBACK: &str = "Traceback (most recent call last):";
const GROUP: &str = "  + Exception Group ";
const MARGIN: &str = "  | ";
/// What Python says between the failures of a chain, the last of which was not caught.
const CHAINED: [&str; 2] = [
    "During handling of the above exception, another exception occurred:",
    "The above exception was the direct cause of the following exception:",
];
/// The directory Humanize's own package is in, installed or in its repository.
static OURS: LazyLock<Regex> = LazyLock::new(|| {
    pattern(r"^(.*/(?:site-packages|dist-packages|packages/hmz[a-z-]*/src|_kit))/hmz/")
});
/// The directory of Humanize's own drivers, fetched or in its repository, by what hosts them.
static DRIVERS: LazyLock<Regex> =
    LazyLock::new(|| pattern(r"^(.*/(?:hmz/drivers/[^/]+|packages/hmz-drivers))/_kit/hmz/"));
/// What may be the directory of Python's own library.
static STANDARD: LazyLock<Regex> = LazyLock::new(|| pattern(r"^(.*?/lib/python3\.\d+)/"));
/// Where cargo keeps the source of a crate, and rustc its own library.
static CRATES: LazyLock<Regex> =
    LazyLock::new(|| pattern(r"^(?:.*/registry/src/[^/]+|/rustc/[^/]+)/"));

fn pattern(said: &str) -> Regex {
    Regex::new(said).expect("a pattern of this file's")
}

/// One call of a failure's traceback, by a name a report may give it.
#[derive(Debug, Clone, PartialEq, Eq)]
struct Frame {
    file: String,
    line: u64,
    function: Option<String>,
}

/// A failure, with nothing in it that must not leave this machine.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Crash {
    /// The class of the exception, or `panic`.
    kind: String,
    message: String,
    /// The outermost call first.
    frames: Vec<Frame>,
    /// Whether anything caught it.
    handled: bool,
}

impl From<&Failure> for Crash {
    /// What ended a run, by the traceback its worker sent where it did.
    fn from(why: &Failure) -> Self {
        let text = |name: &str| why.fields.get(name).and_then(Value::as_str);
        let kind = text("type").unwrap_or(&why.kind);
        // The wire cuts the message of an error, and says the whole of it among its fields.
        let message = text("message").unwrap_or(&why.message);
        let stack = own_stack(text("traceback").unwrap_or(""), text("type"), message);
        let calls: Vec<_> = stack.iter().filter_map(|one| CALL.captures(one)).collect();
        let roots = roots(
            calls
                .iter()
                .filter_map(|one| one.get(1))
                .map(|one| one.as_str()),
        );
        let frames = calls.iter().map(|call| {
            // A file of the user's is said by its line alone: what it and its functions are
            // called is theirs.
            let file = under(&call[1], &roots);
            Frame {
                line: call[2].parse().unwrap_or(0),
                function: file.is_some().then(|| call[3].trim().to_owned()),
                file: file.unwrap_or(THEIRS).to_owned(),
            }
        });
        Self {
            kind: kind.rsplit('.').next().unwrap_or(kind).to_owned(),
            message: plainer(&why.message),
            frames: frames.collect(),
            handled: true,
        }
    }
}

/// The lines that say where a failure of a class was raised itself. A traceback may hold others:
/// of what it was raised by, before it; of the members of a group, after it; and in what it says
/// and is noted with. None where they cannot be told apart.
fn own_stack<'a>(traced: &'a str, class: Option<&str>, message: &str) -> Vec<&'a str> {
    let lines: Vec<_> = traced.lines().collect();
    if traced.matches(TRACEBACK).count() == 0 {
        return stack(&lines, "");
    }
    // One in what another says stands after something else than the words of a chain.
    let begins = |at: &usize| {
        let header = lines[*at];
        (header == TRACEBACK || header.strip_prefix(GROUP) == Some(TRACEBACK))
            && match at {
                0 => true,
                1 => false,
                at => lines[at - 1].is_empty() && CHAINED.contains(&lines[at - 2]),
            }
    };
    let mut own: Option<(Vec<&str>, usize)> = None;
    let is_only = traced.matches(TRACEBACK).count() == 1;
    for at in (0..lines.len()).filter(begins) {
        let margin = if lines[at] == TRACEBACK { "" } else { MARGIN };
        let stack = stack(&lines[at + 1..], margin);
        let after = at + 1 + stack.len();
        let Some(ends) = says(&lines[after..], margin, class, message) else {
            if is_only {
                return stack;
            }
            continue;
        };
        if let Some((_, before)) = &own {
            // Raised again as it was; else either may be what the other quotes.
            let mut between = lines[*before..at].iter().filter(|one| !one.is_empty());
            if between.next().is_none_or(|one| !CHAINED.contains(one)) || between.next().is_some() {
                return Vec::new();
            }
        }
        own = Some((stack, after + ends));
    }
    own.map_or_else(Vec::new, |one| one.0)
}

/// The calls at the start of some lines, each with what is said under it.
fn stack<'a>(lines: &[&'a str], margin: &str) -> Vec<&'a str> {
    lines
        .iter()
        .map(|one| one.strip_prefix(margin).unwrap_or(one))
        .take_while(|one| one.starts_with("  "))
        .collect()
}

/// How many of some lines are a failure of this class saying this, where they begin so.
fn says(lines: &[&str], margin: &str, class: Option<&str>, message: &str) -> Option<usize> {
    let mut lines = lines.iter().map(|one| one.strip_prefix(margin));
    let mut message = message.lines();
    let first = lines.next()??;
    let named = match message.next() {
        Some(says) => first.strip_suffix(says)?.strip_suffix(": ")?,
        None => first,
    };
    let last = |one: &str| one.rsplit('.').next().map(str::to_owned);
    if class.is_some_and(|class| last(class) != last(named)) {
        return None;
    }
    let mut count = 1;
    for says in message {
        // An empty line may have lost the end of its margin.
        if lines.next()?.unwrap_or("") != says {
            return None;
        }
        count += 1;
    }
    Some(count)
}

/// The directories whose files a report names: the one Humanize is in, which what it is
/// installed beside is in too, and Python's own library.
fn roots<'a>(files: impl Iterator<Item = &'a str>) -> BTreeSet<&'a str> {
    let of = |pattern: &Regex, file: &'a str| {
        let found = pattern.captures(file)?;
        found.get(1).map(|one| one.as_str())
    };
    files
        .flat_map(|file| {
            let is_library = |at: &&str| Path::new(at).join("os.py").is_file();
            let library = of(&STANDARD, file).filter(is_library);
            [of(&OURS, file), of(&DRIVERS, file), library]
        })
        .flatten()
        .collect()
}

/// A file as its path under the deepest of some roots, or None for one of the user's own.
fn under<'a>(file: &'a str, roots: &BTreeSet<&str>) -> Option<&'a str> {
    if file.split('/').any(|one| one == "..") {
        return None;
    }
    let under = roots.iter();
    let under = under.filter_map(|root| file.strip_prefix(root)?.strip_prefix('/'));
    under.min_by_key(|one| one.len())
}

impl Crash {
    /// What a panic of this process says of itself. No file of the user's is built into it, but
    /// what a message was put together from may be anything, and only one written here is sent.
    pub(super) fn panicked(why: &PanicHookInfo<'_>) -> Self {
        let frames = why.location().map(|at| Frame {
            file: CRATES.replace(at.file(), "").into_owned(),
            line: at.line().into(),
            function: None,
        });
        Self {
            kind: "panic".to_owned(),
            message: why
                .payload()
                .downcast_ref::<&str>()
                .map_or_else(String::new, |one| plainer(one)),
            frames: frames.into_iter().collect(),
            handled: false,
        }
    }

    /// What makes another crash the same one again: its kind, and where it was raised. Where that
    /// is not known, what it says, but for its numbers, which may be new each time.
    pub(super) fn place(&self) -> (String, String, u64) {
        let (at, line) = match self.frames.last() {
            Some(last) => (last.file.clone(), last.line),
            None => (
                self.message.replace(|one: char| one.is_ascii_digit(), ""),
                0,
            ),
        };
        (self.kind.clone(), at, line)
    }

    pub(super) fn to_json(&self) -> Value {
        let frames = self.frames.iter().map(|one| {
            let mut said = json!({"filename": one.file, "abs_path": one.file, "lineno": one.line});
            if let Some(function) = &one.function {
                said["function"] = json!(function);
            }
            said
        });
        json!({
            "type": self.kind,
            "value": self.message,
            "mechanism": {"type": "generic", "handled": self.handled},
            "stacktrace": {"frames": frames.collect::<Vec<_>>()},
        })
    }
}
