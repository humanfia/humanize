//! The repository an environment's working directory is in, as its panel reads and changes it.
//!
//! Every path is one from the root of the repository, which is what `git status` says.

use serde_json::{Map, Value, json};

use super::repository::{self, Side};
use super::rewinding::{Holds, Machine, elsewhere};
use super::{
    Answered, CLOSED, Desk, Env, PATIENCE, SNIFFED, encoded, flag, int, members, no, path,
};
use crate::seam::Failure;
use crate::seam::env::Ran;
use crate::session::lock;

/// How large a side of a diff may be, in bytes, before it is said to be binary and not sent.
const DIFFED: usize = 8 << 20;
/// How much of what git said when it refused is said on, in characters.
const SAID: usize = 2000;

const GIT: &str = concat!(include_str!("../envs/partial.sh"), include_str!("git.sh"));
const SIDES: &str = include_str!("sides.sh");

const ROOT: &str = "g rev-parse --show-toplevel";
/// Where a partial clone is without what is compared to tell what was renamed and changed at once,
/// only what was renamed as it is is told, here and in a diff.
const STATUS: &str = "s() { g status --porcelain=v2 -z --branch --untracked-files=all \"$@\"; }
s 2>/dev/null || s --find-renames=100%";
/// A signature is looked at by a program the repository may name, so none is.
const LOG: &str = "if g rev-parse -q --verify HEAD >/dev/null; then
  g log --no-show-signature -z -n \"$1\" --format=%H%x1f%P%x1f%an%x1f%aI%x1f%s
