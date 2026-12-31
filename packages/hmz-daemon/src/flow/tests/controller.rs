//! A coganchor controller that is a double of its contract: it holds a worker's socket, greets it,
//! and hands on every line after.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::unix::OwnedReadHalf;
use tokio::net::{UnixListener, UnixStream};
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;

use super::bench::Bench;
use crate::seam::Failure;
use crate::seam::reach::{Answers, Asked, Controller, ControllerSession};
use crate::session::lock;
use crate::wire::line::longest;

/// The controller, whose workers are the test's.
pub struct Reaches {
    /// Where the flow's directory is here, which the worker is spoken of in.
    flow: PathBuf,
    socket: PathBuf,
    called: Mutex<Vec<(String, Value)>>,
    answers: Arc<Mutex<Option<Arc<dyn Answers>>>>,
    follows: Mutex<Option<mpsc::UnboundedSender<(String, Value)>>>,
    heard: Mutex<Option<mpsc::UnboundedReceiver<(String, Value)>>>,
    refuses: Option<&'static str>,
    /// Whether it answers nothing once a worker is started, its machine being out of reach.
    pub hangs: AtomicBool,
    /// The one thing it does not answer, before a worker is started, until it is let go on.
    pub stuck: Mutex<Option<(&'static str, CancellationToken)>>,
    pub closed: CancellationToken,
}

struct Session(Arc<Reaches>);

impl Reaches {
    pub fn of(bench: &Bench, refuses: Option<&'static str>) -> Arc<Self> {
        let (follows, heard) = mpsc::unbounded_channel();
        Arc::new(Self {
            flow: bench.launch.flow.at.clone(),
            socket: bench.home.path().join("far.sock"),
            called: Mutex::default(),
            answers: Arc::default(),
            follows: Mutex::new(Some(follows)),
            heard: Mutex::new(Some(heard)),
            refuses,
            hangs: AtomicBool::default(),
            stuck: Mutex::default(),
            closed: CancellationToken::new(),
        })
    }

    pub fn called(&self, method: &str) -> Vec<Value> {
        let called = lock(&self.called);
        let called = called.iter().filter(|one| one.0 == method);
        called.map(|one| one.1.clone()).collect()
    }

    /// Every call taken so far, by its method.
    pub fn calls(&self) -> Vec<String> {
        lock(&self.called).iter().map(|one| one.0.clone()).collect()
    }

    pub fn says(&self, method: &str, said: Value) {
        if let Some(follows) = &*lock(&self.follows) {
            let _ = follows.send((method.to_owned(), said));
        }
    }

    async fn waits(&self, what: &str) {
        let stuck = lock(&self.stuck).clone();
        if let Some((_, goes)) = stuck.filter(|one| one.0 == what) {
            lock(&self.called).push((format!("waiting {what}"), Value::Null));
            goes.cancelled().await;
        }
    }

    fn starts(self: &Arc<Self>) {
        let _ = std::fs::remove_file(&self.socket);
        let listener = UnixListener::bind(&self.socket).unwrap();
        let me = self.clone();
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    () = me.closed.cancelled() => return,
                    taken = listener.accept() => {
                        let of = ("far-token".to_owned(), me.closed.clone());
                        tokio::spawn(serves(taken.unwrap().0, of, me.answers.clone()));
                    }
                }
            }
        });
        let me = self.clone();
        tokio::spawn(async move {
            let gone = me.flow.join("gone");
            while !me.closed.is_cancelled() {
                if let Ok(status) = std::fs::read_to_string(&gone) {
                    let _ = std::fs::remove_file(&gone);
                    let status: i64 = status.parse().unwrap();
                    me.says("flows.exited", json!({"sub": "s1", "exit_code": status}));
                    return;
                }
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        });
        let data = STANDARD.encode("far up\nand");
        self.says(
            "flows.output",
            json!({"sub": "s1", "stream": 1, "data": data}),
        );
        let cb = format!("far-token:{}", self.socket.display());
        std::fs::write(self.flow.join("said"), cb).unwrap();
        std::fs::rename(self.flow.join("said"), self.flow.join("cb")).unwrap();
    }
}

