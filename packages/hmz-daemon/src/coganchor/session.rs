//! A session with the controller: one connection at a time, and any number of calls at once.

use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use hmz_wire::fault::code;
use hmz_wire::peer::CallError;
use serde_json::{Value, json};
use tokio::sync::mpsc;
use tokio::time::Instant;

use super::link::{Link, Told, closed};
use super::{Kind, PROTOCOL, failure, starting};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::{Answers, ControllerSession};
use crate::session::lock;

/// How many connections one call is tried on, each having closed before it was sent.
const TRIES: usize = 3;

pub struct Session {
    places: Places,
    kind: Kind,
    state: Mutex<State>,
    connecting: tokio::sync::Mutex<()>,
}

#[derive(Default)]
struct State {
    ended: bool,
    link: Option<Arc<Link>>,
    /// How many connections it has had.
    connected: u64,
}

impl Session {
    pub fn new(places: Places, kind: Kind) -> Self {
        Self {
            places,
            kind,
            state: Mutex::default(),
            connecting: tokio::sync::Mutex::new(()),
        }
    }

    /// The connection open now, or None where one is to be made.
    fn live(&self) -> Result<Option<Arc<Link>>, Failure> {
        let state = lock(&self.state);
        if state.ended {
            let why = "This session with the coganchor controller was closed.";
            return Err(failure::lost(why));
        }
        let link = state.link.as_ref();
        Ok(link.filter(|one| !one.peer.is_closed()).cloned())
    }

    /// The connection open now, made where there is none.
    pub async fn connects(&self) -> Result<Arc<Link>, Failure> {
        if let Some(link) = self.live()? {
            return Ok(link);
        }
        let _connecting = self.connecting.lock().await;
        if let Some(link) = self.live()? {
            return Ok(link);
        }
        let until = Instant::now() + starting::PATIENCE;
        let link = loop {
            let stream = starting::reached(&self.places).await?;
            let link = Link::new(stream, lock(&self.state).connected);
            // One that went before it answered was ending already, and is waited out.
            if self.greets(&link).await? {
                break Arc::new(link);
            }
            if Instant::now() > until {
                return Err(failure::lost(WENT));
            }
            tokio::time::sleep(starting::AGAIN).await;
        };
        let mut state = lock(&self.state);
        if !state.ended {
            state.connected += 1;
            state.link = Some(link.clone());
        }
        drop(state);
        self.live()?.ok_or_else(|| failure::lost(WENT))
    }

    /// Says hello, and answers whether it was answered: refused, or in no time, it fails.
    async fn greets(&self, link: &Link) -> Result<bool, Failure> {
        let client = json!({ "name": "hmz", "kind": self.kind.as_str() });
        let hello = json!({ "protocol": PROTOCOL, "client": client });
        let said = link.peer.call("session.hello", hello);
        match tokio::time::timeout(starting::PATIENCE, said).await {
            Ok(Ok(_)) => Ok(true),
            Ok(Err(CallError::Refused(fault))) if fault.code == code::PROTOCOL_MISMATCH => {
                let data = fault.data.clone().unwrap_or_default();
                let places = self.places.clone();
                let mut why = failure::unreachable(starting::another(&places, &data));
                why.code = Some(fault.code);
                why.fields = Box::new(data.as_object().cloned().unwrap_or_default());
                Err(why)
            }
            Ok(Err(CallError::Refused(fault))) => Err(failure::refused(fault)),
            Ok(Err(_)) => Ok(false),
            Err(_) => Err(failure::unreachable(
                "The coganchor controller did not answer in time.",
            )),
        }
    }

    /// Makes a call, and answers the connection that carried it out too. It is sent again only
    /// where the connection had closed before it was sent.
    async fn calls(&self, method: &str, params: Value) -> Result<(Arc<Link>, Value), Failure> {
        for _ in 0..TRIES {
            let link = self.connects().await?;
            let mut params = params.clone();
            link.spells(&mut params).map_err(|handle| {
                failure::lost(format!(
                    "{handle} ended with the session with the coganchor controller it was of."
                ))
            })?;
            if method == "callbacks.close"
                && let Some(handle) = params["callbacks"].as_str()
            {
                link.forgets(handle);
            }
            // Nothing more is told of a worker stopped, nor of one that was not there to stop.
            let stopping = params["flow"].as_str().filter(|_| method == "flows.stop");
            let stopping = stopping.map(str::to_owned);
            let ends = || stopping.iter().for_each(|handle| link.ends(handle));
            match link.peer.call(method, params).await {
                Ok(mut said) => {
                    link.answered(&mut said);
                    ends();
                    return Ok((link, said));
                }
                Err(CallError::Refused(fault)) => {
                    if fault.code == code::NOT_FOUND {
                        ends();
                    }
                    return Err(failure::refused(fault));
                }
                Err(CallError::Closed) => return Err(failure::lost(WENT)),
                Err(CallError::Unsent) => {}
            }
        }
        Err(failure::lost(WENT))
    }
}

const WENT: &str = "The session with the coganchor controller ended.";

#[async_trait]
impl ControllerSession for Session {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        Ok(self.calls(method, params).await?.1)
    }

    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<Told> {
        let (to, told) = mpsc::unbounded_channel();
        let link = lock(&self.state).link.clone();
        match link.filter(|one| one.holds(id)) {
            Some(link) => link.follow(id, to),
            None => {
                let _ = to.send(closed());
            }
        }
        told
    }

    async fn answers(&self, answering: Arc<dyn Answers>) -> Result<String, Failure> {
        const METHOD: &str = "callbacks.open";
        let (link, said) = self.calls(METHOD, json!({})).await?;
        let Some(handle) = said["callbacks"].as_str() else {
            return Err(failure::unreadable(METHOD));
        };
        match link.answers(handle, answering) {
            true => Ok(handle.to_owned()),
            false => Err(failure::lost(WENT)),
        }
    }

    fn close(&self) {
        let mut state = lock(&self.state);
        state.ended = true;
        let link = state.link.take();
        drop(state);
        if let Some(link) = link {
            link.peer.close();
        }
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        self.close();
    }
}
