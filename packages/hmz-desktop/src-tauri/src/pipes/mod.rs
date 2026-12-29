//! Pipes the app opens for the page: one carrier to one daemon per
//! pipe, opened as its route says -- always the standard input and output of an `hmz connector
//! stdio`, here, in WSL or over `ssh`, which for `tcp` and `p2p` is handed the
//! daemon's secret first and holds the TLS itself -- and its bytes carried both ways unchanged
//! and in order. The page opens, writes and closes one with `pipe_open`, `pipe_send` and
//! `pipe_close`, answers what one asks with `pipe_answer`, and is told how it stands and what
//! it carries by the events `pipe_state`, `pipe_data` and `pipe_closed`.

mod route;
mod stdio;

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as BASE64;
use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::sync::mpsc;

use crate::lock;
use route::Route;
use stdio::{Kids, Said};

/// A carrier: bytes both ways.
pub trait Io: AsyncRead + AsyncWrite + Unpin + Send {}
impl<T: AsyncRead + AsyncWrite + Unpin + Send> Io for T {}
pub type Stream = Box<dyn Io>;

/// What the page is told.
#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(untagged)]
pub enum Event {
    State {
        pipe: String,
        state: &'static str,
        detail: String,
    },
    Data {
        pipe: String,
        data: String,
    },
    Closed {
        pipe: String,
        why: String,
    },
}

impl Event {
    /// The event's name.
    pub fn name(&self) -> &'static str {
        match self {
            Event::State { .. } => "pipe_state",
            Event::Data { .. } => "pipe_data",
            Event::Closed { .. } => "pipe_closed",
        }
    }
}

/// Where the page is told.
pub type Tell = Arc<dyn Fn(Event) + Send + Sync>;

/// What opening a pipe needs of the app.
#[derive(Clone, Default)]
pub struct Context {
    /// The app's version as PyPI has hmz's, None for a development build.
    pub hmz: Option<String>,
    /// The login shell's environment `unix`, `tcp` and `p2p` are run in, where an `hmz` is
    /// found in it.
    #[cfg(unix)]
    pub local: Option<crate::shell_env::Env>,
    /// The `hmz` in WSL `wsl`, `tcp` and `p2p` run, as the app chose it.
    #[cfg(windows)]
    pub wsl: Option<String>,
}

/// An open pipe, as the page reaches it.
struct Pipe {
    /// Where what the page sends goes, once the carrier is up; dropped to close it.
    sending: Option<mpsc::UnboundedSender<Vec<u8>>>,
    /// Where the page's answer goes, while the pipe is `asking`; dropped with the pipe, which is a
    /// no.
    asking: Option<std::sync::mpsc::Sender<bool>>,
    /// Dropped to close it before then.
    _closing: mpsc::UnboundedSender<Vec<u8>>,
}

static PIPES: Mutex<Option<HashMap<String, Pipe>>> = Mutex::new(None);
static NEXT: AtomicU64 = AtomicU64::new(1);

/// The page pipes are opened for: one more each time every pipe is closed, so that a pipe the
/// page that went asked for is not opened after it.
static PAGE: AtomicU64 = AtomicU64::new(0);

/// The page pipes are opened for now.
fn page() -> u64 {
    PAGE.load(Ordering::SeqCst)
}

/// Opens the carrier `route` names, with the `secret` of the daemon it reaches where it is
/// untrusted, for the page `page` says -- refused where every pipe was closed since; answers
/// the pipe at once, and tells the page how it stands from then on.
fn open_for(
    page: u64,
    route: &str,
    secret: Option<String>,
    context: Context,
    tell: Tell,
) -> Result<String, String> {
    let parsed = Route::parse(route)?;
    if !parsed.offered() {
        return Err(format!("{route} cannot be reached from here."));
    }
    let secret = secret.filter(|secret| !parsed.trusted() && !secret.is_empty());
    if !parsed.trusted() && secret.is_none() {
        return Err(format!(
            "{route} needs the secret of the daemon it reaches."
        ));
    }
    let pipe = format!("pipe-{}", NEXT.fetch_add(1, Ordering::Relaxed));
    let (closing, closed) = mpsc::unbounded_channel();
    {
        let mut pipes = lock(&PIPES);
        if PAGE.load(Ordering::SeqCst) != page {
            return Err("The page went.".into());
        }
        pipes.get_or_insert_default().insert(
            pipe.clone(),
            Pipe {
                sending: None,
                asking: None,
                _closing: closing,
            },
        );
    }
    log::info!("{pipe} opens {route}");
    let carried = Carried {
        pipe: pipe.clone(),
        route: route.to_owned(),
        tell,
    };
    tokio::spawn(carried.run(parsed, secret, context, closed));
    Ok(pipe)
}

