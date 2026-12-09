//! A turn's callbacks: the connections a program under a turn makes back to the cog, each
//! carried to the flow that started the turn.
//!
//! A turn started with `--callbacks` is given a token of its own, which ends with it
//! ([`Given`]), and its program the variable `HMZ_CALLBACK`, `<token>:<socket>`, and a directory
//! of the turn's own first on its `PATH`: `coganchor` (this program), a program per `--cli`,
//! and `said.cjs` under `--preload`. What runs there -- `coganchor internal tools`, `hook` or
//! `cli` ([`crate::callbacks`]), or the preload -- connects to the cog's socket and says
//! `callback.hello` with the token and its kind first ([`greeter`]). The cog looks the token up,
//! and hands every further line of the connection, in order, to the controller of the turn's
//! control channel as `turn.callback`, writing back whatever line it is answered with. A token
//! no running turn has is refused, the connection closed with nothing written to it.

use std::collections::HashMap;
use std::ffi::OsString;
use std::os::unix::fs::{OpenOptionsExt as _, PermissionsExt as _};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

use futures_util::StreamExt as _;
use serde_json::{Value, json};
use tokio::io::AsyncWriteExt as _;
use tokio_util::codec::{FramedRead, LinesCodec};

use crate::node::control::{Caller, Greeter, Reading, Writing};

/// The variable a turn's program finds its token and the cog's socket in.
pub const VARIABLE: &str = "HMZ_CALLBACK";

/// The kinds of callback connection.
pub const KINDS: [&str; 4] = ["tools", "cli", "hook", "said"];

/// The method a callback connection's first line calls.
pub const HELLO: &str = "callback.hello";

/// The preload, as the cog writes it into a turn's directory.
const SAID: &str = include_str!("said.cjs");

/// The longest line a callback connection may send.
const MAX_LINE: usize = 32 * 1024 * 1024;

/// The turns of this cog that take callbacks, by token, and the socket they reach it on.
struct Registry {
    socket: PathBuf,
    turns: Mutex<HashMap<String, Entry>>,
}

/// One turn that takes callbacks.
#[derive(Clone)]
struct Entry {
    /// The name its channel knows it by.
    turn: String,
    /// What calls the controller of its channel.
    call: Caller,
    /// Set to true -- or dropped -- once it has ended, which closes its connections.
    ended: tokio::sync::watch::Receiver<bool>,
}

static REGISTRY: OnceLock<Registry> = OnceLock::new();

fn locked<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// Says that this cog's turns may take callbacks, reached on `socket`: the shared cog's own.
pub fn listening(socket: PathBuf) {
    let _ = REGISTRY.set(Registry {
        socket,
        turns: Mutex::default(),
    });
}

/// What a turn that takes callbacks holds while it runs: its token, and its directory where
/// it is this machine's; both taken away as it is dropped.
pub struct Given {
    token: String,
    socket: PathBuf,
    dir: Option<Dir>,
    /// What tells the turn's connections it has ended.
    _ended: tokio::sync::watch::Sender<bool>,
}

impl Given {
    /// The turn's directory on this machine, where it has one: a native turn's is the
    /// target's.
    pub fn dir(&self) -> Option<&Path> {
        self.dir.as_ref().map(Dir::path)
    }

    /// The turn's token.
    pub fn token(&self) -> &str {
        &self.token
    }

    /// The cog's socket, which every connection of the turn's reaches.
    pub fn socket(&self) -> &Path {
        &self.socket
    }
}

/// A directory taken away, with everything in it, as it is dropped.
pub struct Dir(PathBuf);

impl Dir {
    /// A new directory of mode 0700 named `hmz.XXXXXX`: in the temporary directory, or in
    /// `/tmp` where a socket `room` bytes long inside it would not fit there.
    ///
    /// Named by its real path, links resolved: what Node names a file it loads by, and what
    /// the preload takes itself out of `NODE_OPTIONS` by.
    pub fn made(room: usize) -> std::io::Result<Dir> {
        let tmp = std::env::temp_dir();
        let tmp = std::fs::canonicalize(&tmp).unwrap_or(tmp);
        let fits = tmp.as_os_str().len() + "/hmz.XXXXXX".len() + room <= 103;
        let under = if fits {
            tmp
        } else {
            std::fs::canonicalize("/tmp").unwrap_or_else(|_| PathBuf::from("/tmp"))
        };
        let dir = nix::unistd::mkdtemp(&under.join("hmz.XXXXXX")).map_err(std::io::Error::from)?;
        std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))?;
        Ok(Dir(dir))
    }

    pub fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Dir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

