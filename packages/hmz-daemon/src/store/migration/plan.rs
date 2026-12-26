//! What of an earlier release could be brought over: where each part of it was, and where it goes.

use std::collections::HashSet;
use std::fs;
use std::io::{self, BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::Duration;

use serde_json::{Map, Value};

use super::{is_kept, is_signed, names};
use crate::api::workspace::resolved;
use crate::epic::CHATTED;
use crate::places::Places;

const JOURNAL: &str = "epic.jsonl";
const SETTINGS: &str = "settings.yaml";
const UNIT: &str = "systemd/user/hmz-daemon.service";
/// How long systemd's manager is waited for, which the daemon does not start before.
const ASKING: Duration = Duration::from_secs(5);
/// What the desktop interface was called, and is.
const DESKTOP: [&str; 2] = ["ai.humanfia.humanize", "ai.humanfia.hmz"];

/// One thing an earlier release left, and where it goes: nowhere for what is only to be removed.
struct Item {
    from: PathBuf,
    to: Option<PathBuf>,
}

impl Item {
    fn new(from: PathBuf, to: PathBuf) -> Self {
        Self { from, to: Some(to) }
    }

    fn gone(from: PathBuf) -> Self {
        Self { from, to: None }
    }
}

/// Whether there is anything a migration would bring over or remove.
pub fn has_any(places: &Places, homes: &[PathBuf]) -> bool {
    let (mut seen, mut claimed) = (HashSet::new(), HashSet::new());
    let mut can = |one: &Item| {
        seen.insert(one.from.clone()) && can_go(one, &claimed) && {
            claimed.extend(one.to.clone());
            true
        }
    };
    items(places, homes).iter().any(|one| can(one))
}

/// Whether one can be: it is there and can be read, and its place is free.
fn can_go(one: &Item, claimed: &HashSet<PathBuf>) -> bool {
    let Ok(there) = one.from.symlink_metadata() else {
        return false;
    };
    if let Some(to) = &one.to {
        if !there.is_file() && !there.is_dir() || claimed.contains(to) {
            return false;
        }
        let parent = to.parent().unwrap_or(to);
        let from = PathBuf::from(resolved(&one.from));
        let above = to
            .ancestors()
            .skip(1)
            .find(|at| at.symlink_metadata().is_ok());
        let writes = nix::unistd::AccessFlags::W_OK | nix::unistd::AccessFlags::X_OK;
        let free = to.symlink_metadata().is_err()
            && Path::new(&resolved(parent)) == parent
            && !overlap(&from, to)
            && above.is_some_and(|at| at.is_dir() && nix::unistd::access(at, writes).is_ok());
        if !free {
            return false;
        }
    }
    let of_settings = one.from.file_name().is_some_and(|name| name == SETTINGS);
    (!of_settings || is_convertible(&one.from)) && is_readable(&one.from).is_ok()
}

fn overlap(one: &Path, other: &Path) -> bool {
    one.starts_with(other) || other.starts_with(one)
}

/// Looks at every part of a tree, following no link.
fn is_readable(at: &Path) -> io::Result<()> {
    if at.symlink_metadata()?.is_dir() {
        for one in fs::read_dir(at)? {
            is_readable(&one?.path())?;
        }
    }
    Ok(())
}

/// Whether settings of the earlier format can be written as `settings.toml` is.
fn is_convertible(at: &Path) -> bool {
    use serde_yaml_ng::Value as Yaml;
    fn holds(one: &Yaml) -> bool {
        match one {
            Yaml::Sequence(all) => all.iter().all(holds),
            Yaml::Mapping(all) => all.iter().all(|(key, one)| {
                !matches!(key, Yaml::Sequence(_) | Yaml::Mapping(_)) && holds(one)
            }),
            Yaml::Tagged(_) => false,
            _ => true,
        }
    }
    let said = fs::read_to_string(at).ok();
    let said = said.and_then(|text| serde_yaml_ng::from_str::<Yaml>(&text).ok());
    said.is_some_and(|one| (one.is_null() || one.is_mapping()) && holds(&one))
}

fn items(places: &Places, homes: &[PathBuf]) -> Vec<Item> {
    let whole = |at: &Path| PathBuf::from(resolved(at));
    let home = whole(&std::env::home_dir().unwrap_or_default());
    let (config, data) = (whole(&places.config), whole(&places.data));
    let (state, cache) = (whole(&places.state), whole(&places.cache));
    let now = [&config, &data, &state, &cache];
    let mut items = vec![Item::new(
        config.join(SETTINGS),
        config.join("settings.toml"),
    )];
    for old in homes {
        // Itself no link, though what it is in may be one.
        let above = old.parent().map(&whole).unwrap_or_default();
        let old = above.join(old.file_name().unwrap_or_default());
        let apart = !old.is_symlink() && !now.iter().any(|one| overlap(&old, one));
        if apart && is_kept(&old) {
            of_home(
                &old,
                old == home.join(".hmz"),
                [&config, &data, &state],
                &mut items,
            );
        }
    }
    let was = whole(&home.join(".cache")).join("humanize");
    if !was.is_symlink() && !now.iter().any(|one| overlap(&was, one)) {
        let (prices, shadows) = (was.join("litellm"), was.join("shadows"));
        if is_kept(&prices) {
            items.push(Item::new(prices, state.join("litellm")));
        }
        if is_kept(&shadows) {
            items.push(Item::gone(shadows));
        }
    }
    if cfg!(target_os = "macos") {
        let support = home.join("Library/Application Support");
        let [was, now] = DESKTOP.map(|one| support.join(one));
        items.push(Item::new(was, now));
    }
    items.extend(earlier_unit(&home).map(Item::gone));
    // A chat an earlier release kept among the epics.
    for (from, to) in ran(&data.join("epics"), &data) {
        if to.starts_with(data.join("chats")) {
            items.push(Item::new(from, to));
        }
    }
    items
}

/// What an earlier home holds that is known. The default one is any project's `.hmz` too, unless
/// what it holds tells it is one.
fn of_home(old: &Path, default: bool, to: [&Path; 3], items: &mut Vec<Item>) {
    let [config, data, state] = to;
    let held = names(old);
    if default && !is_signed(&held) {
        return;
    }
    let moved = held.iter().any(|one| one == ".moved");
    for name in &held {
        let from = old.join(name);
        match name.as_str() {
            "epics" | "chats" => {
                items.extend(
                    ran(&from, data)
                        .into_iter()
                        .map(|(from, to)| Item::new(from, to)),
                );
            }
            SETTINGS => items.push(Item::new(from, config.join("settings.toml"))),
            // A project's own, in a home that has moved already.
            "flows" if moved && default => {}
            "providers" | "flowverses" | "flows" | "identity" | "ai" => {
                items.push(Item::new(from, data.join(name)));
            }
            "history.jsonl" | "web-port" => items.push(Item::new(from, state.join(name))),
            ".settings.yaml.lock" | ".moved" => items.push(Item::gone(from)),
            // What is not known, or, as worktrees are, where work goes on.
            _ => {}
        }
    }
}

/// Every run a directory of epics or chats keeps, and where it goes.
fn ran(root: &Path, data: &Path) -> Vec<(PathBuf, PathBuf)> {
    let chats = root.file_name().is_some_and(|name| name == "chats");
    let mut found = Vec::new();
    for workspace in names(root) {
        let group = root.join(&workspace);
        if group.is_symlink() {
            continue;
        }
        for name in names(&group) {
            let at = group.join(&name);
            if name.starts_with('.') || at.is_symlink() || !at.is_dir() {
                continue;
            }
            if let Some(kind) = kind(&at, chats) {
                found.push((at, data.join(kind).join(&workspace).join(&name)));
            }
        }
    }
    found
}

/// Which directory a run is kept in, by what its record says it is. None for what cannot be told.
fn kind(at: &Path, chats: bool) -> Option<&'static str> {
    let (journal, chatted) = (at.join(JOURNAL), at.join(CHATTED));
    let there = |one: &Path| one.symlink_metadata().is_ok();
    let chat = chats || !there(&journal);
    let (own, other) = if chat {
        (&chatted, &journal)
    } else {
        (&journal, &chatted)
    };
    if there(other) || !own.symlink_metadata().ok()?.is_file() {
        return None;
    }
    let lines = BufReader::new(fs::File::open(own).ok()?).split(b'\n');
    let began = lines.map_while(Result::ok).find_map(|line| {
        let said: Map<String, Value> = serde_json::from_slice(&line).ok()?;
        (said.get("event")? == "began").then_some(said)
    })?;
    // One that says no kind was begun when a chat was the flow `chat`.
    let is_chat = match began.get("kind").and_then(Value::as_str) {
        Some(kind @ ("flow" | "chat")) => kind == "chat",
        _ => began.get("kind").is_none_or(Value::is_null) && began.get("flow")? == "chat",
    };
    Some(if chat || is_chat { "chats" } else { "epics" })
}

