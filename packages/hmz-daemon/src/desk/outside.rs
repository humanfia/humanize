//! The environments of a run going, for whoever is not attached to it: read, written, searched
//! and run commands in, held inside their working directories.

use std::path::{Component, Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value, json};

use super::{Answered, PATIENCE, caps_of, is_under, joined, members, normal, plainly, scripted};
use crate::seam::Failure;
use crate::seam::env::{EnvDriver, Ran};
use crate::seam::run::{Derived, HeldEnv};

/// How a host with no run going refuses each of them.
pub(crate) const NO_FLOW: &str = "no flow is running, so no env is open";

/// The most of a file read, and of a stream answered, in bytes.
const MOST: usize = 1 << 20;
/// Where a line found is cut, in characters.
const LINE: usize = 400;
/// How many links are followed, as many as Linux follows.
const HOPS: usize = 40;

const GREP: &str = include_str!("grep.sh");
const REAL: &str = include_str!("real.sh");
/// Says where the working directory is, as a command run in it is told and with every link
/// followed: what its machine alone knows of one said under `~`.
const WHERE: &str = "pwd && pwd -P";

fn no(code: i64, why: impl Into<String>) -> Failure {
    Failure::refused(code, why)
}

/// An environment by the name it is asked for by.
pub(crate) struct Named {
    name: String,
    driver: Arc<dyn EnvDriver>,
}

/// The environments a run holds at its root, by role: what a derived one is known by is no name.
pub(crate) fn roots(held: Vec<(HeldEnv, Derived)>) -> Vec<Named> {
    let mut named: Vec<Named> = Vec::new();
    for (one, derived) in held {
        if derived.parent.is_none() && !named.iter().any(|had| had.name == one.role) {
            named.push(Named {
                name: one.role,
                driver: one.driver,
            });
        }
    }
    named
}

