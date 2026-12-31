//! What a program is started with: the program itself, its words, its environment and what its
//! account answers. One of no session is composed here whole, held to nothing; one of a session is
//! in `held`.

use std::ffi::OsStr;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use super::MARK;
use super::homes::{Environment, Home};
use crate::accounts::profile::{credentials, hushes, installed, program_on};
use crate::coganchor::turns::Taking;
use crate::harness::composing::grants::straight;
use crate::wire::Fault;
use crate::wire::harness::{
    Account, ErrorKind, Needs, ProcessRunParams, ProcessStartParams, Profile,
};

/// What of its own surroundings this process hands to nobody.
pub(in crate::harness) const OURS: [&str; 3] =
    [MARK, "HMZ_FLOW_CALLBACK", crate::plugins::FILLED_IN];

/// What `process.start` and `process.run` both ask.
#[derive(Default)]
pub(super) struct Asked {
    pub session_id: Option<String>,
    pub account: Option<Option<Account>>,
    pub argv: Vec<String>,
    pub cwd: Option<String>,
    pub env: Environment,
    pub unset: Vec<String>,
    pub home: Option<String>,
    pub needs: Needs,
    pub answered: Vec<(String, String)>,
    pub native: bool,
    pub callbacks: Option<bool>,
    /// Whether it may be the CLI of its session, as one that is run to its end is not.
    pub is_cli: bool,
}

macro_rules! asked {
    ($($params:ident $is_cli:literal)*) => {$(
        impl From<$params> for Asked {
            fn from(said: $params) -> Self {
                Self {
                    session_id: said.session_id,
                    account: said.account,
                    argv: said.argv,
                    cwd: said.cwd,
                    env: said.env.unwrap_or_default(),
                    unset: said.unset.unwrap_or_default(),
                    home: said.home,
                    needs: said.needs.unwrap_or_default(),
                    answered: said.answered.unwrap_or_default(),
                    native: said.native == Some(true),
                    callbacks: said.callbacks,
                    is_cli: $is_cli,
                }
            }
        }
    )*};
}

asked! { ProcessStartParams true ProcessRunParams false }

fn wrong(why: impl Into<String>) -> Fault {
    ErrorKind::InvalidParams.fault(why)
}

impl Asked {
    /// Checks what can be told of it by itself.
    pub fn checked(&self) -> Result<(), Fault> {
        if self.session_id.is_none() && self.callbacks == Some(true) {
            return Err(wrong("A program of no session has no callbacks."));
        }
        let odd = |name: &String| name.is_empty() || name.contains(['=', '\0']);
        let mut names = self.env.keys().chain(&self.unset);
        if let Some(name) = names.find(|name| odd(name)) {
            return Err(wrong(format!("{name:?} is no name of a variable")));
        }
        let texts = self.argv.iter().chain(self.env.values()).chain(&self.cwd);
        if self.argv[0].is_empty() || texts.into_iter().any(|one| one.contains('\0')) {
            return Err(wrong("A word or a variable of the program cannot be so."));
        }
        for path in self.answered.iter().flat_map(|(from, to)| [from, to]) {
            if !Path::new(path).is_absolute() || path.contains('\0') {
                return Err(wrong(format!("{path:?} is no absolute path")));
            }
        }
        // The controller would take it for any run of characters.
        if let Some((from, _)) = self.answered.iter().find(|(from, _)| from.contains('*')) {
            return Err(wrong(format!("{from:?} cannot be answered")));
        }
        if !self.answered.is_empty() && !cfg!(target_os = "linux") {
            let why = "What a program opens can be answered from elsewhere on Linux alone.";
            return Err(ErrorKind::UnsupportedOperation.fault(why));
        }
        Ok(())
    }

    /// Composes one of no session, `profile` being that of its harness where it has an account.
    pub fn composed(
        self,
        profile: Option<&Profile>,
        home: Option<&Home>,
        mark: &str,
    ) -> Result<Taking, Fault> {
        let account = self.account.flatten();
        let known = account.as_ref().zip(profile);
        let own = std::env::vars_os();
        let own = own.filter_map(|(name, value)| {
            Some((name.into_string().ok()?, value.into_string().ok()?))
        });
        let mut env: Environment = own.collect();
        env.retain(|name, _| !OURS.contains(&name.as_str()));
        if let Some((account, profile)) = known {
            let given = account.env.clone().unwrap_or_default();
            let hushed = hushes(profile, &given);
            env.retain(|name, _| !hushed.contains(name));
            env.extend(given);
        }
        env.extend(self.env);

        let cwd = std::env::current_dir().unwrap_or_else(|_| "/".into());
        let cwd = self.cwd.map_or_else(|| cwd.clone(), |one| cwd.join(one));
        if !cwd.is_dir() {
            let why = format!("{} is no directory to start a program in", cwd.display());
            return Err(ErrorKind::HarnessUnrecoverable.fault(why));
        }
        let mut words = self.argv.into_iter();
        let command = words.next().unwrap_or_default();
        let program = found(&command, &cwd, env.get("PATH"))?;
        let mut argv = Vec::from([text(&program)?]);
        argv.extend(words);
        argv.extend(arguments(account.as_ref()));

        let home = homed(&mut argv, &mut env, &self.unset, home, || {
            text(&found("env", &cwd, None)?)
        })?;
        env.insert(MARK.to_owned(), mark.to_owned());

        let map = match known {
            Some((account, profile)) => {
                straight(account, profile, None)?;
                mapped(account, profile)?
            }
            None => Vec::new(),
        };
        let mut cred = json!({});
        if !map.is_empty() {
            cred["map"] = json!(map);
        }
        if !self.answered.is_empty() {
            cred["keep"] = json!(self.answered);
        }
        Ok(Taking {
            argv,
            cwd: Some(text(&cwd)?),
            env: Some(env),
            cred: Some(cred).filter(|one| *one != json!({})),
            home,
            whole: true,
            ..Taking::default()
        })
    }
}

