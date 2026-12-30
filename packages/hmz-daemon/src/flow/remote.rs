//! A flow worker on another machine: its files and its Python put there, and its calls taken
//! through the coganchor controller alone.

use std::collections::HashMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::json;
use sha2::{Digest, Sha256};
use tokio::runtime::Handle;
use tokio::sync::{Mutex, OnceCell, watch};
use tokio_util::sync::CancellationToken;

use super::failing::failure;
use super::talk::{Dispatch, Speaker, Talk};
use super::there::{Opened, There, followed, opens};
use super::worker::{PYTHON, Prints, STARTING, Worker, command, unstarted};
use super::workers::Workers;
use crate::seam::Failure;
use crate::seam::env::{Command, EnvDriver};
use crate::seam::flow::Found;
use crate::seam::reach::{Answers, Asked, Clock, Controller};
use crate::walking::{unwalkable, walk};

/// The Python a flow written in it runs on there, and the release of its package.
const VERSION: &str = "3.13";
const RELEASE: &str = env!("CARGO_PKG_VERSION");
/// How long making a Python there may take, and copying a few files.
const PROVISIONING: Duration = Duration::from_secs(900);
const COPYING: Duration = Duration::from_secs(120);
/// How long an answer takes to reach the machine of a worker, as far as anybody here can tell.
const RELAYING: Duration = Duration::from_millis(100);
/// How much of files goes in one command: what a system takes as one argument is 128 KiB.
const PIECE: usize = 60 * 1024;

/// How long taking away what was half made there is waited for.
const REMOVING: Duration = Duration::from_secs(5);

/// Names the directory everything is kept in there.
const ROOT: &str = r#"root="${XDG_CACHE_HOME:-$HOME/.cache}/hmz/flow-workers""#;

/// Takes away what was being put there and never was, as where whoever put it was killed, or lost
/// the machine: a day old, which nothing being put there still is.
const SWEEPS: &str = r#"
find "$root" -mindepth 1 -maxdepth 1 -type d -name '.*.*' -mtime +0 -exec rm -rf {} + 2>/dev/null || :
find "$root/flows" -mindepth 1 -maxdepth 1 -type d -name '*.*' -mtime +0 -exec rm -rf {} + 2>/dev/null || :
"#;

/// Finds the option `base64` decodes by there: BusyBox's knows `-d` alone, and an older Mac's does
/// not, which may be another there. So it is told by what comes of it.
const DECODES: &str = r#"
if [ "$(printf aA== | base64 -d 2>/dev/null)" = h ]; then decodes=-d; else decodes=--decode; fi
"#;

/// Makes the environment of a worker beside where it is to be, and puts it there whole: another
/// doing the same meanwhile finds one of the two, never half of one.
const PROVISIONS: &str = r#"
venv="$root/$1"
whole() { test -x "$venv/bin/python" && test -f "$venv/.hmz-ready"; }
if whole; then printf '%s\n' "$root"; exit 0; fi
mkdir -p "$root"
making="$root/$4"
mkdir -m 700 "$making"
trap 'rm -rf "$making"' EXIT
if command -v uv >/dev/null 2>&1; then
  uv venv --python "$2" "$making/venv" >&2
  uv pip install --python "$making/venv/bin/python" "$3" >&2
else
  python3 -m venv "$making/venv" >&2
  "$making/venv/bin/python" -m pip install --no-input "$3" >&2
fi
touch "$making/venv/.hmz-ready"
if ! whole; then
  if test -e "$venv"; then mv "$venv" "$making/broken" 2>/dev/null || true; fi
  "$making/venv/bin/python" -c 'import os, sys; os.rename(*sys.argv[1:])' \
    "$making/venv" "$venv" 2>/dev/null || whole
fi
printf '%s\n' "$root"
"#;

/// The machine a worker is on, where that is another than this one.
pub struct Far {
    pub env: Arc<dyn EnvDriver>,
    /// Cuts short what is put there, once the epic is told to stop.
    stopping: CancellationToken,
    root: OnceCell<String>,
    /// Where each directory put there is.
    put: Mutex<HashMap<PathBuf, String>>,
}

/// A directory something is being put together in there, taken away where this is dropped before it
/// is in its place.
struct Beside {
    env: Arc<dyn EnvDriver>,
    /// As the shell there is to read it.
    at: String,
    left: bool,
}

