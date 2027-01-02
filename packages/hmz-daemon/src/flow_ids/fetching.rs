//! The checkout of a flow named by an id, fetched on the machine a worker of it runs on: by one
//! script that runs there, on this machine by itself and on another through its env driver, and so
//! through coganchor. Its git reaches the host the id names alone, with what the user of that
//! machine has set up for it there, and takes nothing of the repository's own but its files.

use std::process::Command;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::{Address, FlowId, escaped, is_commit, is_version};
use crate::catalog::git::{told_for_an_id, untold_for_an_id};
use crate::catalog::names::signed_out;
use crate::catalog::offloaded;
use crate::catalog::program::run_whole;
use crate::lifecycle::apart;
use crate::seam::Failure;
use crate::seam::env::{Command as Run, EnvDriver};

/// The script, as `/bin/sh` runs it.
const SCRIPT: &str = include_str!("fetch.sh");
/// How long fetching one repository may take.
const FETCHING: Duration = Duration::from_secs(300);
/// How long a flow's `[exec].setup` may take.
const SETTING_UP: Duration = Duration::from_secs(900);
/// What the script exits with where it refuses.
const REFUSES: i32 = 3;
/// How many lines of what git said a refusal tells.
const TOLD: usize = 3;

/// The machine it is fetched on.
#[derive(Clone)]
pub enum Machine {
    Here,
    There(Arc<dyn EnvDriver>),
}

impl Machine {
    /// As a message names it.
    pub fn shown(&self) -> String {
        match self {
            Self::Here => "this machine".to_owned(),
            Self::There(env) => env.spelled(),
        }
    }
}

/// What was fetched, and where it is on that machine.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Fetched {
    pub id: FlowId,
    pub machine: String,
    pub commit: String,
    /// The checkout, or the copy of it that a setup ran in.
    pub root: String,
    /// The flow's own directory there.
    pub at: String,
    /// Whether the machine had nothing of the repository before.
    pub first: bool,
    /// The commit the same version came to there the time before, where that was another.
    pub before: Option<String>,
}

impl Fetched {
    /// What a notice, and `fetched` of an answer, say of it.
    pub fn said(&self) -> Value {
        json!({
            "machine": self.machine,
            "repository": format!("{}/{}", self.id.host, self.id.repository),
            "version": self.id.version,
            "commit": self.commit,
            "before": self.before,
            "first": self.first,
        })
    }

    /// The same, as one line for whoever watches.
    pub fn notice(&self) -> String {
        let mut line = format!(
            "{} at {} is commit {} on {}",
            self.id.repository_shown(),
            self.id.version_shown(),
            self.commit,
            self.machine
        );
        if let Some(before) = &self.before {
            line.push_str(&format!(", where it was {before} the time before"));
        }
        if self.first {
            line.push_str(
                "; its author's code runs there as you, outside the sandbox, as it is the first \
                 of that repository there",
            );
        }
        line
    }
}

/// Fetches the repository of a flow on a machine, or finds the checkout of it there, at the commit
/// its version stands at, or at `known` where that is said.
pub async fn fetch(
    machine: &Machine,
    id: &FlowId,
    known: Option<&str>,
) -> Result<Fetched, Failure> {
    if let Some(why) = id.unfetched() {
        return Err(Failure::new("FlowRefError", why));
    }
    let args = [
        "fetch",
        &id.host,
        &id.repository,
        id.within(),
        id.version.as_deref().unwrap_or(""),
        known.unwrap_or(""),
    ];
    let args: Vec<String> = args.iter().map(|one| (*one).to_owned()).collect();
    let said = runs(machine, args, FETCHING, id.is_githubs()).await;
    answered(machine, id, said, None)
}

/// Runs the `[exec].setup` of a flow fetched, once for that flow at that commit on that machine, in
/// a copy of the whole checkout made for it; and answers that copy.
pub async fn set_up(
    machine: &Machine,
    fetched: &Fetched,
    argv: &[String],
) -> Result<Fetched, Failure> {
    let id = &fetched.id;
    let mut args = vec![
        "setup".to_owned(),
        id.host.clone(),
        id.repository.clone(),
        id.within().to_owned(),
        fetched.commit.clone(),
        "--".to_owned(),
    ];
    args.extend(argv.iter().cloned());
    let said = runs(machine, args, SETTING_UP, false).await;
    let program = argv.first().map_or("", String::as_str);
    let copy = answered(machine, id, said, Some(program))?;
    Ok(Fetched {
        root: copy.root,
        at: copy.at,
        ..fetched.clone()
    })
}

