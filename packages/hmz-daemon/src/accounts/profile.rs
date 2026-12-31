//! What the profile a driver gives of its CLI comes to: where its credentials are, which
//! variables it reads an account from, and how hard it thinks.

use std::collections::{BTreeMap, BTreeSet};
use std::env;
use std::ffi::{OsStr, OsString};
use std::path::{Component, Path, PathBuf};

use crate::wire::harness::{Accounting, Ask, DriverInfo, Profile, Way, Ways};

use super::store::Variables;
use crate::harness::composing::paths::real;
use crate::harness::spec::AUTO;

/// The one rung of a CLI that says nothing of its efforts.
pub const UNSAID: &str = "as configured";
/// What an effort begins with where a turn is run by several agents.
pub const SWARM: &str = "swarm";
/// The way in of variables of one's own.
pub const ENV: &str = "env";

/// The names one credential goes by among the CLIs that read it, for each that has several.
const ALIKE: [&[&str]; 5] = [
    &["CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_OAUTH_TOKEN"],
    &["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    &["MOONSHOT_API_KEY", "KIMI_API_KEY"],
    &["OPENAI_BASE_URL", "OPENAI_API_BASE"],
    &["XAI_API_KEY", "GROK_CODE_XAI_API_KEY"],
];

/// The CLIs that go to an OpenAI address for OpenAI's own models and no other, over an API that few
/// besides OpenAI speak: an account that holds one cannot be run as either, though they read it.
const OPENAI_ALONE: [&str; 2] = ["opencode", "mimo"];

/// Whether an effort is one it takes. None at all is taken by every CLI.
pub fn takes(profile: &Profile, effort: &str) -> bool {
    let swarms = profile.swarms == Some(true);
    let rung = effort.strip_prefix(SWARM).filter(|_| swarms);
    let rung = rung.unwrap_or(effort);
    let within = |all: &[String]| all.iter().any(|one| one == rung);
    rung.is_empty()
        || rung == AUTO
        || profile.efforts.is_empty()
        || profile.efforts == [UNSAID]
        || within(&profile.efforts)
        || within(profile.beyond.as_deref().unwrap_or_default())
}

pub fn asks(way: &Way) -> &[Ask] {
    way.asks.as_deref().unwrap_or_default()
}

/// Whether a way in runs the CLI's own sign-in, which needs a terminal.
pub fn signs_in(way: &Way) -> bool {
    way.argv.as_deref().is_some_and(|argv| !argv.is_empty())
}

/// Every way in, variables of one's own last where the driver takes them.
pub fn ways(profile: &Profile, accounts: Option<&Accounting>) -> Vec<Way> {
    let mut ways = profile.ways.clone().unwrap_or_default();
    if accounts.is_none_or(|one| one.ways == Ways::Any) {
        ways.push(Way {
            name: ENV.to_owned(),
            about: "variables of your own: whatever this CLI reads a key or an endpoint under"
                .to_owned(),
            ..Way::default()
        });
    }
    ways
}

/// Every variable it reads an account from.
fn variables(profile: &Profile) -> BTreeSet<&str> {
    let ways = profile.ways.iter().flatten();
    let named = ways.flat_map(|way| {
        let sets = way.sets.iter().flatten().map(|(name, _)| name.as_str());
        asks(way).iter().map(|one| one.env.as_str()).chain(sets)
    });
    let ambient = profile.ambient.iter().flatten().map(String::as_str);
    named.chain(ambient).collect()
}

/// What it is run without as an account of its own is given: every variable it reads one from, by
/// each name that has, but those the account sets itself.
pub fn hushes(profile: &Profile, given: &BTreeMap<String, String>) -> BTreeSet<String> {
    let named = variables(profile).into_iter().flat_map(|name| {
        let alike = ALIKE.iter().find(|all| all.contains(&name));
        alike.map_or_else(|| vec![name], |all| all.to_vec())
    });
    let theirs = named.filter(|name| !given.contains_key(*name));
    theirs.map(str::to_owned).collect()
}

/// The variables of an account under the names this CLI reads each by, or None where it does not
/// read them all, could not be run at the address among them, or there are none.
pub fn serves(env: &Variables, profile: &Profile) -> Option<Variables> {
    let mut reads = variables(profile);
    if OPENAI_ALONE.contains(&profile.name.as_str()) {
        reads.remove("OPENAI_BASE_URL");
        reads.remove("OPENAI_API_BASE");
    }
    let mut held = Variables::default();
    for (name, value) in env.iter() {
        let alike = ALIKE.iter().find(|all| all.contains(&name));
        let under = match alike {
            Some(all) => all.iter().find(|one| reads.contains(**one)).copied()?,
            None => reads.contains(name).then_some(name)?,
        };
        held.set(under, value);
    }
    (!held.is_empty()).then_some(held)
}

fn home() -> PathBuf {
    crate::places::home().unwrap_or_else(|| "/".into())
}

/// The CLI's own home here, started with these variables set, or taken away, beside those of this
/// process.
pub fn directory(profile: &Profile, given: &BTreeMap<String, Option<String>>) -> PathBuf {
    let said = |name: &str| match given.get(name) {
        Some(said) => said.as_ref().map(OsString::from),
        None => env::var_os(name),
    };
    let within = profile.home_in.as_deref().unwrap_or_default();
    let moved = Some(&profile.home_var).filter(|name| !name.is_empty());
    let moved = moved.and_then(|name| said(name));
    let moved = moved.filter(|one| !one.is_empty());
    match moved.map(PathBuf::from) {
        Some(moved) if within.is_empty() => moved,
        // A home of Humanize's own is an XDG directory, of which a relative one is ignored.
        Some(moved) if moved.is_absolute() || !within.starts_with("hmz/") => moved.join(within),
        _ => {
            let home = crate::places::home_where(said("HOME"));
            home.unwrap_or_else(|| "/".into()).join(&profile.home_dir)
        }
    }
}

/// Each path its credentials are at, and where in an account's directory its copy is.
pub fn credentials(profile: &Profile) -> Vec<(PathBuf, String)> {
    let creds = profile.creds.iter().flatten();
    let placed = creds.map(|said| {
        if let Some(rest) = said.strip_prefix("~/") {
            (home().join(rest), format!("user/{rest}"))
        } else if let Some(rest) = said.strip_prefix("config/") {
            let config = env::var_os("XDG_CONFIG_HOME").filter(|one| !one.is_empty());
            let config = config.map_or_else(|| home().join(".config"), PathBuf::from);
            (config.join(rest), said.clone())
        } else {
            (
                directory(profile, &BTreeMap::new()).join(said),
                format!("home/{said}"),
            )
        }
    });
    placed.collect()
}

/// What of an account's own credentials is, or is in, a link beneath the directory that all
/// `accounts` are in, where that is known: a session on the account may have left one there, and a
/// CLI signed in with it would use the sign-in of another.
pub fn linked(profile: &Profile, directory: &Path, accounts: Option<&Path>) -> Option<PathBuf> {
    // One that Humanize keeps is among all it keeps; one lent, wherever its owner has it.
    let (directory, accounts) = (normal(directory), accounts.map(normal));
    let store = accounts.as_deref().filter(|one| directory.starts_with(one));
    let store = store.or(directory.parent()).unwrap_or(&directory);
    let kept = real(store);
    let all = credentials(profile).into_iter();
    let mut all = all.map(|one| normal(&directory.join(one.1)));
    all.find(|at| {
        let straight = at.strip_prefix(store).map(|rest| kept.join(rest));
        straight.map_or(true, |straight| real(at) != straight)
    })
}

/// `os.path.normpath` of an absolute path.
pub fn normal(at: &Path) -> PathBuf {
    let mut whole = PathBuf::new();
    for one in at.components() {
        match one {
            Component::ParentDir => {
                whole.pop();
            }
            Component::CurDir => {}
            one => whole.push(one),
        }
    }
    whole
}

/// The program of a command, on PATH or where installers put one, or None where it is not here.
pub fn program(command: &str) -> Option<PathBuf> {
    program_on(command, &env::var_os("PATH").unwrap_or_default())
}

/// As [`program`], on this PATH.
pub fn program_on(command: &str, path: &OsStr) -> Option<PathBuf> {
    if command.contains('/') {
        return Some(PathBuf::from(command)).filter(|at| runs(at));
    }
    let mut within = env::split_paths(path).map(|one| one.join(command));
    within.find(|at| runs(at)).or_else(|| installed(command))
}

/// The program of a command where installers put one, by its whole path, whatever PATH says.
pub fn installed(command: &str) -> Option<PathBuf> {
    let local = home().join(".local/bin");
    let usual = ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"].map(PathBuf::from);
    let all = std::iter::once(local).chain(usual);
    let mut all = all.map(|one| one.join(command));
    all.find(|at| at.is_absolute() && runs(at))
}

fn runs(at: &Path) -> bool {
    at.is_file() && nix::unistd::access(at, nix::unistd::AccessFlags::X_OK).is_ok()
}

/// What is known of a CLI added by hand: the protocol it speaks, and nothing of its models,
/// its accounts or its efforts.
pub fn added(name: &str) -> DriverInfo {
    DriverInfo {
        profile: Profile {
            name: name.to_owned(),
            aliases: vec![name.to_owned()],
            efforts: vec![UNSAID.to_owned()],
            resumes: Some(true),
            forks: Some(true),
            ..Profile::default()
        },
        models: None,
        accounts: None,
        mirror: None,
        adoption: None,
        tally: None,
        install: None,
        traces: false,
        skills: false,
        counts: None,
    }
}
