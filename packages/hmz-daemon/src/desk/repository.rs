//! What git prints of a repository, read as the panels are told it.

use serde_json::{Map, Value, json};

use super::{decoded, members};

/// `git status --porcelain=v2 -z --branch` of the repository at `top`.
pub(super) fn status(printed: &str, top: &str) -> Map<String, Value> {
    let mut said = members(json!({
        "root": top, "branch": null, "head": null, "upstream": null, "ahead": 0, "behind": 0,
    }));
    let mut files: Vec<Value> = Vec::new();
    let mut records = printed.split('\0');
    while let Some(record) = records.next() {
        // How many fields come before the path, by the kind of the record.
        let (before, state) = match record.as_bytes().first() {
            Some(b'#') => {
                header(&mut said, record);
                continue;
            }
            Some(b'1') => (8, "changed"),
            Some(b'2') => (9, "changed"),
            Some(b'u') => (10, "conflict"),
            Some(b'?') => (1, "untracked"),
            _ => continue,
        };
        let fields: Vec<&str> = record.splitn(before + 1, ' ').collect();
        let Some(path) = fields.get(before) else {
            continue;
        };
        let xy = if before == 1 { "??" } else { fields[1] };
        let mut marks = xy.chars().map(String::from);
        let mut file = json!({
            "path": path, "index": marks.next(), "worktree": marks.next(), "state": state,
        });
        if before == 9 {
            file["orig"] = json!(records.next().unwrap_or(""));
        }
        files.push(file);
    }
    said.insert("files".into(), json!(files));
    said
}

fn header(said: &mut Map<String, Value>, record: &str) {
    let mut fields = record.splitn(3, ' ').skip(1);
    let (key, value) = (fields.next().unwrap_or(""), fields.next().unwrap_or(""));
    match key {
        "branch.oid" if value != "(initial)" => said.insert("head".into(), json!(value)),
        "branch.head" if value != "(detached)" => said.insert("branch".into(), json!(value)),
        "branch.upstream" => said.insert("upstream".into(), json!(value)),
        "branch.ab" => {
            let count = |one: Option<&str>| {
                let one: Option<i64> = one.and_then(|one| one.parse().ok());
                json!(one.unwrap_or(0).unsigned_abs())
            };
            let mut counts = value.split(' ');
            said.insert("ahead".into(), count(counts.next()));
            said.insert("behind".into(), count(counts.next()))
        }
        _ => None,
    };
}

/// Where a path renamed or copied came from, by `git diff --name-status -z`.
pub(super) fn renamed<'a>(printed: &'a str, path: &str) -> Option<&'a str> {
    let mut fields = printed.split('\0');
    while let Some(kind) = fields.next() {
        if kind.starts_with(['R', 'C']) {
            let from = fields.next()?;
            if fields.next()? == path {
                return Some(from);
            }
        } else if !kind.is_empty() {
            fields.next();
        }
    }
    None
}

/// One side of a diff.
#[derive(Debug, Clone, PartialEq)]
pub(super) enum Side {
    Nothing,
    TooLarge,
    Holds(Vec<u8>),
}

/// The two sides `sides.sh` printed.
pub(super) fn sides(printed: &str) -> [Side; 2] {
    let mut lines = printed.lines().map(str::trim);
    std::array::from_fn(|_| {
        let mark = lines.find(|one| !one.is_empty()).unwrap_or("");
        let body: String = lines.by_ref().take_while(|one| *one != ".").collect();
        match mark {
            "y" => decoded(&body).map_or(Side::TooLarge, Side::Holds),
            "big" => Side::TooLarge,
            _ => Side::Nothing,
        }
    })
}

/// `git log -z` of `%H %P %an %aI %s`, each apart by the unit separator.
pub(super) fn log(printed: &str) -> Vec<Value> {
    let commits = printed.split('\0').filter_map(|one| {
        let mut fields = one.trim_matches('\n').split('\x1f');
        let (hash, parents) = (fields.next()?, fields.next()?);
        let (author, date, subject) = (fields.next()?, fields.next()?, fields.next()?);
        let parents: Vec<&str> = parents.split_whitespace().collect();
        Some(json!({
            "hash": hash, "parents": parents, "author": author, "date": date,
            "subject": subject,
        }))
    });
    commits.collect()
}