/// Sends bytes, in base64, down an open pipe.
pub fn send(pipe: &str, data: &str) -> Result<(), String> {
    let bytes = BASE64
        .decode(data)
        .map_err(|_| "data is not base64.".to_owned())?;
    let pipes = lock(&PIPES);
    let sending = pipes
        .as_ref()
        .and_then(|pipes| pipes.get(pipe))
        .ok_or_else(|| format!("There is no pipe {pipe}."))?
        .sending
        .as_ref()
        .ok_or_else(|| format!("{pipe} is not up."))?;
    sending
        .send(bytes)
        .map_err(|_| format!("There is no pipe {pipe}."))
}

/// Closes a pipe, stopping what it started; nothing where it is closed already.
pub fn close(pipe: &str) {
    lock(&PIPES).as_mut().and_then(|pipes| pipes.remove(pipe));
}

/// Has a pipe ask; answers where its answer comes, which is no answer once it is closed.
fn asking(pipe: &str) -> std::sync::mpsc::Receiver<bool> {
    let (answering, answered) = std::sync::mpsc::channel();
    if let Some(pipe) = lock(&PIPES).as_mut().and_then(|pipes| pipes.get_mut(pipe)) {
        pipe.asking = Some(answering);
    }
    answered
}

/// Gives a pipe that is asking the page's answer; nothing where there is no such pipe or it
/// is not asking.
pub fn answer(pipe: &str, install: bool) {
    let answering = lock(&PIPES)
        .as_mut()
        .and_then(|pipes| pipes.get_mut(pipe))
        .and_then(|pipe| pipe.asking.take());
    if let Some(answering) = answering {
        let _ = answering.send(install);
    }
}

/// Closes every pipe: the page went, or is loaded again.
pub fn close_all() {
    let mut pipes = lock(&PIPES);
    PAGE.fetch_add(1, Ordering::SeqCst);
    pipes.take();
}

/// The PEP 440 version of the app's SemVer one, as PyPI has the same release: `0.5.0-rc.1` is
/// `0.5.0rc1`. None for a development build's `0.0.0`, and for what is no release.
pub fn pep440(semver: &str) -> Option<String> {
    let semver = semver.split('+').next().unwrap_or_default();
    let (release, pre) = match semver.split_once('-') {
        Some((release, pre)) => (release, Some(pre)),
        None => (semver, None),
    };
    let numbers: Vec<u64> = release
        .split('.')
        .map(|n| n.parse().ok())
        .collect::<Option<_>>()?;
    if numbers.len() != 3 || numbers == [0, 0, 0] {
        return None;
    }
    let mut version = format!("{}.{}.{}", numbers[0], numbers[1], numbers[2]);
    if let Some(pre) = pre {
        let n = pre.trim_start_matches(|c: char| !c.is_ascii_digit());
        let kind = match pre[..pre.len() - n.len()].trim_end_matches('.') {
            "alpha" | "a" => "a",
            "beta" | "b" => "b",
            "rc" | "c" => "rc",
            _ => return None,
        };
        let n: u64 = if n.is_empty() { 0 } else { n.parse().ok()? };
        version.push_str(&format!("{kind}{n}"));
    }
    Some(version)
}

/// What to do about uv finding no hmz of `version`, where that is what it said: the app's update
/// is out some minutes before the `hmz` of the same release is on PyPI.
pub fn unpublished(version: &str, said: &str) -> Option<String> {
    // uv may break its lines anywhere between two words.
    let said: Vec<&str> = said.split_whitespace().collect();
    said.join(" ")
        .contains("there is no version of hmz")
        .then(|| {
            format!(
                "uv finds no hmz {version}, which may not be on PyPI yet. Try again in a few minutes."
            )
        })
}