/// The words an account adds to the CLI's own.
pub(super) fn arguments(account: Option<&Account>) -> impl Iterator<Item = String> {
    let all = account.and_then(|one| one.args.clone());
    all.into_iter().flatten()
}

/// Has a program be started in a home, as what `unset` names is taken out of its environment, and
/// says that home to the controller. `by` finds the `env` that goes ahead of the program where
/// only what is started in the home can take a variable away.
pub(super) fn homed(
    argv: &mut Vec<String>,
    env: &mut Environment,
    unset: &[String],
    home: Option<&Home>,
    by: impl FnOnce() -> Result<String, Fault>,
) -> Result<Option<Value>, Fault> {
    let (home, before) = home.map(|home| home.built(env, unset)).unzip();
    if let Some(before) = before.filter(|one| !one.is_empty()) {
        if argv[0].contains('=') {
            let why = format!("{} cannot be started without its home.", argv[0]);
            return Err(ErrorKind::HarnessUnrecoverable.fault(why));
        }
        argv.splice(0..0, std::iter::once(by()?).chain(before));
    }
    for name in unset {
        // Where the home is moved, the controller is to know from where.
        let says_home = home.as_ref().is_some_and(|one| one["variable"] == **name);
        if !says_home {
            env.remove(name);
        }
    }
    Ok(home)
}

pub(super) fn text(path: &Path) -> Result<String, Fault> {
    let said = path.to_str().map(str::to_owned);
    said.ok_or_else(|| {
        let why = format!("{} cannot be said to the controller", path.display());
        ErrorKind::HarnessUnrecoverable.fault(why)
    })
}

/// The program of a command, as one started in `cwd` with that PATH finds it.
pub(super) fn found(command: &str, cwd: &Path, path: Option<&String>) -> Result<PathBuf, Fault> {
    let is = |at: PathBuf| program_on(at.to_str()?, OsStr::new(""));
    let found = if command.contains('/') {
        is(cwd.join(command))
    } else {
        // What is relative there, or empty, is so to where the program is started: never to where
        // this process stands, which may be anybody's repository.
        let named = path.into_iter().flat_map(std::env::split_paths);
        let mut named = named.map(|one| cwd.join(one).join(command));
        named.find_map(is).or_else(|| installed(command))
    };
    found.ok_or_else(|| {
        let why = format!("{command} is not installed on this machine.");
        ErrorKind::HarnessNotInstalled.fault(why)
    })
}

/// The paths of the user's credentials, each with the account's own that answers it.
fn mapped(account: &Account, profile: &Profile) -> Result<Vec<Value>, Fault> {
    let Some(directory) = account.directory.as_ref().map(Path::new) else {
        return Ok(Vec::new());
    };
    let mut held = Vec::new();
    for (real, kept) in credentials(profile) {
        let instead = directory.join(kept);
        if !cfg!(target_os = "linux") {
            if instead.exists() {
                let why = format!("The sign-in of {} is served on Linux alone.", account.name);
                return Err(ErrorKind::UnsupportedOperation.fault(why));
            }
            continue;
        }
        let instead = text(&instead)?;
        // A program that settles a path before it opens it names it without the links in it.
        let settled = real.canonicalize().ok().filter(|one| *one != real);
        for real in [Some(real), settled].into_iter().flatten() {
            held.push(json!([text(&real)?, instead]));
        }
    }
    Ok(held)
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;

    use super::*;

    /// Where this process stands is nowhere a program is looked for: the directory may be anybody's
    /// repository. Looked for by a process of its own, which stands in one that has such programs.
    #[test]
    fn a_program_is_not_looked_for_where_this_process_stands() {
        const HOME: &str = "STANDS_BESIDE";
        if let Some(home) = std::env::var_os(HOME) {
            let nowhere = "/nonexistent".to_owned();
            let at = |command: &str| found(command, Path::new("/"), Some(&nowhere));
            let acme = Path::new(&home).join(".local/bin/acme");
            assert_eq!(at("acme").unwrap(), acme);
            assert!(at("env").unwrap().is_absolute());
            assert_eq!(at("theirs").unwrap_err().kind(), "HarnessNotInstalled");
            return;
        }
        let root = tempfile::tempdir().unwrap();
        let (home, stands) = (root.path().join("home"), root.path().join("stands"));
        let bin = home.join(".local/bin");
        for (at, names) in [(&bin, &["acme"][..]), (&stands, &["acme", "env", "theirs"])] {
            std::fs::create_dir_all(at).unwrap();
            for name in names {
                std::fs::write(at.join(name), "#!/bin/sh\n").unwrap();
                let runs = std::fs::Permissions::from_mode(0o755);
                std::fs::set_permissions(at.join(name), runs).unwrap();
            }
        }
        let ran = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "--nocapture"])
            .arg(
                concat!(
                    module_path!(),
                    "::a_program_is_not_looked_for_where_this_process_stands"
                )
                .split_once("::")
                .unwrap()
                .1,
            )
            .current_dir(&stands)
            .env("HOME", &home)
            .env(HOME, &home)
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&ran.stdout);
        assert!(
            said.contains("1 passed"),
            "{said}{}",
            String::from_utf8_lossy(&ran.stderr)
        );
    }
}
