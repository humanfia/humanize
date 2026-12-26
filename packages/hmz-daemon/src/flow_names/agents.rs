//! The coding agents of this machine, as a flow is set up with them.

use std::path::Path;
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::flow::Mode;
use hmz_wire::harness::Model;
use serde_json::{Map, Value, json};
use tokio::task::spawn_blocking;

use super::known::{ACP, shell};
use super::serving::Installed;
use crate::accounts::Accounts;
use crate::accounts::drivers::Told;
use crate::accounts::known::{Known, Source};
use crate::lifecycle::of_an_index;
use crate::placement::Nous;
use crate::plugins::{self, Python};
use crate::run::drivers::Harness;

/// The harnesses there are, and the accounts they run as.
pub struct Agents(pub Arc<Accounts>);

/// What of a harness is on this machine.
enum Here {
    /// All of it, and whether it may be chosen by nobody.
    Whole {
        ready: bool,
    },
    /// Its program, and not what its driver needs with it.
    Program,
    Nothing,
}

impl Agents {
    /// What of a harness is here, and what its driver says is missing.
    async fn here(&self, one: &Told, workspace: &Path) -> (Here, String) {
        let drivers = &self.0.drivers;
        let said = drivers.install(one, workspace).await;
        let missing = said
            .as_ref()
            .map_or_else(String::new, |one| one.missing.clone());
        let here = match said {
            _ if !drivers.is_here(one) => Here::Nothing,
            Some(said) if !said.installed => Here::Program,
            said => Here::Whole {
                ready: said.is_none_or(|one| one.ready),
            },
        };
        (here, missing)
    }

    fn models(&self, one: &Told, account: &str) -> Vec<Value> {
        let offered = self
            .0
            .catalogue
            .offered(&one.harness, one.info.as_ref(), account);
        let said = |one: Model| json!({"name": one.name, "efforts": one.efforts});
        offered.into_iter().map(said).collect()
    }
}

#[async_trait]
impl Installed for Agents {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        let known = self.0.known();
        let mut found = Vec::new();
        for one in self.0.drivers.told(&known).await {
            if one.info.is_none() {
                continue;
            }
            if let (Here::Whole { .. }, _) = self.here(&one, workspace).await {
                found.extend(serves(&known, &one).map(|nous| (one.id().to_owned(), nous)));
            }
        }
        found
    }

    async fn backends(&self, workspace: &Path) -> Map<String, Value> {
        let known = self.0.known();
        let saved = self.0.store.all(&known);
        let python = spawn_blocking(|| plugins::python().ok())
            .await
            .ok()
            .flatten();
        let (mut clis, mut installable) = (Map::new(), Map::new());
        let (mut adding, mut swarms) = (Map::new(), Vec::new());
        let mut released = None;
        for one in self.0.drivers.told(&known).await {
            // One whose driver cannot be used is no coding agent.
            if one.info.is_none() {
                continue;
            }
            let id = one.id().to_owned();
            let (here, missing) = self.here(&one, workspace).await;
            if let (Some(python), false, None) = (&python, missing.is_empty(), &released) {
                released = Some(of_an_index(&python.program).await);
            }
            let release = released.as_ref().and_then(Option::as_deref);
            let how = adds(&one, &missing, python.as_ref(), release);
            adding.insert(id.clone(), json!(how));
            match here {
                Here::Nothing => continue,
                Here::Program => {
                    installable.insert(id.clone(), json!(self.models(&one, "")));
                }
                Here::Whole { ready } => {
                    // This machine's own sign-in first, then every account made for it.
                    let made = saved.iter().filter(|saved| saved.cli == id);
                    let names = std::iter::once("").chain(made.map(|saved| &*saved.name));
                    let accounts = names.map(|name| {
                        json!({
                            "name": name,
                            "models": self.models(&one, name),
                            "asked": self.0.catalogue.asked(&id, name),
                        })
                    });
                    let accounts: Vec<Value> = accounts.collect();
                    clis.insert(id.clone(), json!({"accounts": accounts, "ready": ready}));
                }
            }
            if one.profile().and_then(|one| one.swarms) == Some(true) {
                swarms.push(id);
            }
        }
        Map::from_iter([
            ("clis".to_owned(), Value::Object(clis)),
            ("installable".to_owned(), Value::Object(installable)),
            ("adding".to_owned(), Value::Object(adding)),
            ("swarms".to_owned(), json!(swarms)),
        ])
    }
}