fi";
/// Before the first commit nothing is renamed.
const RENAMES: &str = "if g rev-parse -q --verify HEAD >/dev/null; then
  d() { g diff --no-ext-diff --no-textconv --cached -z --name-status \"$@\"; }
  d -M 2>/dev/null || d -M100%
fi";
/// Its hooks may fetch what they like, but in a partial clone whose git cannot be told otherwise
/// than for them too that it may not.
const COMMIT: &str = "if ! is_partial; then shut=
elif git --no-lazy-fetch version >/dev/null 2>&1; then shut=GIT_NO_LAZY_FETCH=1
fi
g commit -q \"$@\" && g rev-parse HEAD";

/// Changed, new and deleted alike.
pub(super) const STAGE: &str = "g add -A -- \"$@\"";
pub(super) const UNSTAGE: &str = include_str!("unstage.sh");
pub(super) const DISCARD: &str = include_str!("discard.sh");
/// How a script ends that did some of what was asked, and says why not the rest.
const IN_PART: i32 = 7;

impl Env {
    /// Runs one script in the repository at `top`, and answers what it printed; or what git said
    /// where it would not.
    async fn gits(&self, top: &str, script: &str, args: &[&str]) -> Result<String, Failure> {
        printed(self.git(top, script, args).await?)
    }

    async fn git(&self, top: &str, script: &str, args: &[&str]) -> Result<Ran, Failure> {
        let args: Vec<&str> = [top].into_iter().chain(args.iter().copied()).collect();
        self.runs(&format!("{GIT}{script}"), &args).await
    }

    /// The root of its repository. One in no repository has no git, as one without git has none.
    async fn top(&self) -> Result<String, Failure> {
        self.needs(if self.has("git_worktree") {
            "git_worktree"
        } else {
            "git"
        })?;
        if let Some(top) = lock(&self.top).clone() {
            return Ok(top);
        }
        match self.gits(".", ROOT, &[]).await {
            Ok(top) => Ok(lock(&self.top)
                .insert(top.trim_end_matches('\n').to_owned())
                .clone()),
            Err(why) if why.kind == "GitError" => Err(self.lacks("git")),
            Err(why) => Err(why),
        }
    }

    fn rewinds(&self) -> Result<(), Failure> {
        if self.has("rewind") {
            return Ok(());
        }
        Err(self.lacks("git"))
    }
}

/// What a script printed, or what git said where it would not.
fn printed(ran: Ran) -> Result<String, Failure> {
    if ran.status == 0 {
        return Ok(ran.stdout);
    }
    let said = [ran.stderr.trim(), ran.stdout.trim()];
    let said = said.into_iter().find(|one| !one.is_empty());
    let said = said.map_or(format!("git exited {}", ran.status), str::to_owned);
    Err(Failure::new(
        "GitError",
        said.chars().take(SAID).collect::<String>(),
    ))
}

/// The paths said, of which there is one at least.
fn paths(said: &Map<String, Value>) -> Result<Vec<&str>, Failure> {
    let paths = said.get("paths").and_then(Value::as_array);
    let paths = paths.filter(|some| !some.is_empty());
    paths
        .and_then(|some| {
            let some = some
                .iter()
                .map(|one| one.as_str().filter(|one| !one.is_empty()));
            some.collect()
        })
        .ok_or_else(|| no("paths are a list of paths"))
}

impl Desk {
    pub(super) async fn git_status(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        Ok(repository::status(
            &env.gits(&top, STATUS, &[]).await?,
            &top,
        ))
    }

    pub(super) async fn git_diff(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        let path = path(said)?;
        let index = format!("={path}");
        let (old, new) = if flag(said, "staged") {
            let printed = env.gits(&top, RENAMES, &[]).await?;
            let from = repository::renamed(&printed, path).unwrap_or(path);
            (format!("HEAD:{from}"), index)
        } else {
            (index, format!("@{path}"))
        };
        let most = DIFFED.to_string();
        let sides = repository::sides(&env.gits(&top, SIDES, &[&most, &old, &new]).await?);
        let is_binary = |one: &Side| match one {
            Side::Nothing => false,
            Side::TooLarge => true,
            Side::Holds(data) => data[..data.len().min(SNIFFED)].contains(&0),
        };
        let binary = sides.iter().any(is_binary);
        let [old, new] = sides.map(|one| match one {
            Side::Holds(data) => Some(encoded(data)),
            _ => None,
        });
        Ok(members(json!({"old": old, "new": new, "binary": binary})))
    }

    pub(super) async fn git_log(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        let limit = int(said, "limit", 50)?.clamp(1, 1000).to_string();
        let commits = repository::log(&env.gits(&top, LOG, &[&limit]).await?);
        Ok(members(json!({ "commits": commits })))
    }

    /// Stages, unstages or discards paths, as `script` does.
    pub(super) async fn git_changes(
        &self,
        by: &str,
        said: &Map<String, Value>,
        script: &str,
        what: &str,
    ) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        let paths = paths(said)?;
        let ran = {
            let _turn = env.changing.lock().await;
            env.git(&top, script, &paths).await?
        };
        if ran.status == 0 || ran.status == IN_PART {
            let one = (paths.len() == 1).then(|| paths[0]);
            self.used(&env, by, what, one);
        }
        printed(ran).map(|_| Map::new())
    }

    /// Commits what is staged, or amends `HEAD` with it.
    pub(super) async fn git_commit(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        let message = match said.get("message") {
            None | Some(Value::Null) => "",
            Some(Value::String(message)) => message,
            Some(_) => return Err(no("the message is text")),
        };
        if message.trim().is_empty() {
            return Err(no("a commit needs a message"));
        }
        let args = ["--amend", "-m", message];
        let args = &args[usize::from(!flag(said, "amend"))..];
        let printed = {
            let _turn = env.committing.lock().await;
            env.gits(&top, COMMIT, args).await?
        };
        let head = printed.trim().lines().last().unwrap_or("");
        self.used(&env, by, "committed", None);
        Ok(members(json!({ "head": head })))
    }

    pub(super) async fn git_snapshots(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.rewinds()?;
        let kept = env.on(env.driver.snapshots(), PATIENCE).await?;
        Ok(members(json!({ "snapshots": kept })))
    }

    pub(super) async fn git_rewind(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.rewinds()?;
        let to = said.get("ref").and_then(Value::as_str).unwrap_or("");
        if to.is_empty() {
            return Err(no("what to rewind to is said"));
        }
        let mut working = elsewhere(said)?;
        let tells = self.tells.upgrade().ok_or_else(|| no(CLOSED))?;
        let (_holds, own) = Holds::takes(tells, Machine::of(&env.driver.placement()));
        working.splice(0..0, own);
        if let Some(role) = env.worked_by(&working).await? {
            return Err(no(format!("{role} is working here; stop it first")));
        }
        let rewound = env.on(env.driver.rewind(to, false), PATIENCE).await;
        if rewound.is_err() {
            // One given up writes until it is dead, which whatever is asked next waits for, though
            // nobody holds the environment any more. Till then no turn begins, and nobody is told
            // that they may go on.
            let _ = tokio::time::timeout(PATIENCE, env.driver.stat(".")).await;
        }
        rewound?;
        self.used(&env, by, "rewound", None);
        Ok(Map::new())
    }
}