/// One pipe's carrier, from opening to closing.
struct Carried {
    pipe: String,
    route: String,
    tell: Tell,
}

impl Carried {
    fn state(&self, state: &'static str, detail: &str) {
        (self.tell)(Event::State {
            pipe: self.pipe.clone(),
            state,
            detail: detail.to_owned(),
        });
    }

    async fn run(
        self,
        route: Route,
        secret: Option<String>,
        context: Context,
        mut closed: mpsc::UnboundedReceiver<Vec<u8>>,
    ) {
        let kids = Kids::new();
        let said = Said::default();
        self.state("connecting", "");
        let opening = self.opened(route, secret, context, &kids, &said);
        let opened = tokio::select! {
            opened = opening => Some(opened),
            _ = closed.recv() => None,
        };
        let why = match opened {
            None => "closed".to_owned(),
            Some(Err(why)) => {
                log::info!("{} could not open {}: {why}", self.pipe, self.route);
                self.state("failed", &why);
                why
            }
            Some(Ok(carrier)) => self.carry(carrier, closed, &said).await,
        };
        lock(&PIPES)
            .as_mut()
            .and_then(|pipes| pipes.remove(&self.pipe));
        let ending = kids.clone();
        let _ = tokio::task::spawn_blocking(move || ending.end()).await;
        log::info!("{} to {} closed: {why}", self.pipe, self.route);
        (self.tell)(Event::Closed {
            pipe: self.pipe,
            why,
        });
    }

    /// Carries the page's bytes to the carrier and the carrier's to the page until either
    /// ends; answers why it ended.
    async fn carry(
        &self,
        carrier: Stream,
        mut closed: mpsc::UnboundedReceiver<Vec<u8>>,
        said: &Said,
    ) -> String {
        let (sending, mut sent) = mpsc::unbounded_channel();
        {
            let mut pipes = lock(&PIPES);
            let Some(pipe) = pipes.as_mut().and_then(|pipes| pipes.get_mut(&self.pipe)) else {
                return "closed".into();
            };
            pipe.sending = Some(sending);
        }
        self.state("up", "");
        let (mut from, mut to) = tokio::io::split(carrier);
        // Each way apart, so that a write waiting on the daemon never stops a read.
        let reading = async {
            let mut chunk = vec![0; 1 << 16];
            loop {
                match from.read(&mut chunk).await {
                    Ok(n @ 1..) => (self.tell)(Event::Data {
                        pipe: self.pipe.clone(),
                        data: BASE64.encode(&chunk[..n]),
                    }),
                    Ok(_) => {
                        let said = lock(said).clone();
                        return if said.is_empty() {
                            "The daemon closed it.".into()
                        } else {
                            said
                        };
                    }
                    Err(why) => return why.to_string(),
                }
            }
        };
        let writing = async {
            while let Some(bytes) = sent.recv().await {
                if let Err(why) = async {
                    to.write_all(&bytes).await?;
                    to.flush().await
                }
                .await
                {
                    return why.to_string();
                }
            }
            "closed".into()
        };
        tokio::select! {
            why = reading => why,
            why = writing => why,
            _ = closed.recv() => "closed".into(),
        }
    }