/// What the script said, and how it ended.
struct Said {
    status: i32,
    out: String,
    err: String,
}

async fn runs(
    machine: &Machine,
    args: Vec<String>,
    limit: Duration,
    is_githubs: bool,
) -> Result<Said, Failure> {
    let script = format!("set -eu\n{SCRIPT}");
    let args: Vec<String> = [untold_for_an_id(is_githubs).join(" ")]
        .into_iter()
        .chain(args)
        .collect();
    match machine {
        Machine::Here => {
            let given_up = CancellationToken::new();
            let _held = given_up.clone().drop_guard();
            let ran = offloaded(&given_up, move || {
                let mut command = Command::new("/bin/sh");
                apart(&mut command);
                told_for_an_id(&mut command, is_githubs);
                command.args(["-c", &script, "sh"]).args(&args);
                let ran = run_whole(&mut command, limit).map_err(|why| why.to_string())?;
                let status = match ran.well {
                    Some(true) => 0,
                    Some(false) if ran.err.contains("hmz-refused ") => REFUSES,
                    Some(false) => 1,
                    None => return Err(format!("it took over {} s", limit.as_secs())),
                };
                Ok(Said {
                    status,
                    out: ran.out,
                    err: ran.err,
                })
            });
            ran.await
                .map_err(|why| Failure::new("FlowRuntimeError", why))
        }
        Machine::There(env) => {
            // A login shell, for the PATH its user has there: whatever it greets with comes
            // before what the script answers.
            let mut argv = vec!["/bin/sh".to_owned(), "-lc".to_owned(), script];
            argv.push("sh".to_owned());
            argv.extend(args);
            let ran = env.exec(Run::Argv(argv), Some(limit), &[]).await?;
            Ok(Said {
                status: ran.status,
                out: ran.stdout,
                err: ran.stderr,
            })
        }
    }
}

/// What the script answered, or why it refused.
fn answered(
    machine: &Machine,
    id: &FlowId,
    said: Result<Said, Failure>,
    setup: Option<&str>,
) -> Result<Fetched, Failure> {
    let said = said?;
    let on = machine.shown();
    if said.status == 0
        && let Some(read) = read(&said.out)
    {
        return Ok(Fetched {
            id: id.clone(),
            machine: on,
            commit: read.commit,
            root: read.root,
            at: read.at,
            first: read.first,
            before: read.before,
        });
    }
    let shown = escaped(&id.written());
    let refused = said
        .err
        .lines()
        .position(|line| line.starts_with("hmz-refused "));
    let Some(refused) = refused.filter(|_| said.status == REFUSES) else {
        let why =
            told(&said.err, id).unwrap_or_else(|| format!("it ended with status {}", said.status));
        return Err(Failure::new(
            "FlowRuntimeError",
            format!("{shown} could not be fetched on {on}: {why}"),
        ));
    };
    let lines: Vec<&str> = said.err.lines().collect();
    let kind = lines[refused]["hmz-refused ".len()..].trim();
    let more: Vec<&str> = lines[refused + 1..].to_vec();
    Err(refusal(kind, &more, id, &on, setup))
}

