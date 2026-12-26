//! A flow worker on another machine: its files and its Python put there, and its calls taken
//! through the coganchor controller alone.

use std::collections::HashMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use hmz_wire::flow::ErrorKind;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::{Mutex, OnceCell, watch};
use tokio_util::sync::CancellationToken;
use walkdir::WalkDir;

use super::failing::failure;
use super::talk::{Dispatch, Speaker, Talk};
use super::worker::{PYTHON, Prints, Worker, command, ended, unstarted};
use crate::seam::Failure;
use crate::seam::env::{Command, EnvDriver};
use crate::seam::flow::Found;
use crate::seam::reach::{Answers, Asked, Clock, Controller, ControllerSession};
use crate::session::lock;

/// The Python a flow written in it runs on there, and the release of its package.
const VERSION: &str = "3.13";
const RELEASE: &str = env!("CARGO_PKG_VERSION");
/// How long making a Python there may take, and copying a few files.
const PROVISIONING: Duration = Duration::from_secs(900);
const COPYING: Duration = Duration::from_secs(120);
/// How much of files goes in one command: what a system takes as one argument is 128 KiB.
const PIECE: usize = 60 * 1024;

/// Names the directory everything is kept in there.
const ROOT: &str = r#"root="${XDG_CACHE_HOME:-$HOME/.cache}/hmz/flow-workers""#;