impl Named {
    /// What it offers of `read`, `write`, `exec` and `grep`.
    fn can(&self) -> Vec<&'static str> {
        let has = caps_of(&self.driver.capabilities());
        let offers = [
            ("read", "files"),
            ("write", "files"),
            ("exec", "shell"),
            ("grep", "shell"),
        ];
        let offered = offers.into_iter().filter(|one| has.contains(&one.1));
        offered.map(|one| one.0).collect()
    }

    async fn runs(&self, script: &str, args: &[&str]) -> Result<Ran, Failure> {
        let command = scripted(script, args);
        self.driver.exec(command, Some(PATIENCE), &[]).await
    }

    /// A path from the working directory, refused where it leaves it: by `..`, as an absolute
    /// path elsewhere, or through a link, which is followed here for one on this machine, and on
    /// its own machine for one elsewhere that runs commands.
    async fn inside(&self, path: &str) -> Result<String, Failure> {
        let workdir = self.driver.workdir();
        let runs = self.can().contains(&"exec");
        let outside = || no(400, format!("{path} is outside the env {}.", self.name));
        let whole = if path.starts_with('/') && workdir.starts_with('~') && runs {
            let ran = self.runs(WHERE, &[]).await?;
            let whole = normal(path);
            let mut there = ran.stdout.lines().filter(|_| ran.status == 0);
            let above = there
                .find(|one| is_under(&whole, one))
                .ok_or_else(outside)?;
            joined(workdir, relative(&whole, above))
        } else {
            normal(&joined(workdir, path))
        };
        if !is_under(&whole, workdir) {
            return Err(outside());
        }
        let relative = relative(&whole, workdir);
        if self.driver.driver() == "local" {
            let real = |one: &str| followed(Path::new(one));
            if !real(&whole).starts_with(real(workdir)) {
                return Err(outside());
            }
        } else if runs {
            let ran = self.runs(REAL, &[relative]).await?;
            let (real, found) = ran.stdout.trim().split_once('\n').unwrap_or_default();
            // One its machine cannot follow is not known to be inside.
            if ran.status != 0 || !is_under(found, real) {
                return Err(outside());
            }
        }
        Ok(relative.to_owned())
    }

    /// A file inside it, as its driver is given one: a driver takes a path that begins `~` from
    /// the home there, so such a one is given under the working directory's own path.
    async fn file(&self, path: &str) -> Result<String, Failure> {
        let relative = self.inside(path).await?;
        if relative.split('/').next() == Some("~") {
            return Ok(joined(self.driver.workdir(), &relative));
        }
        Ok(relative)
    }

    async fn read(&self, said: &Map<String, Value>) -> Answered {
        let path = text(said, "path");
        let offset = number(said, "offset", 0, 0, 1 << 62)? as usize;
        let length = number(said, "length", MOST as u64, 1, MOST as u64)? as usize;
        let read = self.driver.read(&self.file(path).await?).await;
        let data = read.map_err(|why| match why.kind.as_str() {
            "EnvFileNotFound" => no(404, format!("There is no file {path} in {}.", self.name)),
            _ => why,
        })?;
        let end = offset.saturating_add(length).min(data.len());
        Ok(members(json!({
            "text": String::from_utf8_lossy(&data[offset.min(end)..end]),
            "size": data.len(), "eof": end >= data.len(),
        })))
    }

    async fn write(&self, said: &Map<String, Value>) -> Answered {
        let data = text(said, "text").as_bytes();
        self.driver
            .write(&self.file(text(said, "path")).await?, data)
            .await?;
        Ok(members(json!({"size": data.len()})))
    }

    async fn exec(&self, said: &Map<String, Value>) -> Answered {
        let argv = said.get("argv").and_then(Value::as_array);
        let argv = argv.into_iter().flatten().filter_map(Value::as_str);
        let argv: Vec<String> = argv.map(str::to_owned).collect();
        if argv.is_empty() {
            return Err(no(400, "hosts.env.exec runs a command: give argv."));
        }
        let limit = Duration::from_secs(seconds(said)?);
        let command = crate::seam::env::Command::Argv(argv);
        let (code, out, err) = match self.driver.exec(command, Some(limit), &[]).await {
            Ok(ran) => (Some(ran.status), ran.stdout, ran.stderr),
            Err(late) if late.kind == "EnvCommandTimeout" => {
                let said = |name| text(&late.fields, name).to_owned();
                (None, said("stdout"), said("stderr"))
            }
            Err(why) => return Err(why),
        };
        Ok(members(json!({
            "code": code, "stdout": last(&out), "stderr": last(&err),
        })))
    }

    async fn grep(&self, said: &Map<String, Value>) -> Answered {
        let limit = number(said, "limit", 200, 1, 2000)? as usize;
        let path = match text(said, "path") {
            "" => ".",
            path => path,
        };
        let under = self.inside(path).await?;
        let most = (limit + 1).to_string();
        let ran = self
            .runs(GREP, &[text(said, "pattern"), &under, &most])
            .await?;
        let printed = ran.stderr.trim_end_matches('\n');
        let (why, status) = printed.rsplit_once('\n').unwrap_or(("", printed));
        let is_fine = matches!(status.trim(), "0" | "1");
        if !is_fine && ran.stdout.is_empty() && !why.trim().is_empty() {
            // Every file that cannot be read is passed over: what grep says is of the pattern.
            return Err(no(400, why.trim()));
        }
        let mut matches: Vec<Value> = ran
            .stdout
            .split('\n')
            .filter_map(super::search::of_line)
            .map(|(path, line, text)| {
                let text: String = text.chars().take(LINE).collect();
                json!({"path": normal(path), "line": line, "text": text})
            })
            .collect();
        let more = matches.len() > limit;
        matches.truncate(limit);
        Ok(members(json!({"matches": matches, "more": more})))
    }
}

fn text<'a>(said: &'a Map<String, Value>, name: &str) -> &'a str {
    said.get(name).and_then(Value::as_str).unwrap_or("")
}