    /// Opens the carrier: `hmz connector stdio`, told the route where it is `tcp`, `p2p`
    /// or a socket of its own, and handed `secret` first.
    async fn opened(
        &self,
        route: Route,
        secret: Option<String>,
        context: Context,
        kids: &Arc<Kids>,
        said: &Said,
    ) -> Result<Stream, String> {
        let secret = secret.as_deref();
        match &route {
            #[cfg(unix)]
            Route::Unix(_) | Route::Tcp(..) | Route::P2p => {
                let env = context
                    .local
                    .as_ref()
                    .ok_or("hmz is not installed on this machine.")?;
                let routed = (route != Route::Unix(None)).then_some(self.route.as_str());
                let mut command = stdio::local(env, crate::config::hmz().as_deref(), routed);
                let kid = kids.spawn(&mut command)?;
                stdio::carried(&kid, said, false, secret)
            }
            #[cfg(windows)]
            Route::Wsl(distro) => {
                // Local's `hmz`, as the app chose it, in the default distribution alone.
                let hmz = context.wsl.as_deref().filter(|_| distro.is_none());
                let kid = kids.spawn(&mut stdio::wsl(distro.as_deref(), hmz, None))?;
                stdio::carried(&kid, said, true, None)
            }
            #[cfg(windows)]
            Route::Tcp(..) | Route::P2p => {
                let hmz = context.wsl.as_deref();
                let kid = kids.spawn(&mut stdio::wsl(None, hmz, Some(self.route.as_str())))?;
                stdio::carried(&kid, said, true, secret)
            }
            Route::Ssh(ssh) => {
                let (ssh, kids_, tell, pipe, name) = (
                    ssh.clone(),
                    kids.clone(),
                    self.tell.clone(),
                    self.pipe.clone(),
                    self.route.clone(),
                );
                let hmz = context.hmz.clone();
                // Asking has no deadline: it ends on the page's answer, or with the pipe.
                let kid = tokio::task::spawn_blocking(move || {
                    let answered = Mutex::new(None);
                    let say = |state: &'static str, detail: &str| {
                        // Held asking before the page is told, whose answer may come at once.
                        if state == "asking" {
                            *lock(&answered) = Some(asking(&pipe));
                        }
                        tell(Event::State {
                            pipe: pipe.clone(),
                            state,
                            detail: detail.to_owned(),
                        });
                    };
                    let asked = || {
                        let answered = lock(&answered).take();
                        answered.is_some_and(|answered| answered.recv().unwrap_or(false))
                    };
                    stdio::reach_ssh(&kids_, &ssh, &name, hmz.as_deref(), &say, &asked)
                })
                .await
                .map_err(|why| why.to_string())??;
                stdio::carried(&kid, said, false, None)
            }
            _ => Err(format!("{} cannot be reached from here.", self.route)),
        }
    }
}

/// What a pipe command needs of the app: its version, and, for `unix`, `tcp` and `p2p`, the
/// login shell's environment where an `hmz` is found in it, or on Windows the `hmz` the app
/// chose in WSL.
async fn context(app: &AppHandle, route: &str) -> Context {
    let version = app.package_info().version.to_string();
    #[cfg(unix)]
    let local = if matches!(
        Route::parse(route),
        Ok(Route::Unix(_) | Route::Tcp(..) | Route::P2p)
    ) {
        let app = app.clone();
        tokio::task::spawn_blocking(move || {
            let env = app
                .state::<crate::Shell>()
                .env
                .get_or_init(crate::shell_env::login)
                .clone();
            crate::hmz::find(&env, crate::config::hmz().as_deref()).map(|_| env)
        })
        .await
        .ok()
        .flatten()
    } else {
        None
    };
    #[cfg(windows)]
    let _ = route;
    #[cfg(windows)]
    let wsl = lock(&app.state::<crate::Shell>().hmz).clone();
    Context {
        hmz: pep440(&version),
        #[cfg(unix)]
        local,
        #[cfg(windows)]
        wsl,
    }
}

#[derive(Serialize)]
pub struct Opened {
    pipe: String,
}

#[tauri::command]
pub async fn pipe_open(
    app: AppHandle,
    route: String,
    secret: Option<String>,
) -> Result<Opened, String> {
    let page = page();
    let context = context(&app, &route).await;
    let tell: Tell = Arc::new(move |event: Event| {
        if let Err(why) = app.emit(event.name(), &event) {
            log::warn!("the page could not be told: {why}");
        }
    });
    open_for(page, &route, secret, context, tell).map(|pipe| Opened { pipe })
}

#[tauri::command]
pub fn pipe_send(pipe: String, data: String) -> Result<(), String> {
    send(&pipe, &data)
}

#[tauri::command]
pub fn pipe_close(pipe: String) {
    close(&pipe);
}

#[tauri::command]
pub fn pipe_answer(pipe: String, install: bool) {
    answer(&pipe, install);
}
