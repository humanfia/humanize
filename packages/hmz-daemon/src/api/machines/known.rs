//! What the env drivers said they are, each kept while its package is as it was when it was asked.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use crate::wire::env::DriverInfo;
use tokio::time::{Duration, Instant};

use crate::api::{DaemonApp, Part};
use crate::places::Places;
use crate::plugins::drivers::{Files, Stamp, files, stamp};
use crate::plugins::{DiscoveredPlugin, PluginManifest, launch};
use crate::session::lock;

/// How long an answer is kept at the most, as a driver may run what is no file of its package: what
/// a link there leads into.
const LATER: Duration = Duration::from_secs(600);
/// The same of a driver that is a program, which may be of files that nothing here names, and which
/// somebody who works on it looks at again and again.
const PROGRAM: Duration = Duration::from_secs(60);

/// What each that could say it said it is, by where its package is.
#[derive(Default)]
pub struct Known(Mutex<HashMap<PathBuf, Said>>);

/// What one said it is, of which package, and when it was asked.
struct Said {
    info: Arc<DriverInfo>,
    of: Package,
    at: Instant,
}

impl Part for Known {
    fn new(_: &DaemonApp) -> Self {
        Self::default()
    }
}

/// A package as it is asked: what was read of its manifest, and how that, its files and those its
/// command names stand.
#[derive(PartialEq)]
struct Package {
    manifest: PluginManifest,
    stamp: Stamp,
    files: Files,
}

impl Package {
    async fn of(places: &Places, plugin: &DiscoveredPlugin) -> Result<Self, String> {
        let (places, plugin) = (places.clone(), plugin.clone());
        let looks = move || {
            // First, as it brings what is not there. One that cannot be started says so as it is
            // asked.
            let launch = launch(&places, &plugin);
            let mut files = files(&plugin.root);
            if let Ok(launch) = launch {
                let path = std::env::var_os("PATH").unwrap_or_default();
                let named = launch.args.iter().map(|one| plugin.root.join(one));
                // One named by a whole path is that, wherever it is looked for.
                let within = std::env::split_paths(&path).chain([plugin.root.clone()]);
                let named = named.chain(within.map(|at| at.join(&launch.program)));
                files.extend(named.filter_map(|at| stamp(&at).map(|now| (at, now))));
            }
            Self {
                stamp: Stamp::of(&plugin.root),
                manifest: plugin.manifest,
                files,
            }
        };
        let looked = tokio::task::spawn_blocking(looks).await;
        looked.map_err(|why| why.to_string())
    }
}

impl Known {
    /// What a driver says it is: what it said before where its package is the same, or else what
    /// `asks` comes to. That is kept unless the package was written meanwhile, as it may be of
    /// what that was before. Why one could not say is never kept: it is asked again.
    pub async fn info(
        &self,
        places: &Places,
        plugin: &DiscoveredPlugin,
        asks: impl Future<Output = Result<DriverInfo, String>>,
    ) -> Result<Arc<DriverInfo>, String> {
        let now = Package::of(places, plugin).await?;
        let program = plugin.manifest.exec.is_some();
        let most = if program { PROGRAM } else { LATER };
        let kept = lock(&self.0)
            .get(&plugin.root)
            .filter(|said| said.of == now && said.at.elapsed() < most)
            .map(|said| said.info.clone());
        if let Some(info) = kept {
            return Ok(info);
        }
        let at = Instant::now();
        let info = Arc::new(asks.await?);
        if Package::of(places, plugin)
            .await
            .is_ok_and(|after| after == now)
        {
            let said = Said {
                info: info.clone(),
                of: now,
                at,
            };
            lock(&self.0).insert(plugin.root.clone(), said);
        }
        Ok(info)
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use serde_json::json;

    use super::*;
    use crate::plugins::{Kind, load_manifest};

    /// REQ-DAEMON-008, REQ-DAEMON-016: a driver is asked again once the program its command names is
    /// another, though that is no file of its package, and after a while whatever became of it.
    #[tokio::test(start_paused = true)]
    async fn one_is_asked_again_once_its_program_is_another() {
        let held = tempfile::tempdir().unwrap();
        let (root, program) = (held.path().join("one"), held.path().join("program"));
        std::fs::create_dir(&root).unwrap();
        std::fs::write(&program, "").unwrap();
        let command = json!(["sh", program]);
        let manifest = format!(
            "format = \"1\"\ntype = \"env-driver\"\nid = \"one\"\nname = \"One\"\n\
             [exec]\ncommand = {command}\n"
        );
        std::fs::write(root.join("hmz.toml"), manifest).unwrap();
        let places = Places::under(held.path());
        let plugin = DiscoveredPlugin {
            manifest: load_manifest(&root, Kind::Env).unwrap(),
            origin: "user".into(),
            root,
        };
        let schema = json!({ "type": "object", "properties": {} });
        let said = json!({ "id": "one", "config_schema": schema, "capabilities": [] });
        let (known, count) = (Known::default(), Cell::new(0));
        let asked = async || {
            let asks = async {
                count.set(count.get() + 1);
                Ok(serde_json::from_value(said.clone()).unwrap())
            };
            known.info(&places, &plugin, asks).await.unwrap();
            count.get()
        };
        assert_eq!((asked().await, asked().await), (1, 1));
        std::fs::write(&program, "edited").unwrap();
        assert_eq!((asked().await, asked().await), (2, 2));
        tokio::time::advance(PROGRAM).await;
        assert_eq!((asked().await, asked().await), (3, 3));
    }
}
