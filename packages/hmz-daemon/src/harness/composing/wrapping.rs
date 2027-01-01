//! What the controller is told of a program beside its words: who holds it, whom it is signed in
//! as, and where its work is.

use std::collections::BTreeSet;

use serde_json::{Map, Value, json};

use super::fence::Fence;
use super::paths::text;
use super::{Held, Made, Place, account};
use crate::accounts::profile::hushes;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Profile};

/// The machine of the work, and the way there.
#[derive(Debug, Clone, Default)]
pub struct Far {
    pub target: String,
    pub workspace: Option<String>,
    pub remote_path: Option<String>,
    /// Where the work is mirrored here.
    pub shadow: Option<String>,
    pub target_paths: Vec<String>,
    /// Where its CLI is, where that is neither here nor there.
    pub harness: Option<String>,
}

/// The parameters of `turns.start` that these come to.
#[derive(Debug, Clone, Default)]
pub struct Wrapped {
    pub cog: Map<String, Value>,
    pub fence: Option<Value>,
    pub cred: Option<Value>,
    pub home: Option<Value>,
}

/// What of one program is not its session's.
#[derive(Default)]
pub struct Beside<'a> {
    pub fence: Option<Fence>,
    /// Pairs of a path and what answers it.
    pub answered: &'a [(String, String)],
    /// The virtual home it is started in, as the controller takes one.
    pub home: Option<Value>,
    /// Where it is started, as the machine of the work names that.
    pub cwd: &'a str,
}

/// Pairs as an option of a line has each, which the first `=` of it parts.
fn pairs(all: impl IntoIterator<Item = (String, String)>) -> Result<Value, Fault> {
    let said = all.into_iter().map(|(from, to)| match from.contains('=') {
        true => {
            let why = format!("{from} cannot be said to the controller");
            Err(ErrorKind::HarnessUnrecoverable.fault(why))
        }
        false => Ok(format!("{from}={to}")),
    });
    Ok(said.collect::<Result<Vec<_>, _>>()?.into())
}

/// The line that installs a CLI.
pub fn installs(profile: &Profile) -> String {
    let said = profile.installs.clone().filter(|one| !one.is_empty());
    said.unwrap_or_else(|| format!("install {} and put it on PATH", profile.name))
}

impl Held<'_> {
    /// What the controller is told of one program: `sandbox` is what the settings have put a
    /// fence up here, and `far` the machine of the work where that is another.
    pub fn wraps(
        &self,
        beside: Beside,
        far: &Far,
        made: Made,
        sandbox: &str,
    ) -> Result<Wrapped, Fault> {
        let Beside {
            mut fence,
            answered,
            home,
            cwd,
        } = beside;
        let swaps = match self.account {
            Some(one) if self.place != Place::There => account::swaps(self.profile, one)?,
            _ => Vec::new(),
        };
        if self.place == Place::Here {
            let mut cred = Map::new();
            if !swaps.is_empty() {
                cred.insert("map".to_owned(), json!(swaps));
            }
            if !answered.is_empty() {
                cred.insert("keep".to_owned(), json!(answered));
            }
            // What answers it is the controller's own program again, started within the fence.
            if let (Some(fence), Some(anchor), false) = (&mut fence, self.anchor, cred.is_empty()) {
                fence.grants(&[text(anchor)?], &[]);
            }
            return Ok(Wrapped {
                cog: Map::new(),
                fence: fence.map(|one| json!({ "policy": one.told(), "sandbox": sandbox })),
                cred: Some(Value::from(cred)).filter(|one| *one != json!({})),
                home,
            });
        }

        let mut cog = Map::new();
        let mut says = |name: &str, said: Value| {
            let is_nothing = said.is_null() || said.as_array().is_some_and(Vec::is_empty);
            if !is_nothing {
                cog.insert(name.to_owned(), said);
            }
        };
        says("target", far.target.clone().into());
        says("net", "local".into());
        says("workspace", far.workspace.clone().into());
        says("remote-path", far.remote_path.clone().into());
        says("chdir", Some(cwd).filter(|one| !one.is_empty()).into());
        // Both are options of a line, each of one word of JSON.
        says("fence", fence.map(|one| one.told().to_string()).into());
        says("home", home.map(|one| one.to_string()).into());
        if self.place == Place::There {
            says("native", true.into());
            says("installs", installs(self.profile).into());
            says("target-path", far.target_paths.clone().into());
            let mut hushed = BTreeSet::new();
            if let Some(one) = self.account {
                hushed.extend(hushes(self.profile, &one.env.clone().unwrap_or_default()));
                says("project", pairs(account::projects(self.profile, one)?)?);
            }
            // What its placement says goes before what the account hushes.
            for (name, said) in self.placed {
                match said {
                    Some(_) => drop(hushed.remove(name)),
                    None => drop(hushed.insert(name.clone())),
                }
            }
            says("hush", Vec::from_iter(hushed).into());
        } else {
            // What a key is told by is the CLI's own, and none of what it has run there.
            let own = self.account.and_then(|one| one.env.as_ref());
            let own: Vec<_> = own.into_iter().flatten().map(|one| one.0.clone()).collect();
            says("private", own.into());
            says(
                "redirect",
                pairs(swaps.into_iter().chain(answered.iter().cloned()))?,
            );
        }
        if matches!(self.place, Place::Mirror | Place::Apart) {
            says("shadow", far.shadow.clone().into());
            says("harness", far.harness.clone().into());
            let own = made.own;
            let state = own.state.iter().map(|one| text(one));
            let state = state.collect::<Result<Vec<_>, _>>()?;
            // What a CLI keeps in its state runs where that is: it may start itself anew from there.
            // Of its programs elsewhere only that machine could say which there are.
            let programs = own.programs.iter().filter(|_| self.place == Place::Mirror);
            let programs = programs
                .map(|one| text(one))
                .collect::<Result<Vec<_>, _>>()?;
            says("local-exec", [&*state, &*programs].concat().into());
            says("local-path", state.into());
        }
        Ok(Wrapped {
            cog,
            ..Wrapped::default()
        })
    }
}
