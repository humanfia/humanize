//! The logs a CLI keeps of its sessions, found and read on from where they were left.

use std::fs;
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

use crate::wire::harness::Profile;
use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use regex::Regex;
use serde_json::{Map, Value};

use crate::epic::loads;
use crate::store::beneath::opened;

/// Where the logs of one session are under a home, by the globs its CLI's profile gives, which
/// take `{ident}`. None for a session whose name is no plain file name.
pub fn found(home: &Path, profile: &Profile, ident: &str) -> Vec<PathBuf> {
    let spelled = if profile.encodes == Some(true) {
        URL_SAFE_NO_PAD.encode(ident)
    } else {
        ident.to_owned()
    };
    if matches!(spelled.as_str(), "" | "." | "..") || spelled.contains(['/', '\0']) {
        return Vec::new();
    }
    let mut found = Vec::new();
    for glob in &profile.logs {
        let parts: Vec<&str> = glob.split('/').filter(|one| !one.is_empty()).collect();
        let mut some = Vec::new();
        matching(home, &parts, &spelled, &mut some);
        some.sort();
        some.dedup();
        found.extend(some);
    }
    found
}

/// Links are passed over: none is read through.
fn matching(at: &Path, parts: &[&str], ident: &str, found: &mut Vec<PathBuf>) {
    let Some((part, rest)) = parts.split_first() else {
        return found.push(at.to_owned());
    };
    if !part.contains(['*', '?', '[']) {
        let next = at.join(part.replace("{ident}", ident));
        if next.symlink_metadata().is_ok_and(|one| !one.is_symlink()) {
            matching(&next, rest, ident, found);
        }
        return;
    }
    let deep = *part == "**";
    if deep {
        matching(at, rest, ident, found);
    }
    let Some(like) = named_like(part, ident) else {
        return;
    };
    for one in fs::read_dir(at).into_iter().flatten().flatten() {
        let Ok(kind) = one.file_type() else { continue };
        if deep && kind.is_dir() {
            matching(&one.path(), parts, ident, found);
        } else if !deep && !kind.is_symlink() {
            let name = one.file_name();
            if name.to_str().is_some_and(|name| like.is_match(name)) {
                matching(&one.path(), rest, ident, found);
            }
        }
    }
}

/// What the names one part of a glob matches are like.
fn named_like(part: &str, ident: &str) -> Option<Regex> {
    let mut like = String::from(r"\A(?s:");
    let mut rest = part;
    while let Some(next) = rest.chars().next() {
        if let Some(after) = rest.strip_prefix("{ident}") {
            like.push_str(&regex::escape(ident));
            rest = after;
            continue;
        }
        let set = rest.strip_prefix('[').and_then(|one| one.split_once(']'));
        if let Some((set, after)) = set {
            let (not, set) = set.strip_prefix('!').map_or(("", set), |set| ("^", set));
            let set = regex::escape(set).replace(r"\-", "-");
            like.push_str(&format!("[{not}{set}]"));
            rest = after;
            continue;
        }
        match next {
            '*' => like.push_str(".*"),
            '?' => like.push('.'),
            other => like.push_str(&regex::escape(other.encode_utf8(&mut [0; 4]))),
        }
        rest = &rest[next.len_utf8()..];
    }
    like.push_str(r")\z");
    Regex::new(&like).ok()
}

/// What one reading of a log came to.
pub struct Appended {
    /// The rows that are objects.
    pub rows: Vec<Map<String, Value>>,
    /// How far it has been read: to the end of a full line.
    pub at: u64,
    /// Whether there was more to read than this.
    pub more: bool,
}

