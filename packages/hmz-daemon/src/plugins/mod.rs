//! The packages installed: found by their `hmz.toml` alone, and started as processes.

mod process;
mod python;

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::process::Command;

pub use process::Process;
pub use python::{NAMED, Python, find as python};

use crate::places::{Places, ensure_private_dir};
use crate::rpc::{RpcError, RpcResult};

/// What a package is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Flow,
    Env,
    Harness,
}

impl Kind {
    /// The `type` of its `hmz.toml`.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Flow => "flow",
            Self::Env => "env-driver",
            Self::Harness => "harness-driver",
        }
    }

    /// The directory packages of it are kept in, of the data directory and of a flowverse.
    fn dir(self) -> &'static str {
        match self {
            Self::Flow => "flows",
            Self::Env => "envdrivers",
            Self::Harness => "harnessdrivers",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ExecSpec {
    pub command: Vec<String>,
    #[serde(rename = "exec-command", default)]
    pub exec_command: Option<Vec<String>>,
    #[serde(default)]
    pub setup: Option<Vec<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PluginManifest {
    /// `0` for a Python driver, or `1` for a program that speaks the driver's contract.
    pub format: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub url: Option<String>,
    /// Of format 1 alone, which always has it.
    pub exec: Option<ExecSpec>,
    #[serde(default)]
    pub driver: Value,
    #[serde(default)]
    pub entries: Value,
}

impl PluginManifest {
    /// The `<module>:<attr>` of a format 0 driver, or "".
    pub fn object(&self) -> &str {
        self.driver["object"].as_str().unwrap_or("")
    }

    /// A list of words of `[driver]`, or None where it has none of that name.
    pub fn words(&self, name: &str) -> Option<Vec<&str>> {
        let all = self.driver.get(name)?.as_array()?;
        Some(all.iter().filter_map(Value::as_str).collect())
    }

    /// Whether `-a` or `-e` may call it that.
    pub fn answers_to(&self, name: &str) -> bool {
        let aliases = self.words("aliases").unwrap_or_default();
        self.id == name || aliases.contains(&name)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiscoveredPlugin {
    pub manifest: PluginManifest,
    pub origin: String,
    pub root: PathBuf,
}

/// Reads and checks the `hmz.toml` of a package, which starts nothing of it.
pub fn load_manifest(dir: &Path, kind: Kind) -> Result<PluginManifest, RpcError> {
    static ID: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[a-z][a-z0-9_-]*$").expect("a pattern"));
    let path = dir.join("hmz.toml");
    let bad = |why: String| RpcError::bad_request(format!("{}: {why}", path.display()));
    let raw = fs::read_to_string(&path).map_err(|why| bad(format!("it cannot be read: {why}")))?;
    let said: toml::Value = raw.parse().map_err(|why| bad(format!("{why}")))?;
    let text = |name: &str| said.get(name).and_then(toml::Value::as_str).unwrap_or("");
    let format = text("format");
    if !["0", "1"].contains(&format) {
        return Err(bad(format!("format is \"0\" or \"1\", not {format:?}")));
    }
    if text("type") != kind.as_str() {
        return Err(bad(format!(
            "type is {:?}, not {}",
            text("type"),
            kind.as_str()
        )));
    }
    let id = text("id");
    if !ID.is_match(id) || kind != Kind::Flow && id.contains('_') {
        return Err(bad(format!("{id:?} is no id of a package")));
    }
    let table = |name: &str| {
        let table = said.get(name).cloned().filter(toml::Value::is_table);
        table.map_or_else(|| json!({}), crate::store::settings::toml_to_json)
    };
    let (exec, driver) = (table("exec"), table("driver"));
    let words = |name: &str| -> Option<Vec<String>> {
        let all = exec[name].as_array()?.iter();
        all.map(|one| one.as_str().map(str::to_owned)).collect()
    };
    let command = words("command").filter(|all| !all.is_empty() && !all[0].is_empty());
    let exec = match (format, command) {
        ("0", _) => None,
        (_, None) => return Err(bad("format \"1\" needs the command of [exec]".to_owned())),
        (_, Some(command)) => Some(ExecSpec {
            command,
            exec_command: words("exec-command"),
            setup: words("setup"),
        }),
    };
    let object = driver["object"]
        .as_str()
        .and_then(|one| one.split_once(':'));
    if format == "0"
        && kind != Kind::Flow
        && !object.is_some_and(|(module, attr)| !module.is_empty() && !attr.is_empty())
    {
        return Err(bad(
            "format \"0\" needs `<module>:<attr>` as object of [driver]".to_owned(),
        ));
    }
    Ok(PluginManifest {
        format: format.to_owned(),
        kind: kind.as_str().to_owned(),
        id: id.to_owned(),
        name: Some(text("name"))
            .filter(|one| !one.is_empty())
            .unwrap_or(id)
            .to_owned(),
        description: text("description").to_owned(),
        url: Some(text("url"))
            .filter(|one| !one.is_empty())
            .map(str::to_owned),
        exec,
        driver,
        entries: table("entries"),
    })
}

/// Every package of a kind installed, by id: the nearest of the user's, a flowverse's and Humanize's own.
///
/// Read off manifests alone. Where no Python has Humanize's own, they are not among them.
pub fn discover_plugins(places: &Places, kind: Kind) -> BTreeMap<String, DiscoveredPlugin> {
    let mut found = BTreeMap::new();
    scan_dir_into(&places.data.join(kind.dir()), kind, "user", &mut found);
    let verses = fs::read_dir(places.flowverses_dir())
        .into_iter()
        .flatten()
        .flatten();
    let mut verses: Vec<PathBuf> = verses.map(|one| one.path()).collect();
    verses.sort();
    for verse in verses {
        scan_dir_into(&verse.join(kind.dir()), kind, "flowverse", &mut found);
    }
    let package = match kind {
        Kind::Flow => None,
        Kind::Env => python().ok().map(|one| one.envdrivers),
        Kind::Harness => python().ok().map(|one| one.harnessdrivers),
    };
    if let Some(package) = package {
        scan_dir_into(&package.join("builtin"), kind, "builtin", &mut found);
    }
    found
}

/// The driver a name or an alias is answered by, an id before an alias.
pub fn find_plugin(places: &Places, kind: Kind, name: &str) -> Option<DiscoveredPlugin> {
    let mut found = discover_plugins(places, kind);
    found.remove(name).or_else(|| {
        let mut found = found.into_values();
        found.find(|one| one.manifest.answers_to(name))
    })
}

fn scan_dir_into(
    dir: &Path,
    kind: Kind,
    origin: &str,
    out: &mut BTreeMap<String, DiscoveredPlugin>,
) {
    let within = fs::read_dir(dir).into_iter().flatten().flatten();
    let mut within: Vec<PathBuf> = within.map(|one| one.path()).collect();
    within.sort();
    for root in within {
        if let Ok(manifest) = load_manifest(&root, kind) {
            out.entry(manifest.id.clone()).or_insert(DiscoveredPlugin {
                manifest,
                origin: origin.to_owned(),
                root,
            });
        }
    }
}

/// Installs a driver package from a directory, by copying it; one with a link in it is refused.
pub fn install_plugin(
    places: &Places,
    source: &str,
    kind: Kind,
) -> Result<PluginManifest, RpcError> {
    let src = PathBuf::from(source);
    if !src.is_dir() {
        return Err(RpcError::bad_request(format!(
            "Plugin source `{source}` is not an accessible directory."
        )));
    }
    let manifest = load_manifest(&src, kind)?;
    let dest = places.data.join(kind.dir()).join(&manifest.id);
    if dest.canonicalize().ok() == src.canonicalize().ok() && dest.exists() {
        return Ok(manifest);
    }
    // Copied whole beside it first, so a source that is refused halfway leaves the one there.
    let staged = dest.with_file_name(format!(".{}.{}", manifest.id, uuid::Uuid::new_v4()));
    let placed = copy_dir_no_symlinks(&src, &staged).and_then(|()| {
        if dest.exists() {
            fs::remove_dir_all(&dest).map_err(|e| RpcError::internal(e.to_string()))?;
        }
        fs::rename(&staged, &dest).map_err(|e| RpcError::internal(e.to_string()))
    });
    if placed.is_err() {
        let _ = fs::remove_dir_all(&staged);
    }
    placed.map(|()| manifest)
}

fn copy_dir_no_symlinks(src: &Path, dst: &Path) -> Result<(), RpcError> {
    ensure_private_dir(dst).map_err(|e| RpcError::internal(e.to_string()))?;
    for entry in fs::read_dir(src).map_err(|e| RpcError::internal(e.to_string()))? {
        let entry = entry.map_err(|e| RpcError::internal(e.to_string()))?;
        let meta = entry
            .file_type()
            .map_err(|e| RpcError::internal(e.to_string()))?;
        if meta.is_symlink() {
            return Err(RpcError::bad_request(format!(
                "Refusing symbolic link `{}` during plugin install.",
                entry.path().display()
            )));
        }
        let target = dst.join(entry.file_name());
        if meta.is_dir() {
            copy_dir_no_symlinks(&entry.path(), &target)?;
        } else if meta.is_file() {
            fs::copy(entry.path(), target).map_err(|e| RpcError::internal(e.to_string()))?;
        }
    }
    Ok(())
}

/// The process a driver package is reached through.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Launch {
    pub program: PathBuf,
    pub args: Vec<String>,
    /// Where it is started, or None for wherever this process stands.
    pub cwd: Option<PathBuf>,
}

/// How a driver's process is started: a format 1 package's own command in its directory, or the
/// Python host for any other. Refused where that needs a Python there is none of.
pub fn launch(plugin: &DiscoveredPlugin) -> Result<Launch, String> {
    let Some(exec) = &plugin.manifest.exec else {
        return Ok(Launch {
            program: python()?.program,
            args: ["-Pm", "hmz.drivers"].map(str::to_owned).into(),
            cwd: None,
        });
    };
    let (program, args) = exec.command.split_first().expect("checked as it was read");
    let own = plugin.root.join(program);
    let beside = env::current_exe().ok();
    let beside = beside.and_then(|one| Some(one.parent()?.join(program)));
    // One of the package itself, one installed beside this daemon, or else one on PATH.
    let mut found = [Some(own), beside].into_iter().flatten();
    let program = found.find(|one| one.is_file());
    Ok(Launch {
        program: program.unwrap_or_else(|| PathBuf::from(&exec.command[0])),
        args: args.to_owned(),
        cwd: Some(plugin.root.clone()),
    })
}

/// Starts a driver's process for one call, and ends it once that is answered.
pub async fn invoke_stdio_plugin(
    plugin: &DiscoveredPlugin,
    method: &str,
    params: Value,
) -> RpcResult {
    let launch = launch(plugin).map_err(|why| RpcError::new(503, why))?;
    let mut child = Command::new(&launch.program)
        .args(&launch.args)
        .current_dir(launch.cwd.as_deref().unwrap_or(Path::new(".")))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()
        .map_err(|e| {
            RpcError::new(
                502,
                format!(
                    "The driver `{}` ({}) cannot be started: {e}",
                    plugin.manifest.id,
                    launch.program.display()
                ),
            )
        })?;

    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| RpcError::new(502, "Plugin stdin unavailable."))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| RpcError::new(502, "Plugin stdout unavailable."))?;
    let mut reader = BufReader::new(stdout);

    let req = json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    });
    stdin
        .write_all(req.to_string().as_bytes())
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    stdin
        .write_all(b"\n")
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    stdin
        .flush()
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    drop(stdin);

    let mut line = String::new();
    loop {
        line.clear();
        let n = reader
            .read_line(&mut line)
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        if n == 0 {
            let _ = child.kill().await;
            return Err(RpcError::new(
                502,
                format!(
                    "Plugin `{}` exited without answering `{method}`.",
                    plugin.manifest.id
                ),
            ));
        }
        let msg: Value = serde_json::from_str(&line).map_err(|e| {
            RpcError::new(
                502,
                format!("Plugin `{}` emitted invalid JSON: {e}", plugin.manifest.id),
            )
        })?;
        if msg.get("id").and_then(Value::as_u64) == Some(1) {
            let _ = child.kill().await;
            if let Some(err) = msg.get("error") {
                return Err(RpcError::new(
                    err.get("code").and_then(Value::as_i64).unwrap_or(502),
                    err.get("message")
                        .and_then(Value::as_str)
                        .unwrap_or("Plugin error"),
                ));
            }
            return Ok(msg.get("result").cloned().unwrap_or(json!({})));
        }
    }
}