/// The unit an earlier release wrote where the user's systemd manager no longer looks.
fn earlier_unit(home: &Path) -> Option<PathBuf> {
    let earlier = PathBuf::from(resolved(&home.join(".config"))).join(UNIT);
    if !cfg!(target_os = "linux") || !earlier.symlink_metadata().ok()?.is_file() {
        return None;
    }
    // The manager's own directory, which a shell's startup files may name otherwise.
    let asked = managed().unwrap_or_default();
    let named = asked
        .lines()
        .find_map(|line| line.strip_prefix("XDG_CONFIG_HOME="));
    let now = named.map(Path::new).filter(|at| at.is_absolute())?;
    (resolved(&now.join(UNIT)) != resolved(&earlier)).then_some(earlier)
}

/// What the user's systemd manager says its environment is, or None where it does not in time.
fn managed() -> Option<String> {
    let mut ran = Command::new("systemctl")
        .args(["--user", "show-environment"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let from = ran.stdout.take()?;
    let (tells, told) = mpsc::channel();
    // Read on a thread of its own, as there is no reading a pipe up to a time.
    std::thread::spawn(move || tells.send(io::read_to_string(from).ok()));
    let said = told.recv_timeout(ASKING).ok().flatten();
    let _ = ran.kill();
    let _ = ran.wait();
    said
}