impl Drop for Given {
    fn drop(&mut self) {
        if let Some(registry) = REGISTRY.get() {
            locked(&registry.turns).remove(&self.token);
        }
        let _ = self._ended.send(true);
    }
}

/// What a turn asks of its callbacks: the programs of its directory.
pub struct Asked<'a> {
    /// Each `--cli` name.
    pub clis: &'a [String],
    /// The variable `--preload` names, if any.
    pub preload: Option<&'a str>,
}

/// Fills a turn's directory: `coganchor`, a link to this program; a program per `--cli`
/// running `coganchor internal cli` of it; and the preload under `--preload`, as
/// `said.cjs`.
pub fn furnished(dir: &Path, asked: &Asked<'_>) -> std::io::Result<()> {
    if let Some(name) = asked.clis.iter().find(|name| !plain(name)) {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            format!("{name:?} is no name of a command line"),
        ));
    }
    let me = std::env::current_exe()?;
    std::os::unix::fs::symlink(&me, dir.join("coganchor"))?;
    for name in asked.clis {
        let script = format!(
            "#!/bin/sh\nexec {} internal cli --name {} -- \"$@\"\n",
            quoted(&me.to_string_lossy()),
            quoted(name),
        );
        written(&dir.join(name), script.as_bytes(), 0o700)?;
    }
    if let Some(variable) = asked.preload {
        let said = SAID.replacen(
            "const OPTIONS = \"NODE_OPTIONS\";",
            &format!("const OPTIONS = {};", Value::from(variable)),
            1,
        );
        written(&dir.join("said.cjs"), said.as_bytes(), 0o600)?;
    }
    Ok(())
}

/// Whether `name` may be a `--cli`: one file name of at most 64 bytes, not beginning with
/// `.`, and none the directory holds already.
pub fn plain(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && !name.starts_with('.')
        && !name.contains(['/', '\0'])
        && !["coganchor", "said.cjs", "s"].contains(&name)
}

/// What the variable `--preload` names holds once the preload of `dir` is added after
/// `before`, what it held.
pub fn preloading(dir: &Path, before: &str) -> String {
    let file = dir.join("said.cjs").to_string_lossy().into_owned();
    let require = if file.chars().any(char::is_whitespace) {
        format!("--require \"{file}\"")
    } else {
        format!("--require {file}")
    };
    format!("{before} {require}").trim().to_owned()
}

/// Gives the turn `turn` of the channel `call` reaches a token; and, where `env` is given, a
/// directory of its own on this machine, furnished as `asked` says, with its variables set in
/// `env`. `Err` with why where this cog takes no callbacks or the directory cannot be made.
pub fn give(
    turn: &str,
    call: Caller,
    asked: &Asked<'_>,
    env: Option<&mut Vec<(OsString, OsString)>>,
) -> Result<Given, String> {
    let registry = REGISTRY
        .get()
        .ok_or_else(|| "Only the shared cog takes callbacks.".to_owned())?;
    let made = |why: std::io::Error| format!("Something went wrong here: {why}");
    let token = hex::encode(rand::random::<[u8; 32]>());
    let dir = match env {
        None => None,
        Some(env) => {
            let dir = Dir::made(0).map_err(made)?;
            furnished(dir.path(), asked).map_err(made)?;
            if let Some(variable) = asked.preload {
                let before = value_of(env, variable).unwrap_or_default();
                set(env, variable, preloading(dir.path(), &before));
            }
            set(
                env,
                VARIABLE,
                format!("{token}:{}", registry.socket.to_string_lossy()),
            );
            let rest = value_of(env, "PATH").unwrap_or_else(|| "/usr/bin:/bin".to_owned());
            set(
                env,
                "PATH",
                format!("{}:{rest}", dir.path().to_string_lossy()),
            );
            Some(dir)
        }
    };
    let (ended, watching) = tokio::sync::watch::channel(false);
    locked(&registry.turns).insert(
        token.clone(),
        Entry {
            turn: turn.to_owned(),
            call,
            ended: watching,
        },
    );
    Ok(Given {
        token,
        socket: registry.socket.clone(),
        dir,
        _ended: ended,
    })
}

