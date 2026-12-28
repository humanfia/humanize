//! An anchor the coganchor controller holds open on another machine, and what is asked of it.

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as BASE64;
use nix::errno::Errno;
use serde_json::{Map, Value, json};
use tokio::sync::mpsc;

use crate::envs::trouble::Trouble;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};

/// The most bytes one `fs.read` or `fs.write` carries.
const CHUNK: usize = 1 << 20;
/// The codes the controller answers with where the target, or the session, is gone: the road
/// there, rather than what was asked.
const GONE: [i64; 2] = [502, 503];

/// What a refusal of the controller stands for. One with an `errno` is the machine's own answer.
fn trouble(why: &Failure) -> Trouble {
    let field = |name: &str| why.fields.get(name);
    let text = |name: &str| field(name).and_then(Value::as_str).map(str::to_owned);
    let errno = field("errno").and_then(Value::as_i64);
    if let Some(errno) = errno.and_then(|one| i32::try_from(one).ok()) {
        return Trouble {
            named: text("filename"),
            reported: true,
            ..Trouble::says(
                errno,
                text("strerror").unwrap_or_else(|| why.message.clone()),
            )
        };
    }
    if why.code.is_some_and(|one| GONE.contains(&one)) {
        return Trouble::gone(why.message.clone());
    }
    // Asked over a road that works.
    Trouble {
        reported: true,
        ..Trouble::says(Errno::EIO as i32, why.message.clone())
    }
}

/// One, with the session to the controller that holds it. Let go of once dropped, which is once
/// no call goes through it.
pub struct Anchor {
    session: Arc<dyn ControllerSession>,
    id: String,
    closed: AtomicBool,
}

/// How a command started on an anchor is heard: `exec.output` and `exec.exited`, whose end
/// without the second is the session's.
pub type Heard = mpsc::UnboundedReceiver<(String, Value)>;

/// A command started on an anchor.
pub struct Exec {
    anchor: Arc<Anchor>,
    id: String,
}

impl Anchor {
    /// Opens one on a target, which serves a directory of its under the path `named`.
    pub async fn open(
        controller: &dyn Controller,
        target: &str,
        named: &str,
        real: &str,
    ) -> Result<Arc<Self>, Trouble> {
        let session = controller.open().await.map_err(|why| {
            // A controller that takes no session cannot be reached, whatever it says of it.
            Trouble::gone(why.message)
        })?;
        let exports = json!([{"virtual": named, "real": real}]);
        let opened = session.call(
            "anchors.open",
            json!({"target": target, "exports": exports}),
        );
        let opened = opened.await.map_err(|why| trouble(&why)).and_then(|said| {
            let id = said["anchor"].as_str().map(str::to_owned);
            id.ok_or_else(|| Trouble::says(Errno::EIO as i32, "anchors.open named no anchor"))
        });
        match opened {
            Ok(id) => Ok(Arc::new(Self {
                session,
                id,
                closed: AtomicBool::new(false),
            })),
            Err(why) => {
                session.close();
                Err(why)
            }
        }
    }

    async fn call(&self, method: &str, params: Value) -> Result<Value, Trouble> {
        if self.closed.load(Ordering::SeqCst) {
            return Err(Trouble::gone(format!("the anchor {} was closed", self.id)));
        }
        let said = self.session.call(method, params).await;
        said.map_err(|why| trouble(&why))
    }

    /// Asks one `fs.*` of a path.
    pub async fn fs(&self, does: &str, path: &str, more: Value) -> Result<Value, Trouble> {
        let mut params = Map::from_iter([("anchor".to_owned(), json!(self.id))]);
        if !path.is_empty() {
            params.insert("path".to_owned(), json!(path));
        }
        if let Value::Object(more) = more {
            params.extend(more);
        }
        self.call(&format!("fs.{does}"), Value::Object(params))
            .await
    }

    pub async fn read(&self, path: &str) -> Result<Vec<u8>, Trouble> {
        let mut held = Vec::new();
        loop {
            let from = json!({"offset": held.len(), "length": CHUNK});
            let said = self.fs("read", path, from).await?;
            let some = bytes(&said["data"])?;
            held.extend(&some);
            if some.is_empty() || said["eof"].as_bool().unwrap_or(false) {
                return Ok(held);
            }
        }
    }

