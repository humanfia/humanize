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
use crate::accounts::profile::program;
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
        for one in self.0.drivers.told(&perhaps_here(&known)).await {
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
        for one in self.0.drivers.told(&known).await {
            let id = one.id().to_owned();
            let (here, missing) = self.here(&one, workspace).await;
            adding.insert(id.clone(), json!(adds(&one, &missing, python.as_ref())));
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
/// Humanize's own that starts no program has dependencies, or works in no environment; what
/// another starts only it says.
/// Whoever added a CLI by hand has the driver it is spoken to by asked too.
fn perhaps_here(known: &Known) -> Known {
    let adds = known
        .iter()
        .any(|one| matches!(one.source, Source::Added(_)));
    let perhaps = known.iter().filter(|one| match &one.source {
        Source::Added(_) => true,
        Source::Driver(plugin) => {
            plugin.origin != "builtin"
                || (adds && one.id == ACP)
                || starts_none(&plugin.manifest)
                || program(&one.id).is_some()
        }
    });
    Known::new(perhaps.cloned().collect())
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

/// How a harness is added to this Humanize.
fn adds(one: &Told, missing: &str, python: Option<&Python>) -> String {
    let installing = one.info.as_ref().and_then(|info| info.install.as_ref());
    let (Some(python), Some(installing), false) = (python, installing, missing.is_empty()) else {
        return format!("install {}, then reopen Humanize", one.id());
    };
    // An index has the extra of the very release that is installed from it.
    let requirement = released(python).map_or_else(
        || installing.requirement.clone(),
        |version| shell(&format!("hmz[{}]=={version}", one.id())),
    );
    let program = shell(&python.program.to_string_lossy());
    format!("{missing}; run: uv pip install --python {program} {requirement}; then reopen hmz")
}

/// The version of the `hmz` installed beside Humanize's drivers from an index, or None for one
/// from anywhere else, which says where in a `direct_url.json` (PEP 610).
fn released(python: &Python) -> Option<String> {
    let site = python.harnessdrivers.parent()?.parent()?;
    std::fs::read_dir(site).ok()?.flatten().find_map(|one| {
        let name = one.file_name().into_string().ok()?;
        let version = name.strip_prefix("hmz-")?.strip_suffix(".dist-info")?;
        (!one.path().join("direct_url.json").exists()).then(|| version.to_owned())
    })
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;

    use super::*;
    use crate::accounts::known::Harness;
    use crate::places::Places;
    use crate::plugins::{Kind, load_manifest};

    /// A Python with Humanize's drivers under `site`.
    fn python(site: &Path) -> Python {
        Python {
            program: PathBuf::from("/a venv/bin/python3"),
            harnessdrivers: site.join("hmz/harnessdrivers"),
            envdrivers: site.join("hmz/envdrivers"),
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
                if let Source::Driver(plugin) = &mut one.source {
                    plugin.origin = origin.to_owned();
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
            let files = std::fs::read_dir(one.path()).unwrap().flatten();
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
        let python = python(root.path());
        let generic = "install dsh, then reopen Humanize";
        assert_eq!(adds(&one, "", Some(&python)), generic);
        assert_eq!(adds(&one, "It is not here", None), generic);
        assert_eq!(adds(&told(None), "It is not here", Some(&python)), generic);
        let said = |requirement: &str| {
            format!(
                "It is not here; run: uv pip install --python '/a venv/bin/python3' \
                 {requirement}; then reopen hmz"
            )
        };
        let adds = || adds(&one, "It is not here", Some(&python));
        assert_eq!(adds(), said("'sdk>=1' other"));
        // Nor is another package of Humanize's the release itself.
        std::fs::create_dir_all(root.path().join("hmz_drivers-1.2.3.dist-info")).unwrap();
        assert_eq!(adds(), said("'sdk>=1' other"));
        let release = root.path().join("hmz-1.2.3.dist-info");
        std::fs::create_dir_all(&release).unwrap();
        assert_eq!(adds(), said("'hmz[dsh]==1.2.3'"));
        std::fs::write(release.join("direct_url.json"), "{}").unwrap();
        assert_eq!(adds(), said("'sdk>=1' other"));
    }
}
