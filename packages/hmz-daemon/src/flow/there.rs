//! A worker that the coganchor controller started, on this machine or another: the session it is
//! held in, what is told of it from there, and its calls, which come through the controller alone.

use std::io::Write as _;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Map, Value, json};
use tokio::io::AsyncWriteExt;
use tokio::sync::{mpsc, oneshot, watch};

use super::failing::failure;
use super::talk::{Dispatch, Fate, Speaker, Talk};
use super::worker::{DRAINING, Launch, Prints, STARTING, Worker, ended, passes};
use crate::going::Held;
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::reach::{Answers, Asked, Clock, Controller, ControllerSession};
use crate::trace::noted;
use crate::trace::own::{self, Own};

/// How long an answer takes to reach a worker there, as far as anybody here can tell.
const RELAYING: Duration = Duration::from_millis(100);

/// One worker there, by the session of the controller it is held in.
pub struct There {
    session: Arc<dyn ControllerSession>,
    flow: String,
    callbacks: String,
}

/// What a worker is started with there.
pub struct Start {
    /// Its machine, as a target spells it.
    pub target: String,
    pub argv: Vec<String>,
    pub cwd: Option<String>,
    /// All of its environment but what it calls back by, or None for its machine's own.
    pub env: Option<Map<String, Value>>,
}

impl There {
    /// Has it and all it started killed, and waits until they are gone.
    pub async fn stops(&self) {
        let stops = json!({ "flow": self.flow });
        let said = self.session.call("flows.stop", stops).await;
        if let Some(left @ 1..) = said.ok().and_then(|said| said["left"].as_u64()) {
            logs(format_args!(
                "the worker of a flow could not be killed: {left} of its processes are left"
            ));
        }
    }

    /// Answers nothing it asks from here on.
    pub async fn lets_go(&self) {
        let closed = json!({ "callbacks": self.callbacks });
        let _ = self.session.call("callbacks.close", closed).await;
    }

    pub fn closes(&self) {
        self.session.close();
    }
}

/// A session with the controller, closed with all it started unless it is kept.
struct Opened {
    session: Arc<dyn ControllerSession>,
    kept: bool,
}

impl Drop for Opened {
    fn drop(&mut self) {
        if !self.kept {
            self.session.close();
        }
    }
}

/// Opens a session: closed where it opens once nobody waits for it any more.
pub(super) async fn opens(
    controller: Arc<dyn Controller>,
) -> Result<Arc<dyn ControllerSession>, Failure> {
    let (sends, opened) = oneshot::channel();
    tokio::spawn(async move {
        if let Err(Ok(late)) = sends.send(controller.open().await) {
            late.close();
        }
    });
    let opened = opened.await;
    opened.unwrap_or_else(|why| Err(failure(ErrorKind::InternalError, why.to_string())))
}

/// Follows a worker there to its end.
async fn followed(
    mut heard: mpsc::UnboundedReceiver<(String, Value)>,
    (lost, own, is_here): (&'static str, Option<Own>, bool),
    talk: Arc<Talk>,
    prints: Prints,
    tells: watch::Sender<bool>,
) {
    let (mut printing, from) = tokio::io::duplex(1 << 16);
    let fate = talk.fate();
    // Of one here, a last line that has no end is told as of any here: where it went by itself.
    let is_told = move || !is_here || !matches!(*fate.borrow(), Fate::Stopped);
    let printed = tokio::spawn(passes(from, is_told, prints));
    let mut how = lost.to_owned();
    while let Some((method, said)) = heard.recv().await {
        match method.as_str() {
            "flows.output" => {
                let data = said["data"].as_str().map(|one| STANDARD.decode(one));
                let data = data.and_then(Result::ok).unwrap_or_default();
                if said["stream"] == 2 {
                    // Into the log of this process, as that of a worker here goes.
                    let _ = std::io::stderr().write_all(&data);
                    continue;
                }
                let _ = printing.write_all(&data).await;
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
    drop((printing, own));
    let _ = tokio::time::timeout(DRAINING, printed).await;
    talk.gone(Failure::new("FlowRuntimeError", ended(&how)));
    let _ = tells.send(true);
}

/// Answers the lines of one worker. Its node holds its token, and has greeted it already.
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
        // One given up as it was answered hears nothing of what that hands it.
        if asked.cancelled.is_cancelled()
            && let Some(line) = &answered
        {
            self.talk.unheard(line);
        }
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
    /// Starts one through the controller. It is ended again where this is dropped before it
    /// answers. One of this machine's was started by its `launch`, and is counted among this
    /// process's own.
    pub(super) async fn through(
        controller: Arc<dyn Controller>,
        start: Start,
        clock: Arc<dyn Clock>,
        (talk, dispatch): (Arc<Talk>, Arc<dyn Dispatch>),
        prints: Prints,
        (launch, held): (Option<Launch>, Held),
    ) -> Result<Self, Failure> {
        let answering = Answering {
            talk: talk.clone(),
            dispatch,
        };
        // Until its number is noted: this process may be killed before it hears of that.
        let _starting = launch.is_some().then(noted::starts);
        let started = async {
            let mut opened = Opened {
                session: opens(controller).await?,
                kept: false,
            };
            let session = opened.session.clone();
            let callbacks = session.answers(Arc::new(answering)).await?;
            let mut said = json!({
                "target": start.target, "argv": start.argv, "fence": {}, "callbacks": callbacks,
            });
            if let Some(cwd) = start.cwd {
                said["cwd"] = json!(cwd);
            }
            if let Some(env) = start.env {
                said["env"] = Value::Object(env);
            }
            let said = session.call("flows.start", said).await?;
            let named = |name: &str| said[name].as_str().map(str::to_owned);
            let both = named("flow").zip(named("sub"));
            let (flow, sub) =
                both.ok_or_else(|| Failure::new("InternalError", "it was given no handle"))?;
            opened.kept = true;
            let there = There {
                session,
                flow,
                callbacks,
            };
            let pid = said["pid"].as_i64().and_then(|one| one.try_into().ok());
            Ok::<_, Failure>((there, sub, pid))
        };
        let (there, sub, pid) = tokio::select! {
            biased;
            started = started => started?,
            () = clock.sleep(STARTING) => {
                let why = format!("nothing answered within {} s", STARTING.as_secs());
                return Err(failure(ErrorKind::FlowRuntimeError, why));
            }
        };
        let (lost, own) = match &launch {
            Some(_) => (
                "as the coganchor controller was lost",
                pid.map(own::counts_there),
            ),
            None => ("as its machine was lost", None),
        };
        let (tells, went) = watch::channel(false);
        let heard = there.session.follow(&sub);
        tokio::spawn(followed(
            heard,
            (lost, own, launch.is_some()),
            talk.clone(),
            prints,
            tells,
        ));
        Ok(Self::there(there, went, talk, clock, (launch, held)))
    }
}