/// Reads what was appended to a log since: about `most` of it, and one row at least, however
/// long. It is read as itself, and never as what a link where an agent may write leads to.
pub fn since(path: &Path, at: u64, most: usize) -> io::Result<Appended> {
    let mut from = opened(path)?;
    from.seek(SeekFrom::Start(at))?;
    let mut said = Vec::new();
    let (mut whole, mut more) = (0, true);
    while whole == 0 && more {
        let before = said.len();
        from.by_ref().take(most as u64).read_to_end(&mut said)?;
        more = said.len() - before == most;
        // A row being written is one to read the next time.
        let end = said[before..].iter().rposition(|one| *one == b'\n');
        whole = end.map_or(0, |one| before + one + 1);
    }
    let said = &said[..whole];
    let rows = said
        .split(|one| *one == b'\n')
        .filter_map(|one| match loads(one) {
            Some(Value::Object(row)) => Some(row),
            _ => None,
        });
    Ok(Appended {
        rows: rows.collect(),
        at: at + whole as u64,
        more,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const MOST: usize = 1 << 20;

    fn profile(logs: &[&str]) -> Profile {
        Profile {
            logs: logs.iter().map(|one| (*one).to_owned()).collect(),
            ..Profile::default()
        }
    }

    fn written(root: &Path, names: &[&str]) {
        for name in names {
            let at = root.join(name);
            fs::create_dir_all(at.parent().unwrap()).unwrap();
            fs::write(at, "{}\n").unwrap();
        }
    }

    fn names(root: &Path, profile: &Profile, ident: &str) -> Vec<String> {
        let all = found(root, profile, ident).into_iter();
        all.map(|one| one.strip_prefix(root).unwrap().to_str().unwrap().to_owned())
            .collect()
    }

    #[test]
    fn logs_are_found_as_their_globs_say() {
        let home = tempfile::tempdir().unwrap();
        let root = home.path();
        written(
            root,
            &[
                "projects/a/s1.jsonl",
                "projects/b/s1.jsonl",
                "projects/b/s2.jsonl",
                "projects/b/s1/subagents/x.jsonl",
                "projects/b/s1/subagents/deep/y.jsonl",
                "2026/01/rollout-9-s1.jsonl",
                "2026/01/rollout-9-xs1.jsonl",
                "odd/s[1]*.jsonl",
                "odd/s1x.jsonl",
                "données-1/s1.jsonl",
                "wire/czE.log",
            ],
        );
        let claude = [
            "projects/*/{ident}.jsonl",
            "projects/*/{ident}/subagents/**/*.jsonl",
        ];
        assert_eq!(
            names(root, &profile(&claude), "s1"),
            [
                "projects/a/s1.jsonl",
                "projects/b/s1.jsonl",
                "projects/b/s1/subagents/deep/y.jsonl",
                "projects/b/s1/subagents/x.jsonl",
            ]
        );
        let codex = profile(&["*/??/rollout-[0-9]-{ident}.jsonl"]);
        assert_eq!(names(root, &codex, "s1"), ["2026/01/rollout-9-s1.jsonl"]);
        let accented = profile(&["données-*/{ident}.jsonl"]);
        assert_eq!(names(root, &accented, "s1"), ["données-1/s1.jsonl"]);
        // A session's own name is matched as it is, whatever it holds.
        let odd = profile(&["o*/{ident}.jsonl"]);
        assert_eq!(names(root, &odd, "s[1]*"), ["odd/s[1]*.jsonl"]);
        for ident in ["", ".", "..", "../a", "a/b"] {
            assert!(names(root, &profile(&["{ident}"]), ident).is_empty());
        }
        let mut encoded = profile(&["wire/{ident}.log"]);
        encoded.encodes = Some(true);
        assert_eq!(names(root, &encoded, "s1"), ["wire/czE.log"]);
    }

    #[test]
    fn no_link_is_read_through() {
        let home = tempfile::tempdir().unwrap();
        let root = home.path().canonicalize().unwrap();
        written(&root, &["real/s1.jsonl"]);
        std::os::unix::fs::symlink(root.join("real"), root.join("linked")).unwrap();
        std::os::unix::fs::symlink(root.join("real/s1.jsonl"), root.join("s1.jsonl")).unwrap();
        assert!(names(&root, &profile(&["{ident}.jsonl"]), "s1").is_empty());
        assert_eq!(
            names(&root, &profile(&["*/{ident}.jsonl"]), "s1"),
            ["real/s1.jsonl"]
        );
        assert!(since(&root.join("real/s1.jsonl"), 0, MOST).is_ok());
        assert!(since(&root.join("s1.jsonl"), 0, MOST).is_err());
        assert!(since(&root.join("linked/s1.jsonl"), 0, MOST).is_err());
        assert!(since(&root.join("real"), 0, MOST).is_err());
        assert!(since(Path::new("real/s1.jsonl"), 0, MOST).is_err());
    }

    /// A log is read below a directory that may be searched and not listed, as the homes of a
    /// machine many share are.
    #[test]
    fn a_directory_above_need_not_be_listed() {
        use std::os::unix::fs::PermissionsExt;
        let home = tempfile::tempdir().unwrap();
        let root = home.path().canonicalize().unwrap();
        written(&root, &["above/below/s1.jsonl"]);
        let above = root.join("above");
        fs::set_permissions(&above, fs::Permissions::from_mode(0o311)).unwrap();
        let read = since(&above.join("below/s1.jsonl"), 0, MOST);
        fs::set_permissions(&above, fs::Permissions::from_mode(0o700)).unwrap();
        assert_eq!(read.unwrap().rows.len(), 1);
    }

    /// Text cut within a character, as a CLI written in JavaScript cuts it, loses no row.
    #[test]
    fn a_row_with_half_a_character_is_read() {
        let home = tempfile::tempdir().unwrap();
        let log = home.path().canonicalize().unwrap().join("log");
        fs::write(&log, "{\"text\": \"cut \\ud83d\", \"spent\": 7}\n").unwrap();
        let read = since(&log, 0, MOST).unwrap().rows;
        assert_eq!(read.len(), 1);
        assert_eq!(
            (&read[0]["spent"], &read[0]["text"]),
            (&7.into(), &"cut \u{fffd}".into())
        );
    }

    /// REQ-DAEMON-039: a row spent what it says, however much else it holds.
    #[test]
    fn a_row_is_read_however_long() {
        let home = tempfile::tempdir().unwrap();
        let log = home.path().canonicalize().unwrap().join("log");
        let image = "x".repeat(9 << 20);
        fs::write(&log, format!("{{\"spent\": 7, \"image\": \"{image}\"}}\n")).unwrap();
        assert_eq!(since(&log, 0, MOST).unwrap().rows[0]["spent"], 7);
    }

    #[test]
    fn a_log_is_read_on_to_its_last_full_line() {
        let home = tempfile::tempdir().unwrap();
        let log = home.path().canonicalize().unwrap().join("log");
        fs::write(&log, "{\"a\": 1}\nnot json\n[1]\n{\"b\"").unwrap();
        let first = since(&log, 0, MOST).unwrap();
        assert_eq!(first.rows.len(), 1);
        fs::write(&log, "{\"a\": 1}\nnot json\n[1]\n{\"b\": 2}\n").unwrap();
        let next = since(&log, first.at, MOST).unwrap();
        assert_eq!(next.rows, [serde_json::from_str("{\"b\": 2}").unwrap()]);
        assert!(since(&log, next.at, MOST).unwrap().rows.is_empty());
    }

    /// Read a part at a time, a log says each row once, one longer than a part among them.
    #[test]
    fn a_log_is_read_a_part_at_a_time() {
        let home = tempfile::tempdir().unwrap();
        let log = home.path().canonicalize().unwrap().join("log");
        let long = "x".repeat(100);
        let rows = [
            "{\"n\": 1}\n",
            "{\"n\": 2}\n",
            &format!("{{\"n\": 3, \"long\": \"{long}\"}}\n"),
            "{\"n\": 4}\n",
            "{\"n\"",
        ];
        fs::write(&log, rows.concat()).unwrap();
        for most in 1..200 {
            let (mut at, mut read, mut more) = (0, Vec::new(), true);
            while more {
                let part = since(&log, at, most).unwrap();
                read.extend(part.rows.into_iter().map(|one| one["n"].clone()));
                (at, more) = (part.at, part.more);
            }
            assert_eq!(read, [1, 2, 3, 4], "{most} at once");
            assert_eq!(at as usize, rows[..4].concat().len());
        }
    }
}