/// What a harness serves a role with. A CLI somebody added is driven over the one protocol.
fn serves(known: &Known, one: &Told) -> Option<Nous> {
    let driver = match &one.harness.source {
        Source::Driver(plugin) => plugin,
        Source::Added(_) => match &known.named(ACP)?.source {
            Source::Driver(plugin) => plugin,
            Source::Added(_) => return None,
        },
    };
    let said = Harness::of(&driver.manifest);
    let modes = [("cli", Mode::Cli), ("mcp", Mode::Mcp)].into_iter();
    let modes = modes.filter(|(name, _)| said.reflective.contains(*name));
    Some(Nous {
        spec: one.id().to_owned(),
        reflective: modes.map(|one| one.1).collect(),
        capabilities: said.capabilities.into_iter().collect(),
        harness: said.id,
        ..Nous::default()
    })
}

/// How a harness is added to this Humanize, which is `released` where it is a release of an index.
fn adds(one: &Told, missing: &str, python: Option<&Python>, released: Option<&str>) -> String {
    let installing = one.info.as_ref().and_then(|info| info.install.as_ref());
    let (Some(python), Some(installing), false) = (python, installing, missing.is_empty()) else {
        return format!("install {}, then reopen Humanize", one.id());
    };
    // An index has the extra of the very release that is installed from it.
    let requirement = released.map_or_else(
        || installing.requirement.clone(),
        |version| shell(&format!("hmz[{}]=={version}", one.id())),
    );
    let program = shell(&python.program.to_string_lossy());
    format!("{missing}; run: uv pip install --python {program} {requirement}; then reopen hmz")
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;

    use super::*;
    use crate::places::Places;

    fn python() -> Python {
        Python {
            program: PathBuf::from("/a venv/bin/python3"),
            harnessdrivers: PathBuf::new(),
            envdrivers: PathBuf::new(),
            version: String::new(),
            implementation: String::new(),
            platform: String::new(),
        }
    }

    /// What a harness lacks is added as the extra of a release, and by its name to any other.
    #[test]
    fn what_a_harness_lacks_is_said_with_how_it_is_added() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.data.join("harnessdrivers/dsh");
        std::fs::create_dir_all(&at).unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"dsh\"\nname = \"dsh\"\n\
                        [exec]\ncommand = [\"false\"]\n[driver]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let known = Known::read(&places);
        let harness = known.named("dsh").unwrap().clone();
        let told = |info| Told {
            harness: harness.clone(),
            info,
        };
        let info = json!({
            "profile": {
                "name": "dsh", "aliases": ["dsh"], "home_var": "", "home_dir": ".dsh",
                "logs": [], "efforts": [],
            },
            "models": null, "accounts": null, "mirror": null, "adoption": null, "tally": null,
            "install": {"requirement": "'sdk>=1' other", "programless": true},
            "traces": false, "skills": false,
        });
        let one = told(Some(Arc::new(serde_json::from_value(info).unwrap())));
        let python = python();
        let generic = "install dsh, then reopen Humanize";
        assert_eq!(adds(&one, "", Some(&python), None), generic);
        assert_eq!(adds(&one, "It is not here", None, None), generic);
        let bare = told(None);
        assert_eq!(adds(&bare, "It is not here", Some(&python), None), generic);
        let said = |requirement: &str| {
            format!(
                "It is not here; run: uv pip install --python '/a venv/bin/python3' \
                 {requirement}; then reopen hmz"
            )
        };
        let adds = |released| adds(&one, "It is not here", Some(&python), released);
        assert_eq!(adds(None), said("'sdk>=1' other"));
        assert_eq!(adds(Some("1.2.3")), said("'hmz[dsh]==1.2.3'"));
    }
}
