//! A coganchor controller that is a double of its contract for this machine: each worker is a
//! process of a group of its own, which calls back on a socket that the double holds.

use std::collections::HashMap;
use std::os::unix::process::ExitStatusExt;
use std::path::Path;
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::net::UnixListener;
use tokio::process::Command;
use tokio::sync::{mpsc, watch};
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, STANDS};
use super::controller::serves;
use crate::seam::Failure;
use crate::seam::reach::{Answers, Controller, ControllerSession};
use crate::seam::run::Outcome;
use crate::session::lock;

type Told = (String, Value);

/// The controller, and what was asked of it.
#[derive(Clone, Default)]
pub struct Nearby {
    pub started: Arc<Mutex<Vec<Value>>>,
}

struct Session {
    all: Nearby,
    answers: Arc<Mutex<Option<Arc<dyn Answers>>>>,
    /// Each worker by its handle, which is its token too.
    flows: Mutex<HashMap<String, One>>,
    closed: CancellationToken,
}

struct One {
    pid: i32,
    heard: Option<mpsc::UnboundedReceiver<Told>>,
    exited: watch::Receiver<bool>,
}

#[async_trait]
impl Controller for Nearby {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        Ok(Arc::new(Session {
            all: self.clone(),
            answers: Arc::default(),
            flows: Mutex::default(),
            closed: CancellationToken::new(),
        }))
    }
}

/// Tells of what is written, as it is.
async fn told(mut from: impl AsyncRead + Unpin, stream: u8, to: mpsc::UnboundedSender<Told>) {
    let mut some = vec![0; 1 << 16];
    while let Ok(read @ 1..) = from.read(&mut some).await {
        let data = STANDARD.encode(&some[..read]);
        let _ = to.send((
            "flows.output".into(),
            json!({"stream": stream, "data": data}),
        ));
    }
}

/// Ends a worker as coganchor does: with its process group, which it leads.
fn kills(pid: i32) {
    // SAFETY: a plain system call on what the double started and has not waited for.
    unsafe { libc::killpg(pid, libc::SIGKILL) };
}

impl Session {
    fn starts(&self, said: &Value) -> Result<Value, Failure> {
        assert_eq!(
            (&said["target"], &said["fence"]),
            (&json!("local"), &json!({}))
        );
        let dir = TempDir::with_prefix("hn").unwrap();
        let at = dir.path().join("s");
        let token = dir.path().file_name().unwrap().to_str().unwrap().to_owned();
        let callback = format!("{token}:{}", at.display());
        let argv: Vec<String> = serde_json::from_value(said["argv"].clone()).unwrap();
        let env: HashMap<String, String> = serde_json::from_value(said["env"].clone()).unwrap();
        let mut command = Command::new(&argv[0]);
        command.args(&argv[1..]).env_clear().envs(env);
        command.env("HMZ_FLOW_CALLBACK", callback);
        if let Some(cwd) = said["cwd"].as_str() {
            command.current_dir(Path::new(cwd));
        }
        command.stdin(Stdio::null()).stdout(Stdio::piped());
        command.stderr(Stdio::piped()).process_group(0);
        let listener = UnixListener::bind(&at).unwrap();
        let mut child = command
            .spawn()
            .map_err(|why| Failure::refused(409, format!("cannot start flow worker: {why}")))?;
        let pid = child.id().unwrap() as i32;
        let (to, heard) = mpsc::unbounded_channel();
        let (exits, exited) = watch::channel(false);
        let over = self.closed.child_token();
        let (answers, ends, own) = (self.answers.clone(), over.clone(), token.clone());
        tokio::spawn(async move {
            loop {
                let taken = tokio::select! {
                    () = ends.cancelled() => return,
                    taken = listener.accept() => taken.unwrap().0,
                };
                let of = (own.clone(), ends.clone());
                tokio::spawn(serves(taken, of, answers.clone()));
            }
        });
        let printed = tokio::spawn(told(child.stdout.take().unwrap(), 1, to.clone()));
        tokio::spawn(told(child.stderr.take().unwrap(), 2, to.clone()));
        let closed = self.closed.clone();
        tokio::spawn(async move {
            let status = tokio::select! {
                status = child.wait() => status,
                () = closed.cancelled() => {
                    kills(pid);
                    child.wait().await
                }
            };
            let status = status.unwrap();
            let _ = tokio::time::timeout(Duration::from_millis(300), printed).await;
            let how = match status.code() {
                Some(code) => json!({"exit_code": code}),
                None => json!({"signal": status.signal()}),
            };
            let _ = to.send(("flows.exited".into(), how));
            let _ = exits.send(true);
            over.cancel();
            drop(dir);
        });
        let one = One {
            pid,
            heard: Some(heard),
            exited,
        };
        lock(&self.flows).insert(token.clone(), one);
        Ok(json!({"flow": token, "sub": token, "pid": pid}))
    }
}