    /// Writes a file whole: the anchor lands it at once, follows a link at the path, makes the
    /// directories above it and keeps the mode it had.
    pub async fn write(&self, path: &str, data: &[u8]) -> Result<(), Trouble> {
        let mut at = 0;
        loop {
            let piece = &data[at..data.len().min(at + CHUNK)];
            let eof = at + piece.len() >= data.len();
            let piece = json!({"data": BASE64.encode(piece), "offset": at, "eof": eof});
            self.fs("write", path, piece).await?;
            if eof {
                return Ok(());
            }
            at += CHUNK;
        }
    }

    /// Starts a command, on a terminal of its own where a window is given as columns and rows.
    pub async fn start(
        self: &Arc<Self>,
        argv: &[String],
        cwd: &str,
        env: &HashMap<String, String>,
        window: Option<(u16, u16)>,
    ) -> Result<(Exec, Heard), Trouble> {
        let mut params = json!({
            "anchor": self.id, "argv": argv, "cwd": cwd, "env": env, "tty": window.is_some(),
        });
        if let Some((cols, rows)) = window {
            params["winsize"] = json!([rows, cols]);
        }
        let said = self.call("exec.start", params).await?;
        let (Some(id), Some(sub)) = (said["exec"].as_str(), said["sub"].as_str()) else {
            let why = "exec.start named no command";
            return Err(Trouble::says(Errno::EIO as i32, why));
        };
        let exec = Exec {
            anchor: self.clone(),
            id: id.to_owned(),
        };
        Ok((exec, self.session.follow(sub)))
    }

    /// Lets go of it, and of the calls going through it. Again, it does nothing.
    pub async fn close(&self) {
        if self.closed.swap(true, Ordering::SeqCst) {
            return;
        }
        let params = json!({"anchor": self.id});
        let _ = self.session.call("anchors.close", params).await;
        self.session.close();
    }
}

impl Drop for Anchor {
    fn drop(&mut self) {
        if self.closed.swap(true, Ordering::SeqCst) {
            return;
        }
        let (session, params) = (self.session.clone(), json!({"anchor": self.id}));
        match tokio::runtime::Handle::try_current() {
            Ok(runtime) => drop(runtime.spawn(async move {
                let _ = session.call("anchors.close", params).await;
                session.close();
            })),
            Err(_) => session.close(),
        }
    }
}

impl Exec {
    async fn call(&self, does: &str, mut params: Value) -> Result<(), Trouble> {
        params["exec"] = json!(self.id);
        self.anchor.call(&format!("exec.{does}"), params).await?;
        Ok(())
    }

    pub async fn types(&self, data: &[u8]) -> Result<(), Trouble> {
        let data = BASE64.encode(data);
        self.call("stdin", json!({"data": data})).await
    }

    pub async fn ends_input(&self) -> Result<(), Trouble> {
        self.call("stdin", json!({"data": "", "eof": true})).await
    }

    /// Signals its process group.
    pub async fn signals(&self, signal: i32) -> Result<(), Trouble> {
        self.call("signal", json!({"sig": signal})).await
    }

    pub async fn resize(&self, cols: u16, rows: u16) -> Result<(), Trouble> {
        self.call("resize", json!({"rows": rows, "cols": cols}))
            .await
    }

    /// Has the machine read no more of what it writes, or read it again.
    pub async fn hold(&self, held: bool) -> Result<(), Trouble> {
        self.call("hold", json!({"held": held})).await
    }
}

fn bytes(of: &Value) -> Result<Vec<u8>, Trouble> {
    let read = BASE64.decode(of.as_str().unwrap_or(""));
    read.map_err(|why| Trouble::says(Errno::EIO as i32, why.to_string()))
}

/// What a command said next.
pub enum Said {
    /// What it wrote, and whether to its standard error.
    Wrote(Vec<u8>, bool),
    /// 128 + N for one killed by signal N.
    Exited(i32),
    /// The session ended first.
    Gone,
}

pub async fn next(heard: &mut Heard) -> Said {
    while let Some((method, params)) = heard.recv().await {
        match method.as_str() {
            "exec.output" => {
                if let Ok(data) = bytes(&params["data"]) {
                    return Said::Wrote(data, params["stream"] == 2);
                }
            }
            "exec.exited" => {
                let number = |name: &str| params[name].as_i64().and_then(|one| one.try_into().ok());
                let signal = number("signal").filter(|one| *one != 0);
                // One that ended without saying how did not succeed.
                let killed = signal.map_or(1, |one: i32| 128 + one);
                return Said::Exited(number("exit_code").unwrap_or(killed));
            }
            "closed" => break,
            _ => {}
        }
    }
    Said::Gone
}