impl Beside {
    /// Waits for what is put together in it, and a while for it to be gone where that fails: a
    /// machine that answers nothing any more holds no stop up, and has it swept once it does.
    async fn holds<T>(
        mut self,
        made: impl Future<Output = Result<T, Failure>>,
    ) -> Result<T, Failure> {
        let made = made.await;
        if made.is_err() {
            let _ = tokio::time::timeout(REMOVING, removes(&*self.env, &self.at)).await;
        }
        self.left = false;
        made
    }
}

impl Drop for Beside {
    fn drop(&mut self) {
        if let (true, Ok(runtime)) = (self.left, Handle::try_current()) {
            let (env, at) = (self.env.clone(), std::mem::take(&mut self.at));
            runtime.spawn(async move { removes(&*env, &at).await });
        }
    }
}

/// Removes a directory there, once more where what was being killed still wrote in it.
async fn removes(env: &dyn EnvDriver, at: &str) {
    let script = format!("rm -rf {at} 2>/dev/null || {{ sleep 1; rm -rf {at}; }}\n");
    let _ = carries(env, script, &[], COPYING).await;
}

/// Runs a script there, and answers what it says.
async fn carries(
    env: &dyn EnvDriver,
    script: String,
    args: &[&str],
    limit: Duration,
) -> Result<String, Failure> {
    let script = format!("set -eu\n{ROOT}\n{script}");
    let mut argv = vec![
        "/bin/sh".to_owned(),
        "-lc".to_owned(),
        script,
        "sh".to_owned(),
    ];
    argv.extend(args.iter().map(|one| (*one).to_owned()));
    let ran = env.exec(Command::Argv(argv), Some(limit), &[]).await?;
    if ran.status == 0 {
        return Ok(ran.stdout);
    }
    let said = [&ran.stderr, &ran.stdout].map(|one| one.trim().to_owned());
    let said = said.into_iter().find(|one| !one.is_empty());
    let said = said.unwrap_or_else(|| format!("it ended with status {}", ran.status));
    Err(Failure::new("FlowRuntimeError", said))
}

/// A name no other of its kind has.
fn random() -> String {
    hex::encode(rand::random::<[u8; 6]>())
}

/// The name of the environment of a worker, by the Python it is of and what is in it.
fn digest() -> String {
    let of = json!([VERSION, format!("hmz-flowrt=={RELEASE}")]).to_string();
    hex::encode(Sha256::digest(of))[..24].to_owned()
}

fn quoted(text: &str) -> String {
    format!("'{}'", text.replace('\'', r"'\''"))
}

impl Far {
    pub fn new(env: Arc<dyn EnvDriver>, stopping: CancellationToken) -> Arc<Self> {
        Arc::new(Self {
            env,
            stopping,
            root: OnceCell::new(),
            put: Mutex::default(),
        })
    }

    /// Runs a script there, given up where the epic is told to stop.
    async fn does(
        &self,
        script: String,
        args: &[&str],
        limit: Duration,
    ) -> Result<String, Failure> {
        tokio::select! {
            biased;
            () = self.stopping.cancelled() => Err(failure(
                ErrorKind::FlowCancelled,
                "The run was told to stop.",
            )),
            done = carries(&*self.env, script, args, limit) => done,
        }
    }

    fn beside(&self, at: String) -> Beside {
        Beside {
            env: self.env.clone(),
            at,
            left: true,
        }
    }

    /// The Python of the worker there, made where that machine has none yet.
    pub async fn python(&self) -> Result<String, Failure> {
        let digest = digest();
        let package = format!("hmz-flowrt=={RELEASE}");
        let beside = format!(".{digest}.{}", random());
        let args = [digest.as_str(), VERSION, &package, &beside];
        let made = self.does(format!("{SWEEPS}{PROVISIONS}"), &args, PROVISIONING);
        let made = self.beside(format!("\"$root/{beside}\"")).holds(made);
        let made = made
            .await
            .map_err(|why| unstarted(format!("remote flow_env bootstrap failed: {why}")))?;
        // Whatever a login shell greets with comes before it.
        let root = made.trim_end().lines().last().unwrap_or("");
        Ok(format!("{root}/{digest}/bin/python"))
    }

    async fn root(&self) -> Result<&str, Failure> {
        let root = self.root.get_or_try_init(|| async {
            let said = "mkdir -p \"$root\"\nprintf '%s\\n' \"$root\"\n";
            let said = self.does(format!("{SWEEPS}{said}"), &[], COPYING).await?;
            Ok::<_, Failure>(said.trim_end().lines().last().unwrap_or("").to_owned())
        });
        root.await.map(String::as_str)
    }

