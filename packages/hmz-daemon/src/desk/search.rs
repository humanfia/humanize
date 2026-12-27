//! The files under a working directory by name, and the lines in them.

use std::collections::{HashSet, VecDeque};

use regex::{Regex, RegexBuilder};
use serde_json::{Map, Value, json};

use super::{Answered, Desk, Env, PATIENCE, SNIFFED, decoded, flag, int, joined, members, no};
use crate::seam::Failure;
use crate::seam::env::EntryKind;

/// The most `env.find` answers, and how many it does where it is not said.
const FOUND: (i64, i64) = (100_000, 20_000);
/// The same of `env.search`.
const MATCHED: (i64, i64) = (10_000, 2_000);
/// How much a listing may come to before it is cut short, in bytes.
const LISTED: usize = 32 << 20;
/// The longest a line found is said, in characters.
const LINE: usize = 1000;

const FIND: &str = include_str!("find.sh");
const SEARCH: &str = concat!(include_str!("each.sh"), include_str!("search.sh"));

fn limited(said: &Map<String, Value>, (most, usual): (i64, i64)) -> Result<usize, Failure> {
    Ok(int(said, "limit", usual)?.clamp(1, most) as usize)
}

/// One line that matched.
#[derive(Debug, Clone, PartialEq)]
pub(super) struct Match {
    path: String,
    line: u64,
    /// From 1, in characters.
    column: usize,
    text: String,
}

impl Match {
    fn new(path: &str, line: u64, column: usize, text: &str) -> Self {
        Self {
            path: path.strip_prefix("./").unwrap_or(path).to_owned(),
            line,
            column,
            text: text.chars().take(LINE).collect(),
        }
    }

    pub fn said(&self) -> Value {
        json!({
            "path": self.path, "line": self.line, "column": self.column, "text": self.text,
        })
    }
}

/// What `rg --json` says as `{"text": ...}`, or as `{"bytes": base64}` where it is no UTF-8.
fn bytes(said: &Value) -> Vec<u8> {
    match (said["text"].as_str(), said["bytes"].as_str()) {
        (Some(text), _) => text.as_bytes().to_vec(),
        (None, Some(data)) => decoded(data).unwrap_or_default(),
        _ => Vec::new(),
    }
}

/// The matches `rg --json` printed, one for each line that matched, but for those of a file it
/// says is binary from its beginning on.
pub(super) fn of_rg(printed: &str, most: usize) -> Vec<Match> {
    let mut found: Vec<Match> = Vec::new();
    let mut of_file = 0;
    for one in printed.split('\n') {
        let Ok(said) = serde_json::from_str::<Value>(one) else {
            continue;
        };
        let data = &said["data"];
        match said["type"].as_str() {
            Some("begin") => of_file = found.len(),
            Some("end")
                if data["binary_offset"]
                    .as_u64()
                    .is_some_and(|at| at < SNIFFED as u64) =>
            {
                found.truncate(of_file);
            }
            Some("match") => found.push(of_match(data)),
            _ => {}
        }
    }
    found.truncate(most);
    found
}

fn of_match(data: &Value) -> Match {
    let path = bytes(&data["path"]);
    let line = bytes(&data["lines"]);
    let start = data["submatches"][0]["start"].as_u64().unwrap_or(0) as usize;
    let before = String::from_utf8_lossy(&line[..start.min(line.len())]);
    Match::new(
        &String::from_utf8_lossy(&path),
        data["line_number"].as_u64().unwrap_or(0),
        before.chars().count() + 1,
        String::from_utf8_lossy(&line).trim_end_matches(['\r', '\n']),
    )
}

/// Splits `12:text` where it begins with a number and what ends it.
fn numbered(said: &str) -> Option<(u64, &str)> {
    let digits = said.find(|one: char| !one.is_ascii_digit())?;
    let text = said[digits..].strip_prefix(['\0', ':'])?;
    Some((said[..digits].parse().ok()?, text))
}

/// A line a grep found: the file's name, the line's number and its text. The name ends with a
/// NUL, or with a colon where the grep could end it no other way.
pub(super) fn of_line(said: &str) -> Option<(&str, u64, &str)> {
    if let Some((path, rest)) = said.split_once('\0') {
        let (line, text) = numbered(rest)?;
        return Some((path, line, text));
    }
    said.match_indices(':').find_map(|(at, _)| {
        let (line, text) = numbered(&said[at + 1..])?;
        Some((&said[..at], line, text))
    })
}