/// Why the script refused, as the daemon says it.
fn refusal(kind: &str, more: &[&str], id: &FlowId, on: &str, setup: Option<&str>) -> Failure {
    let shown = escaped(&id.written());
    let repository = id.repository_shown();
    let git = || told(&more.join("\n"), id).map_or(String::new(), |said| format!(": {said}"));
    let within = match id.within() {
        "" => "its root".to_owned(),
        directory => escaped(directory),
    };
    let (kind, why) = match kind {
        "git-missing" => (
            "FlowNotFound",
            format!("{shown} cannot be fetched on {on}: git is not installed there"),
        ),
        "unreachable" => (
            "FlowNotFound",
            format!(
                "{shown} cannot be fetched on {on}: {repository} could not be reached{}",
                git()
            ),
        ),
        "sign-in" => (
            "FlowNotFound",
            format!(
                "{shown} cannot be fetched on {on}: {repository} asks for a sign-in that git has not there{}",
                git()
            ),
        ),
        "no-repository" => (
            "FlowNotFound",
            format!(
                "{shown} cannot be fetched on {on}: there is no repository {repository}{}",
                git()
            ),
        ),
        "no-version" => {
            let tags: Vec<String> = more
                .iter()
                .filter(|one| is_version(one))
                .map(|one| escaped(one))
                .collect();
            let why = match &id.version {
                None => format!("{shown}: {repository} has no default branch"),
                Some(version) => format!(
                    "{shown}: {repository} has no commit, tag or branch {}",
                    escaped(version)
                ),
            };
            let why = match tags.is_empty() {
                true => why,
                false => format!("{why}; its tags that end so: {}", tags.join(", ")),
            };
            ("FlowNotFound", why)
        }
        "stranger" => (
            "FlowNotFound",
            format!(
                "{shown}: no branch or tag of {repository} reaches the commit {}, so it is no commit of that repository",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "gone" => (
            "FlowNotFound",
            format!(
                "{shown}: the commit {} of {repository} is neither on {on} nor to be had from the repository any more",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "no-flow" => (
            "FlowNotFound",
            format!("{shown}: {repository} has no flow in {within}, which holds no hmz.toml"),
        ),
        "leads-out" => (
            "FlowDefinitionError",
            format!(
                "{shown}: {} leads out of the checkout of {repository}, so it is refused",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "not-private" => (
            "FlowRuntimeError",
            format!(
                "{shown} cannot be fetched on {on}: {} is not a directory only this user can write; let no other user write it",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "unjudged" => (
            "FlowRuntimeError",
            format!(
                "{shown} cannot be fetched on {on}: whether another user may write {} could not be judged, as its `ls` shows no access list",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "unhashed" => (
            "FlowRuntimeError",
            format!(
                "{shown} cannot be used on {on}: whether the files of {} are as they were put there could not be read",
                escaped(more.first().copied().unwrap_or(""))
            ),
        ),
        "being-set-up" => (
            "FlowRuntimeError",
            format!("{shown} is being set up on {on} by another call; try again once that is done"),
        ),
        "setup" => {
            let (status, said) = more
                .split_first()
                .map_or(("", &[][..]), |(one, rest)| (*one, rest));
            let said = told(&said.join("\n"), id)
                .unwrap_or_else(|| format!("it ended with status {status}"));
            let program = escaped(setup.unwrap_or(""));
            (
                "FlowDefinitionError",
                format!("{shown} could not be set up by {program} on {on}: {said}"),
            )
        }
        _ => (
            "FlowRuntimeError",
            format!("{shown} could not be fetched on {on}{}", git()),
        ),
    };
    Failure::new(kind, why)
}

/// The last lines of what a program said, with no sign-in of a URL in them and nothing that could
/// turn the text: None where it said nothing.
fn told(said: &str, id: &FlowId) -> Option<String> {
    let lines: Vec<&str> = said
        .lines()
        .map(str::trim)
        .filter(|one| !one.is_empty())
        .collect();
    let last = &lines[lines.len().saturating_sub(TOLD)..];
    if last.is_empty() {
        return None;
    }
    let url = id.url();
    let said = signed_out(&last.join(" "), [url.as_str()], "***");
    Some(escaped(&said))
}

/// What the script answers of a checkout.
struct Answered {
    commit: String,
    root: String,
    at: String,
    first: bool,
    before: Option<String>,
}

/// Reads what the script answered, after whatever a login shell greets with.
fn read(out: &str) -> Option<Answered> {
    let mut lines = out.lines().skip_while(|one| *one != "hmz-fetched").skip(1);
    let mut next = |key: &str| {
        let line = lines.next()?;
        let rest = line.strip_prefix(key)?;
        rest.strip_prefix(' ').map(str::to_owned)
    };
    let commit = next("commit")?;
    let root = next("root")?;
    let at = next("at")?;
    let first = next("first")? == "1";
    let before = next("before")?;
    is_commit(&commit).then_some(Answered {
        commit,
        root,
        at,
        first,
        before: Some(before).filter(|one| !one.is_empty()),
    })
}