    /// Puts a directory of this machine there, once for what is in it, and answers where.
    pub async fn puts(&self, home: &Path) -> Result<String, Failure> {
        let mut put = self.put.lock().await;
        if let Some(at) = put.get(home) {
            return Ok(at.clone());
        }
        let from = home.to_owned();
        let packed = tokio::task::spawn_blocking(move || Packed::of(&from)).await;
        let packed = packed
            .map_err(std::io::Error::other)
            .flatten()
            .map_err(|why| {
                let why = format!("{} cannot be read: {why}", home.display());
                Failure::new("FlowRuntimeError", why)
            })?;
        let name = home.file_name().unwrap_or_default().to_string_lossy();
        let under = format!("{}/flows/{}", self.root().await?, packed.digest);
        let at = format!("{under}/{name}");
        if self.copied(&packed, &under, &name).await.map_err(|why| {
            let why =
                format!("The flow's files cannot be put on the machine it is to run on: {why}");
            Failure::new("FlowRuntimeError", why)
        })? {
            put.insert(home.to_owned(), at.clone());
        }
        Ok(at)
    }

    /// Copies some files beside where they are to be, and puts them there whole.
    async fn copied(&self, packed: &Packed, under: &str, name: &str) -> Result<bool, Failure> {
        let there = quoted(under);
        let has = format!("if test -d {there}; then echo yes; else echo no; fi\n");
        let has = self.does(has, &[], COPYING).await?;
        if has.trim_end().ends_with("yes") {
            return Ok(true);
        }
        let staging = format!("{under}.{}", random());
        let (made, named) = (quoted(&staging), quoted(name));
        let copies = async {
            for piece in &packed.pieces {
                let enters = format!("mkdir -p {made}/{named}\ncd {made}/{named}\n{DECODES}");
                self.does(enters + piece, &[], COPYING).await?;
            }
            // Renamed onto one that is there it would fail, or go inside it: either way what is
            // there is the same, and whole.
            let lands = format!(
                "test -d {there} || mv {made} {there} 2>/dev/null || test -d {there}\n\
                 rm -rf {made} {there}/{}\n",
                quoted(staging.rsplit('/').next().unwrap_or(""))
            );
            self.does(lands, &[], COPYING).await
        };
        self.beside(made.clone()).holds(copies).await?;
        Ok(true)
    }
}

/// What a directory holds, as the commands that make it again.
struct Packed {
    digest: String,
    pieces: Vec<String>,
}

impl Packed {
    fn of(home: &Path) -> std::io::Result<Self> {
        // Its name is a part of where it is put, and so of whether it is there.
        let name = home.file_name().unwrap_or_default().as_encoded_bytes();
        let mut all = Sha256::new();
        all.update((name.len() as u64).to_le_bytes());
        all.update(name);
        let mut pieces = vec![String::new()];
        let mut adds = |line: String| {
            if pieces
                .last()
                .is_none_or(|last| last.len() + line.len() > PIECE * 3 / 2)
            {
                pieces.push(String::new());
            }
            pieces.last_mut().expect("one is there").push_str(&line);
        };
        let kept = |one: &walkdir::DirEntry| {
            one.depth() == 0 || (one.file_name() != ".git" && one.file_name() != "__pycache__")
        };
        let entries = walk(home).min_depth(1).sort_by_file_name();
        for one in entries.into_iter().filter_entry(kept) {
            let one = one.map_err(|why| std::io::Error::other(unwalkable(&why)))?;
            let name = one.path().strip_prefix(home).expect("under it");
            let name = name.to_string_lossy().into_owned();
            // A path is never taken for an option.
            let at = quoted(&format!("./{name}"));
            let kind = one.file_type();
            let mut said = |kind: &str, held: &[u8]| {
                for part in [kind.as_bytes(), name.as_bytes(), held] {
                    all.update((part.len() as u64).to_le_bytes());
                    all.update(part);
                }
            };
            if kind.is_dir() {
                said("dir", b"");
                adds(format!("mkdir -p {at}\n"));
            } else if kind.is_symlink() {
                let to = std::fs::read_link(one.path())?;
                let to = to.to_string_lossy();
                said("link", to.as_bytes());
                adds(format!("ln -s -- {} {at}\n", quoted(&to)));
            } else if kind.is_file() {
                let held = std::fs::read(one.path())?;
                let runs = std::fs::symlink_metadata(one.path())?.permissions().mode() & 0o111 != 0;
                said(if runs { "program" } else { "file" }, &held);
                adds(format!(": > {at}\n"));
                for some in held.chunks(PIECE) {
                    let some = STANDARD.encode(some);
                    adds(format!("printf %s {some} | base64 $decodes >> {at}\n"));
                }
                if runs {
                    adds(format!("chmod +x {at}\n"));
                }
            }
        }
        Ok(Self {
            digest: hex::encode(all.finalize())[..24].to_owned(),
            pieces,
        })
    }
}