#[async_trait]
impl ControllerSession for Session {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        match method {
            "flows.start" => {
                lock(&self.all.started).push(params.clone());
                self.starts(&params)
            }
            "flows.stop" => {
                let of = params["flow"].as_str().unwrap();
                let (pid, mut exited) = {
                    let flows = lock(&self.flows);
                    (flows[of].pid, flows[of].exited.clone())
                };
                kills(pid);
                let _ = exited.wait_for(|one| *one).await;
                Ok(json!({"left": 0}))
            }
            "callbacks.close" => {
                lock(&self.answers).take();
                Ok(json!({}))
            }
            _ => panic!("{method} is not asked for"),
        }
    }
    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<Told> {
        let mut flows = lock(&self.flows);
        flows.get_mut(id).unwrap().heard.take().unwrap()
    }
    async fn answers(&self, answering: Arc<dyn Answers>) -> Result<String, Failure> {
        *lock(&self.answers) = Some(answering);
        Ok("b1".into())
    }
    fn close(&self) {
        self.closed.cancel();
        lock(&self.answers).take();
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        self.close();
    }
}

/// REQ-DAEMON-014: the worker of an epic here is started by the controller, with the environment of
/// whoever starts it but for how that itself calls back.
#[tokio::test(flavor = "multi_thread")]
async fn the_worker_of_an_epic_here_is_started_by_the_controller() {
    let bench = Bench::new(json!({}));
    let ran = bench.runs(|_| async { Ok(json!({"value": 1})) });
    assert_eq!(ran.await.unwrap(), Outcome::Done(json!(1)));
    let started = lock(&bench.nearby.started).clone();
    let [one] = &started[..] else {
        panic!("one worker is started: {started:?}")
    };
    assert_eq!(one["argv"], json!(["/bin/sh", "-c", STANDS]));
    assert_eq!(one["cwd"], json!(bench.launch.flow.at.to_str().unwrap()));
    assert_eq!(one["env"]["PATH"], json!(std::env::var("PATH").unwrap()));
    assert!(one["env"].get("HMZ_FLOW_CALLBACK").is_none());
}

/// REQ-DAEMON-014: what one that is stopped printed last is told where it had an end alone, which is
/// what is cut off of a line whoever starts it.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_here_that_is_stopped_is_cut_off_in_a_line_that_had_no_end() {
    let mut bench = Bench::new(json!({}));
    let exec = bench.launch.flow.exec.as_mut().unwrap();
    exec[2] = exec[2].replace("echo \"worker up\"", "printf 'worker up\\nno end'");
    let ran = bench.runs(|_| async { Ok(json!({"value": 1})) });
    assert_eq!(ran.await.unwrap(), Outcome::Done(json!(1)));
    let printed = bench
        .told
        .all()
        .into_iter()
        .filter(|one| one.0 == "printed");
    let printed: Vec<String> = printed.map(|one| one.1).collect();
    assert_eq!(printed, ["worker up"]);
}