/// The matches a grep printed, each with the column `pattern` first matches at.
pub(super) fn of_grep(printed: &str, pattern: Option<&Regex>, most: usize) -> Vec<Match> {
    let lines = printed.split('\n').filter_map(|one| {
        let (path, line, text) = of_line(one.strip_suffix('\r').unwrap_or(one))?;
        let hit = pattern.and_then(|pattern| pattern.find(text));
        let column = hit.map_or(1, |hit| text[..hit.start()].chars().count() + 1);
        Some(Match::new(path, line, column, text))
    });
    lines.take(most).collect()
}

/// What a query matches, as near as its columns are told: nothing for one only a grep can read.
pub(super) fn pattern(query: &str, regex: bool, exact: bool) -> Option<Regex> {
    let query = if regex {
        query.to_owned()
    } else {
        regex::escape(query)
    };
    let mut pattern = RegexBuilder::new(&query);
    pattern.case_insensitive(!exact).build().ok()
}

impl Env {
    /// Every file under the working directory, a directory at a time: for one with no shell.
    async fn walked(&self, most: usize) -> Answered {
        let mut paths: Vec<String> = Vec::new();
        let mut waiting = VecDeque::from([String::new()]);
        while paths.len() <= most
            && let Some(under) = waiting.pop_front()
        {
            let at = joined(self.driver.workdir(), &under);
            let at = at.trim_end_matches('/');
            let at = if at.is_empty() { "/" } else { at };
            let found = self.on(self.driver.list(at), PATIENCE).await;
            if self.closed.is_cancelled() {
                return Err(no(super::CLOSED));
            }
            // One that cannot be listed holds nothing to find.
            for one in found.unwrap_or_default() {
                let path = joined(&under, &one.name);
                match one.kind {
                    EntryKind::Dir if matches!(one.name.as_str(), ".git" | "node_modules") => {}
                    EntryKind::Dir => waiting.push_back(path),
                    _ => paths.push(path),
                }
            }
        }
        let cut = paths.len() > most || !waiting.is_empty();
        paths.truncate(most);
        Ok(members(json!({"paths": paths, "truncated": cut})))
    }
}

impl Desk {
    pub(super) async fn find(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let most = limited(said, FOUND)?;
        if !env.has("shell") {
            return env.walked(most).await;
        }
        let ran = env.runs(FIND, &[&LISTED.to_string()]).await?;
        // What follows the last NUL is nothing, or a name cut short.
        let names = ran.stdout.rsplit_once('\0').map_or("", |one| one.0);
        let mut seen = HashSet::new();
        let mut paths: Vec<&str> = names
            .split('\0')
            .map(|one| one.strip_prefix("./").unwrap_or(one))
            .filter(|one| !one.is_empty() && seen.insert(*one))
            .collect();
        let cut = ran.stdout.len() >= LISTED || paths.len() > most;
        paths.truncate(most);
        Ok(members(json!({"paths": paths, "truncated": cut})))
    }

    pub(super) async fn search(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        if !env.has("shell") {
            return Err(env.lacks("files"));
        }
        let query = said.get("query").and_then(Value::as_str).unwrap_or("");
        if query.is_empty() {
            return Err(no("what to search for is said"));
        }
        let glob = match said.get("glob") {
            None | Some(Value::Null) => "",
            Some(Value::String(glob)) => glob,
            Some(_) => return Err(no("glob is a pattern")),
        };
        let (regex, exact) = (flag(said, "regex"), flag(said, "case"));
        let most = limited(said, MATCHED)?;
        // rg says a file begins and ends around its matches: room for those.
        let lines = (most * 3 + 64).to_string();
        let (how, case) = (if regex { "E" } else { "F" }, if exact { "s" } else { "i" });
        let ran = env.runs(SEARCH, &[query, how, case, glob, &lines]).await?;
        if ran.status != 0 {
            // The tool's reason ends its first paragraph: rg first shows where in the query, and
            // may advise after a blank line.
            let why = ran.stderr.trim().split("\n\n").next().unwrap_or("");
            let why = why.rsplit('\n').next().unwrap_or("");
            return Err(no(if why.is_empty() {
                "the search failed"
            } else {
                why
            }));
        }
        let (tool, printed) = ran.stdout.split_once('\n').unwrap_or((&ran.stdout, ""));
        let mut matches = if tool.trim() == "rg" {
            of_rg(printed, most + 1)
        } else {
            of_grep(printed, pattern(query, regex, exact).as_ref(), most + 1)
        };
        let cut = matches.len() > most;
        matches.truncate(most);
        let matches: Vec<Value> = matches.iter().map(Match::said).collect();
        Ok(members(json!({"matches": matches, "truncated": cut})))
    }
}