/// The lines of one connection, read ahead of what is being answered: one that has hung up is seen
/// behind all it said.
struct Lines {
    from: OwnedReadHalf,
    ahead: Vec<u8>,
    ended: bool,
}

impl Lines {
    async fn more(&mut self) {
        self.ended = !matches!(self.from.read_buf(&mut self.ahead).await, Ok(1..));
    }

    /// The next, or an error where it is longer than a line may be.
    async fn next(&mut self) -> Option<Result<String, ()>> {
        loop {
            if let Some(at) = self.ahead.iter().position(|one| *one == b'\n') {
                let line: Vec<u8> = self.ahead.drain(..=at).collect();
                let line = String::from_utf8(line).unwrap().trim_end().to_owned();
                return Some(if at < longest::FLOW {
                    Ok(line)
                } else {
                    Err(())
                });
            }
            if self.ended {
                return None;
            }
            self.more().await;
        }
    }

    async fn closes(&mut self) {
        while !self.ended {
            self.more().await;
        }
    }
}

/// Serves one connection of a worker by its `token`, until it hangs up or the session is over.
/// Once nobody answers any more, the next line it sends ends it.
pub async fn serves(
    stream: UnixStream,
    (token, closed): (String, CancellationToken),
    answers: Arc<Mutex<Option<Arc<dyn Answers>>>>,
) {
    let (from, mut to) = stream.into_split();
    let mut lines = Lines {
        from,
        ahead: Vec::new(),
        ended: false,
    };
    let hello = lines.next().await.unwrap_or(Err(())).unwrap_or_default();
    assert!(hello.contains("callback.hello") && hello.contains(&token));
    loop {
        let line = tokio::select! {
            () = closed.cancelled() => return,
            line = lines.next() => line,
        };
        let line = match line {
            None => return,
            Some(Ok(line)) => line,
            Some(Err(())) => {
                let why = json!({"jsonrpc": "2.0", "error": {"code": 413, "message": "too long"}});
                let _ = to.write_all(format!("{why}\n").as_bytes()).await;
                return;
            }
        };
        let cancelled = CancellationToken::new();
        let gone = cancelled.clone();
        let _gone = cancelled.clone().drop_guard();
        let Some(answering) = lock(&answers).clone() else {
            return;
        };
        let asked = Asked {
            of: "f1".into(),
            kind: "flow".into(),
            line,
            cancelled,
        };
        let answering = answering.answer(asked);
        tokio::pin!(answering);
        let answered = tokio::select! {
            biased;
            () = closed.cancelled() => return,
            said = &mut answering => said.unwrap(),
            () = lines.closes() => {
                // It hung up on what it asked, which nobody waits for now.
                gone.cancel();
                let _ = answering.await;
                continue;
            }
        };
        if let Some(said) = answered
            && to.write_all(format!("{said}\n").as_bytes()).await.is_err()
        {
            return;
        }
    }
}

pub struct Opens(pub Arc<Reaches>);

#[async_trait]
impl Controller for Opens {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        self.0.waits("open").await;
        Ok(Arc::new(Session(self.0.clone())))
    }
}

#[async_trait]
impl ControllerSession for Session {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        lock(&self.0.called).push((method.to_owned(), params));
        if method != "flows.start" && self.0.hangs.load(Ordering::Relaxed) {
            std::future::pending::<()>().await;
        }
        self.0.waits(method).await;
        match method {
            "flows.start" => {
                if let Some(why) = self.0.refuses {
                    return Err(Failure::refused(502, why));
                }
                self.0.starts();
                Ok(json!({"flow": "f1", "sub": "s1"}))
            }
            "flows.stop" => {
                self.0
                    .says("flows.exited", json!({"sub": "s1", "signal": 9}));
                Ok(json!({}))
            }
            _ => Ok(json!({})),
        }
    }
    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<(String, Value)> {
        assert_eq!(id, "s1");
        lock(&self.0.heard).take().expect("followed once")
    }
    async fn answers(&self, answering: Arc<dyn Answers>) -> Result<String, Failure> {
        self.0.waits("answers").await;
        *lock(&self.0.answers) = Some(answering);
        Ok("b1".into())
    }
    fn close(&self) {
        lock(&self.0.called).push(("closed".into(), Value::Null));
        self.0.closed.cancel();
        lock(&self.0.answers).take();
    }
}