/// A parameter that is a whole number of a range, and `usual` where it is left out.
fn number(
    said: &Map<String, Value>,
    key: &str,
    usual: u64,
    least: u64,
    most: u64,
) -> Result<u64, Failure> {
    let value = match said.get(key) {
        None | Some(Value::Null) => return Ok(usual),
        Some(value) => value.as_u64(),
    };
    value
        .filter(|one| (least..=most).contains(one))
        .ok_or_else(|| {
            let does = text(said, "do");
            let why = format!("{does} takes {key} as an integer from {least} to {most}.");
            no(-32602, why)
        })
}

fn seconds(said: &Map<String, Value>) -> Result<u64, Failure> {
    number(said, "seconds", 120, 1, 3600)
}

/// The last of a stream.
fn last(said: &str) -> String {
    let from = said.len().saturating_sub(MOST);
    String::from_utf8_lossy(&said.as_bytes()[from..]).into_owned()
}

/// What of a path is past one it is under.
fn relative<'a>(path: &'a str, above: &str) -> &'a str {
    let rest = path.get(above.trim_end_matches('/').len()..).unwrap_or("");
    match rest.trim_start_matches('/') {
        "" => ".",
        rest => rest,
    }
}

/// A path with every link followed, whether what it leads to is there or not.
fn followed(path: &Path) -> PathBuf {
    let mut real = PathBuf::from("/");
    let mut hops = 0;
    let mut left: Vec<PathBuf> = vec![path.to_owned()];
    while let Some(next) = left.pop() {
        let mut parts = next.components();
        let Some(part) = parts.next() else {
            continue;
        };
        left.push(parts.as_path().to_owned());
        match part {
            Component::RootDir => real = PathBuf::from("/"),
            Component::ParentDir => {
                real.pop();
            }
            Component::Normal(name) => match std::fs::read_link(real.join(name)) {
                Ok(to) if hops < HOPS => {
                    hops += 1;
                    left.push(to);
                }
                _ => real.push(name),
            },
            Component::CurDir | Component::Prefix(_) => {}
        }
    }
    real
}

/// Carries out one `hosts.env.*` on what a run holds, given up on once the run is over.
pub(crate) async fn carried(
    envs: Vec<Named>,
    said: &Map<String, Value>,
    over: impl Future<Output = ()>,
) -> Answered {
    let method = text(said, "do");
    if method == "hosts.env.list" {
        let listed = envs.iter().map(|one| {
            json!({
                "name": one.name, "kind": one.driver.driver(),
                "workdir": one.driver.workdir(), "can": one.can(),
            })
        });
        return Ok(members(json!({ "envs": listed.collect::<Vec<_>>() })));
    }
    // A command's own time, and a while for its environment to be reached.
    let mut patience = PATIENCE;
    if method == "hosts.env.exec" {
        patience += Duration::from_secs(seconds(said)?);
    }
    let name = text(said, "env");
    let env = envs.iter().find(|one| one.name == name);
    let env = env.ok_or_else(|| no(404, format!("The epic has no env {name}.")))?;
    let does = method.strip_prefix("hosts.env.").unwrap_or("");
    let what = match does {
        "read" => "read files",
        "write" => "write files",
        "exec" => "run commands",
        "grep" => "search files",
        _ => return Err(no(400, format!("no such request: '{method}'"))),
    };
    if !env.can().contains(&does) {
        return Err(no(409, format!("The env {name} cannot {what}.")));
    }
    let done = async {
        match does {
            "read" => env.read(said).await,
            "write" => env.write(said).await,
            "exec" => env.exec(said).await,
            _ => env.grep(said).await,
        }
    };
    let done = tokio::select! {
        biased;
        done = done => done,
        () = over => Err(no(409, NO_FLOW)),
        () = tokio::time::sleep(patience) => {
            Err(no(409, format!("The env {name} did not answer in time.")))
        }
    };
    done.map_err(plainly)
}