/// Answers the lines of one worker. The node holds its token, and has greeted it already.
struct Answering {
    talk: Arc<Talk>,
    dispatch: Arc<dyn Dispatch>,
}

#[async_trait]
impl Answers for Answering {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        let speaker = Speaker::default();
        let answered = tokio::select! {
            biased;
            said = self.talk.answer(asked.line.as_bytes(), &speaker, &*self.dispatch) => said,
            () = asked.cancelled.cancelled() => {
                self.talk.hung_up(&speaker).await;
                None
            }
        };
        if speaker.is_holding() {
            // Nothing says here when the answer was written there: what is told once it was goes
            // the same way, a while after it.
            tokio::spawn(async move {
                tokio::time::sleep(RELAYING).await;
                speaker.written();
            });
        }
        Ok(answered.map(|line| String::from_utf8_lossy(&line).trim_end().to_owned()))
    }
}

impl Worker {
    /// Starts the worker of a flow on another machine, its directory there `at`.
    pub async fn far(
        far: &Far,
        (flow, at): (&Found, &str),
        (controller, clock): (Arc<dyn Controller>, Arc<dyn Clock>),
        (talk, dispatch): (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
        workers: &Workers,
    ) -> Result<Self, Failure> {
        let held = workers.hold()?;
        let placement = far.env.placement();
        let anchor = placement.wire.anchor.as_ref();
        let target = anchor.map(|one| one.target.clone()).ok_or_else(|| {
            unstarted(format!(
                "{} is no other machine to run a flow on",
                far.env.spelled()
            ))
        })?;
        let (argv, cwd) = if flow.format == "0" {
            let python = far.python().await?;
            let argv = std::iter::once(python).chain(PYTHON.map(str::to_owned));
            (argv.collect(), far.env.workdir().to_owned())
        } else {
            let mut argv = command(flow)?.to_vec();
            if flow.at.join(&argv[0]).is_file() {
                argv[0] = format!("{at}/{}", argv[0]);
            }
            (argv, at.to_owned())
        };
        let answering = Answering {
            talk: talk.clone(),
            dispatch,
        };
        let started = async {
            let mut opened = Opened {
                session: opens(controller).await?,
                kept: false,
            };
            let session = opened.session.clone();
            let callbacks = session.answers(Arc::new(answering)).await?;
            let mut said = json!({
                "target": target, "argv": argv, "fence": {}, "callbacks": callbacks,
            });
            // A directory under the home of whoever is signed in there is none a node takes.
            if cwd.starts_with('/') {
                said["cwd"] = json!(cwd);
            }
            let said = session.call("flows.start", said).await?;
            let named = |name: &str| said[name].as_str().map(str::to_owned);
            let both = named("flow").zip(named("sub"));
            let both = both.ok_or_else(|| Failure::new("InternalError", "it was given no handle"));
            let both = both?;
            opened.kept = true;
            Ok::<_, Failure>((session, callbacks, both))
        };
        let started = tokio::select! {
            biased;
            started = started => started,
            () = far.stopping.cancelled() => {
                Err(failure(ErrorKind::FlowCancelled, "the run was stopped"))
            },
            () = clock.sleep(STARTING) => {
                let why = format!("nothing answered within {} s", STARTING.as_secs());
                Err(failure(ErrorKind::FlowRuntimeError, why))
            }
        };
        let (session, callbacks, (flow, sub)) = started
            .map_err(|why| unstarted(format!("remote flow_env worker launch failed: {why}")))?;
        let (tells, went) = watch::channel(false);
        tokio::spawn(followed(session.follow(&sub), talk.clone(), prints, tells));
        let there = There {
            session,
            flow,
            callbacks,
        };
        Ok(Self::there(there, went, talk, clock, held))
    }
}
