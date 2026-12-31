//! The coding agents of this machine, as a flow is set up with them.

use std::path::Path;
use std::sync::Arc;

use crate::wire::flow::Mode;
use crate::wire::harness::Model;
use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::task::spawn_blocking;

use super::known::{ACP, shell};
use super::serving::Installed;
use crate::accounts::Accounts;
use crate::accounts::drivers::Told;
use crate::accounts::known::{Known, Source};
use crate::accounts::profile::program;
use crate::lifecycle::of_an_index;
use crate::placement::Nous;
use crate::plugins::{self, PluginManifest, Python};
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

    /// The models an account may be run at, and when it was asked them.
    fn models(&self, one: &Told, account: &str) -> (Vec<Value>, String) {
        let offered = self.0.offered(one, account);
        let said = |one: Model| json!({"name": one.name, "efforts": one.efforts});
        (
            offered.models.into_iter().map(said).collect(),
            offered.asked,
        )
    }
}

#[async_trait]
impl Installed for Agents {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        let known = self.0.known();
        let mut found = Vec::new();
        let told = self.0.drivers.told(&perhaps_here(&known)).await;
        for one in &told {
            if one.info.is_none() {
                continue;
            }
            if let (Here::Whole { .. }, _) = self.here(one, workspace).await {
                found.extend(serves(&told, one).map(|nous| (one.id().to_owned(), nous)));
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
            // One whose driver cannot be used, or not yet, is no coding agent.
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
                    installable.insert(id.clone(), json!(self.models(&one, "").0));
                }
                Here::Whole { ready } => {
                    // This machine's own sign-in first, then every account made for it.
                    let made = saved.iter().filter(|saved| saved.cli == id);
                    let names = std::iter::once("").chain(made.map(|saved| &*saved.name));
                    let accounts = names.map(|name| {
                        let (models, asked) = self.models(&one, name);
                        json!({"name": name, "models": models, "asked": asked})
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

fn starts_none(ours: &PluginManifest) -> bool {
    !ours.dependencies.is_empty() || ours.driver.get("environment") == Some(&json!(false))
}

/// Those that may be on this machine, as far as is known with no driver started. A driver of
/// Humanize's own that starts no program has dependencies, as one that does may, or works in no
/// environment; what another starts only it says.
/// Whoever added a CLI by hand has the driver it is spoken to by asked too.
fn perhaps_here(known: &Known) -> Known {
    let adds = known
        .iter()
        .any(|one| matches!(one.source, Source::Added(_)));
    let perhaps = known.iter().filter(|one| match &one.source {
        Source::Added(_) => true,
        Source::Driver(driver) => {
            let plugin = &driver.plugin;
            plugin.origin != "builtin"
                || (adds && one.id == ACP)
                || starts_none(&plugin.manifest)
                || program(&one.id).is_some()
        }
    });
    Known::new(perhaps.cloned().collect())
}

/// What a harness serves a role with. A CLI somebody added is driven over the one protocol.
fn serves(told: &[Told], one: &Told) -> Option<Nous> {
    let driver = |one: &Told| match &one.harness.source {
        Source::Driver(driver) => Some(Harness::of(&driver.plugin.manifest)),
        Source::Added(_) => None,
    };
    let acp = || told.iter().find(|one| one.id() == ACP).and_then(driver);
    let said = driver(one).or_else(acp)?;
    let modes = [("cli", Mode::Cli), ("mcp", Mode::Mcp)].into_iter();
    let modes = modes.filter(|(name, _)| said.reflective.contains(*name));
    Some(Nous {
        spec: one.id().to_owned(),
        reflective: modes.map(|one| one.1).collect(),
        capabilities: said.capabilities.into_iter().collect(),
        harness: said.id,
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
    use std::time::Duration;

    use super::*;
    use crate::accounts::known::Harness;
    use crate::places::Places;
    use crate::plugins::drivers::Drivers;
    use crate::plugins::{Kind, load_manifest};

    fn python() -> Python {
        Python {
            program: PathBuf::from("/a venv/bin/python3"),
            flows: PathBuf::new(),
            path: Vec::new(),
            harnessdrivers: PathBuf::new(),
            envdrivers: PathBuf::new(),
            version: String::new(),
            implementation: String::new(),
            platform: String::new(),
        }
    }

    /// A harness that is not here is not asked what it is, but where it may start no program.
    #[test]
    fn a_harness_that_is_not_here_is_not_asked() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        for (id, more) in [
            ("sh", ""),
            ("no-such-cli", ""),
            (ACP, ""),
            ("sdk", "dependencies = [\"a\"]\n"),
        ] {
            let at = places.data.join("harnessdrivers").join(id);
            std::fs::create_dir_all(&at).unwrap();
            let manifest = format!(
                "format = \"0\"\ntype = \"harness-driver\"\nid = \"{id}\"\nname = \"{id}\"\n{more}\
                 [driver]\nobject = \"one:One\"\n"
            );
            std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        }
        let of = |origin: &str, added: Option<Harness>| {
            let known = Known::read(&places);
            let all = known
                .iter()
                .filter(|one| ["sh", "no-such-cli", "sdk", ACP].contains(&&*one.id));
            let all = all.cloned().map(|mut one| {
                if let Source::Driver(driver) = &mut one.source {
                    driver.plugin.origin = origin.to_owned();
                }
                one
            });
            let perhaps = perhaps_here(&Known::new(all.chain(added).collect()));
            let mut names: Vec<_> = perhaps.iter().map(|one| one.id.clone()).collect();
            names.sort();
            names
        };
        assert_eq!(of("builtin", None), ["sdk", "sh"]);
        assert_eq!(of("user", None), [ACP, "no-such-cli", "sdk", "sh"]);
        // One added by hand is spoken to by the driver of its protocol.
        let mine = Harness {
            id: "mine".to_owned(),
            source: Source::Added(vec!["sh".to_owned()]),
            behind: Vec::new(),
        };
        assert_eq!(of("builtin", Some(mine)), [ACP, "mine", "sdk", "sh"]);
    }

    #[test]
    fn a_driver_of_ours_that_starts_no_program_is_known_by_its_manifest() {
        let own = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../hmz-drivers/src/hmz/harnessdrivers/builtin"
        );
        let mut programless = Vec::new();
        for one in std::fs::read_dir(own).unwrap().flatten() {
            let Ok(manifest) = load_manifest(&one.path(), Kind::Harness) else {
                continue;
            };
            // Beside its manifest a driver is one package, `<id>_driver`.
            let name = one.file_name().into_string().unwrap();
            let package = one.path().join(format!("{name}_driver"));
            let files = std::fs::read_dir(package).unwrap().flatten();
            let says = |at: PathBuf| {
                std::fs::read_to_string(at).is_ok_and(|it| it.contains("programless=True"))
            };
            if files.map(|file| file.path()).any(says) {
                assert!(starts_none(&manifest), "{}", manifest.id);
                programless.push(manifest.id);
            }
        }
        programless.sort();
        assert_eq!(programless, ["dsh", "litellm"]);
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
            pending: false,
            passing: false,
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

    /// One whose driver is still getting ready is left out: neither here nor to be installed.
    #[tokio::test]
    async fn a_harness_whose_driver_gets_ready_is_left_out() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.data.join("harnessdrivers/sh");
        std::fs::create_dir_all(&at).unwrap();
        let program = "harness_driver.py";
        let double = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/doubles/told");
        std::fs::copy(Path::new(double).join(program), at.join(program)).unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"sh\"\nname = \"sh\"\n\
                        [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n[driver]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        std::fs::write(at.join("info.wait"), "").unwrap();
        let agents = Agents(Arc::new(Accounts::over(places, Drivers::own())));
        let moves = async {
            while !at.join("heard.jsonl").exists() {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            // Its process is up before whoever waits for it may have begun to: that comes first.
            tokio::task::yield_now().await;
            tokio::time::pause();
            tokio::time::advance(Duration::from_mins(1)).await;
            tokio::time::resume();
        };
        let (said, ()) = tokio::join!(agents.backends(root.path()), moves);
        for of in ["clis", "installable", "adding"] {
            assert!(!said[of].as_object().unwrap().contains_key("sh"), "{of}");
        }
    }
}
