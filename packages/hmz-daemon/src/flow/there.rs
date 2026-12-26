//! What a controller holds of a worker on another machine: the session it is held in, and what is
//! told of it from there.

use std::io::Write as _;
use std::sync::Arc;

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use hmz_wire::flow::ErrorKind;
use serde_json::{Value, json};
use tokio::io::AsyncWriteExt;
use tokio::sync::{mpsc, oneshot, watch};

use super::failing::failure;
use super::talk::Talk;
use super::worker::{DRAINING, Prints, ended, passes};
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};

/// One worker there, by the session of the controller it is held in.
pub struct There {
    pub session: Arc<dyn ControllerSession>,
    pub flow: String,
    pub callbacks: String,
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

/// A session with the controller, closed with all it started unless it is kept.
pub struct Opened {
    pub session: Arc<dyn ControllerSession>,
    pub kept: bool,
}

impl Drop for Opened {
    fn drop(&mut self) {
        if !self.kept {
            self.session.close();
        }
    }
}

/// Opens a session: closed where it opens once nobody waits for it any more.
pub async fn opens(controller: Arc<dyn Controller>) -> Result<Arc<dyn ControllerSession>, Failure> {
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
pub async fn followed(
    mut heard: tokio::sync::mpsc::UnboundedReceiver<(String, Value)>,
    talk: Arc<Talk>,
    prints: Prints,
    tells: watch::Sender<bool>,
) {
    // Read as what a worker here prints is.
    let (mut printing, from) = tokio::io::duplex(1 << 16);
    let printed = tokio::spawn(passes(Some(from), prints, mpsc::unbounded_channel().1));
    let mut ends = true;
    let mut how = "as its machine was lost".to_owned();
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
                if let Some(last) = data.last() {
                    ends = *last == b'\n';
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
    if !ends {
        let _ = printing.write_all(b"\n").await;
    }
    drop(printing);
    let _ = tokio::time::timeout(DRAINING, printed).await;
    talk.gone(Failure::new("FlowRuntimeError", ended(&how)));
    let _ = tells.send(true);
}