/// `name` in single quotes, as `/bin/sh` reads it back.
fn quoted(name: &str) -> String {
    format!("'{}'", name.replace('\'', "'\\''"))
}

/// Writes a new file of `mode`, whole.
fn written(path: &Path, data: &[u8], mode: u32) -> std::io::Result<()> {
    use std::io::Write as _;
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(mode)
        .open(path)?
        .write_all(data)
}

fn value_of(env: &[(OsString, OsString)], name: &str) -> Option<String> {
    env.iter()
        .rev()
        .find(|(named, _)| named == name)
        .map(|(_, value)| value.to_string_lossy().into_owned())
}

fn set(env: &mut Vec<(OsString, OsString)>, name: &str, value: String) {
    env.retain(|(named, _)| named != name);
    env.push((name.into(), value.into()));
}

/// What serves a connection to the cog's socket whose first line is `callback.hello`.
pub fn greeter() -> Greeter {
    Arc::new(
        |method: &str, said: Value, reading: Reading, writing: Writing| {
            (method == HELLO).then(|| {
                Box::pin(serve(said, reading, writing)) as crate::node::edges::BoxFuture<()>
            })
        },
    )
}

/// Serves one callback connection, whose first line was `said`.
async fn serve(said: Value, reading: Reading, mut writing: Writing) {
    let params = said.get("params");
    let text = |key: &str| {
        params
            .and_then(|params| params.get(key))
            .and_then(Value::as_str)
            .map(str::to_owned)
    };
    let (Some(token), Some(kind)) = (text("token"), text("kind")) else {
        return;
    };
    if !KINDS.contains(&kind.as_str()) {
        return;
    }
    let entry = REGISTRY
        .get()
        .and_then(|registry| locked(&registry.turns).get(&token).cloned());
    let Some(entry) = entry else {
        tracing::info!("closed a callback connection naming no running turn");
        return;
    };
    let mut ended = entry.ended.clone();
    if *ended.borrow_and_update() {
        return;
    }
    let mut lines = FramedRead::new(reading, LinesCodec::new_with_max_length(MAX_LINE));
    if kind == "said" {
        // Never answered, and read as fast as it is written: a preload drops what it cannot
        // write at once, so its lines are handed on, in order, apart from their reading.
        let (told, mut telling) = tokio::sync::mpsc::unbounded_channel::<String>();
        let (entry, mut over) = (entry.clone(), ended.clone());
        tokio::spawn(async move {
            while let Some(line) = telling.recv().await {
                let asked = json!({"turn": entry.turn, "kind": "said", "line": line});
                let answered = tokio::select! {
                    answered = (entry.call)("turn.callback", asked) => answered,
                    _ = over.changed() => return,
                };
                if answered.is_err() {
                    return;
                }
            }
        });
        loop {
            let line = tokio::select! {
                line = lines.next() => line,
                _ = ended.changed() => break,
            };
            let Some(Ok(line)) = line else {
                break;
            };
            if told.send(line).is_err() {
                break;
            }
        }
        let _ = writing.shutdown().await;
        return;
    }
    loop {
        let line = tokio::select! {
            line = lines.next() => line,
            _ = ended.changed() => break,
        };
        let Some(Ok(line)) = line else {
            break;
        };
        let asked = json!({"turn": entry.turn, "kind": kind, "line": line});
        let answer = tokio::select! {
            answer = (entry.call)("turn.callback", asked) => answer,
            _ = ended.changed() => break,
        };
        let Ok(answer) = answer else {
            break;
        };
        if let Some(back) = answer.get("line").and_then(Value::as_str) {
            let wrote = async {
                writing.write_all(back.as_bytes()).await?;
                writing.write_all(b"\n").await?;
                writing.flush().await
            };
            if wrote.await.is_err() {
                break;
            }
        }
    }
    let _ = writing.shutdown().await;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_name_is_quoted_as_the_shell_reads_it() {
        assert_eq!(quoted("tix"), "'tix'");
        assert_eq!(quoted("it's"), "'it'\\''s'");
    }

    #[test]
    fn a_variable_set_replaces_every_earlier_one() {
        let mut env: Vec<(OsString, OsString)> =
            vec![("PATH".into(), "/a".into()), ("PATH".into(), "/b".into())];
        assert_eq!(value_of(&env, "PATH").as_deref(), Some("/b"));
        set(&mut env, "PATH", "/c".into());
        assert_eq!(env, vec![("PATH".into(), "/c".into())]);
    }
}