/// Makes the environment of a worker beside where it is to be, and puts it there whole: another
/// doing the same meanwhile finds one of the two, never half of one.
const PROVISIONS: &str = r#"
venv="$root/$1"
whole() { test -x "$venv/bin/python" && test -f "$venv/.hmz-ready"; }
if whole; then printf '%s\n' "$root"; exit 0; fi
mkdir -p "$root"
making="$(mktemp -d "$root/.$1.XXXXXX")"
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
            done = self.carries(script, args, limit) => done,
        }
    }

    async fn carries(
        &self,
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
        let ran = self.env.exec(Command::Argv(argv), Some(limit), &[]).await?;
        if ran.status == 0 {
            return Ok(ran.stdout);
        }
        let said = [&ran.stderr, &ran.stdout].map(|one| one.trim().to_owned());
        let said = said.into_iter().find(|one| !one.is_empty());
        let said = said.unwrap_or_else(|| format!("it ended with status {}", ran.status));
        Err(Failure::new("FlowRuntimeError", said))
    }

    /// The Python of the worker there, made where that machine has none yet.
    pub async fn python(&self) -> Result<String, Failure> {
        let digest = digest();
        let package = format!("hmz-flowrt=={RELEASE}");
        let args = [digest.as_str(), VERSION, &package];
        let made = self.does(PROVISIONS.to_owned(), &args, PROVISIONING);
        let made = made
            .await
            .map_err(|why| unstarted(format!("remote flow_env bootstrap failed: {why}")))?;
        // Whatever a login shell greets with comes before it.
        let root = made.trim_end().lines().last().unwrap_or("");
        Ok(format!("{root}/{digest}/bin/python"))
    }

    async fn root(&self) -> Result<&str, Failure> {
        let root = self.root.get_or_try_init(|| async {
            let said = "mkdir -p \"$root\"\nprintf '%s\\n' \"$root\"\n".to_owned();
            let said = self.does(said, &[], COPYING).await?;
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
        let staging = format!("{under}.{}", hex::encode(rand::random::<[u8; 6]>()));
        let (made, named) = (quoted(&staging), quoted(name));
        let copies = async {
            for piece in &packed.pieces {
                let enters = format!("mkdir -p {made}/{named}\ncd {made}/{named}\n");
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
        if let Err(why) = copies.await {
            let removes = format!("rm -rf {made}\n");
            let _ = self.carries(removes, &[], COPYING).await;
            return Err(why);
        }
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
        let entries = WalkDir::new(home).min_depth(1).sort_by_file_name();
        for one in entries.into_iter().filter_entry(kept) {
            let one = one?;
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
                adds(format!("ln -s {} {at}\n", quoted(&to)));
            } else if kind.is_file() {
                let held = std::fs::read(one.path())?;
                let runs = one.metadata()?.permissions().mode() & 0o111 != 0;
                said(if runs { "program" } else { "file" }, &held);
                adds(format!(": > {at}\n"));
                for some in held.chunks(PIECE) {
                    let some = STANDARD.encode(some);
                    adds(format!("printf %s {some} | base64 -d >> {at}\n"));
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

/// One worker there, by the session of the controller it is held in.
pub struct There {
    session: Arc<dyn ControllerSession>,
    flow: String,
    callbacks: String,
}

impl There {
    pub async fn stops(&self) {
        let _ = self
            .session
            .call("flows.stop", json!({ "flow": self.flow }))
            .await;
    }

    pub async fn lets_go(&self) {
        let closed = json!({ "callbacks": self.callbacks });
        let _ = self.session.call("callbacks.close", closed).await;
    }

    pub fn closes(&self) {
        self.session.close();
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
            () = asked.cancelled.cancelled() => None,
        };
        Ok(answered.map(|line| String::from_utf8_lossy(&line).trim_end().to_owned()))
    }
}

impl Worker {
    /// Starts the worker of a flow on another machine, its directory there `at`.
    pub async fn far(
        far: &Far,
        (flow, at): (&Found, &str),
        (controller, clock): (&dyn Controller, Arc<dyn Clock>),
        (talk, dispatch): (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
    ) -> Result<Self, Failure> {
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
        let failed =
            |why: Failure| unstarted(format!("remote flow_env worker launch failed: {why}"));
        let session = controller.open().await.map_err(failed)?;
        let started = async {
            let answering = Answering {
                talk: talk.clone(),
                dispatch,
            };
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
            Ok::<_, Failure>((callbacks, both?))
        };
        let (callbacks, (flow, sub)) = match started.await {
            Ok(started) => started,
            Err(why) => {
                session.close();
                return Err(failed(why));
            }
        };
        let (tells, went) = watch::channel(false);
        tokio::spawn(followed(session.follow(&sub), talk.clone(), prints, tells));
        let there = There {
            session,
            flow,
            callbacks,
        };
        Ok(Self::there(there, went, talk, clock))
    }
}

/// Follows a worker there to its end.
async fn followed(
    mut heard: tokio::sync::mpsc::UnboundedReceiver<(String, Value)>,
    talk: Arc<Talk>,
    prints: Prints,
    tells: watch::Sender<bool>,
) {
    let printing = std::sync::Mutex::new([Vec::new(), Vec::new()]);
    let mut how = "as its machine was lost".to_owned();
    while let Some((method, said)) = heard.recv().await {
        match method.as_str() {
            "flows.output" => {
                let data = said["data"]
                    .as_str()
                    .and_then(|one| STANDARD.decode(one).ok());
                let mut printing = lock(&printing);
                let held = &mut printing[usize::from(said["stream"] == 2)];
                held.extend(data.unwrap_or_default());
                while let Some(end) = held.iter().position(|one| *one == b'\n') {
                    let line: Vec<u8> = held.drain(..=end).collect();
                    prints(String::from_utf8_lossy(&line).trim_end());
                }
            }
            "flows.exited" => {
                how = match (said["exit_code"].as_i64(), said["signal"].as_i64()) {
                    (Some(code), _) => format!("with status {code}"),
                    (_, Some(signal)) => format!("by signal {signal}"),
                    _ => "there".to_owned(),
                };
                break;
            }
            "closed" => break,
            _ => {}
        }
    }
    for rest in lock(&printing).iter().filter(|one| !one.is_empty()) {
        prints(String::from_utf8_lossy(rest).trim_end());
    }
    talk.gone(Failure::new("FlowRuntimeError", ended(&how)));
    let _ = tells.send(true);
}
