//! A session with the controller: one connection at a time, and any number of calls at once.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use crate::wire::fault::code;
use crate::wire::peer::CallError;
use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::sync::mpsc;
use tokio::time::Instant;

use super::link::{Link, Told, closed};
use super::{Kind, carried, failure, starting};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::{Answers, ControllerSession};
use crate::session::lock;

/// How many connections one call is tried on, each having closed before it was sent.
const TRIES: usize = 3;

/// A session, which closes once it is dropped, whatever is still carried to its end.
pub struct Session(Arc<Shared>);

struct Shared {
    places: Places,
    kind: Kind,
    /// The least it is to speak.
    protocol: &'static str,
    state: Mutex<State>,
    connecting: tokio::sync::Mutex<()>,
}

#[derive(Default)]
struct State {
    ended: bool,
    link: Option<Arc<Link>>,
    /// How many connections it has had.
    connected: u64,
    /// The connection each callbacks handle opened here, and not closed, is of.
    callbacks: HashMap<String, u64>,
}

impl Session {
    pub fn new(places: Places, kind: Kind, protocol: &'static str) -> Self {
        Self(Arc::new(Shared {
            places,
            kind,
            protocol,
            state: Mutex::default(),
            connecting: tokio::sync::Mutex::new(()),
        }))
    }

    /// Connects it, where it is not connected.
    pub async fn connects(&self) -> Result<(), Failure> {
        self.0.connects().await.map(|_| ())
    }
}

impl Shared {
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
    async fn connects(&self) -> Result<Arc<Link>, Failure> {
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
        let hello = json!({ "protocol": self.protocol, "client": client });
        let said = link.peer.call("session.hello", hello);
        match tokio::time::timeout(starting::PATIENCE, said).await {
            Ok(Ok(_)) => Ok(true),
            Ok(Err(CallError::Refused(fault))) if fault.code == code::PROTOCOL_MISMATCH => {
                let data = fault.data.clone().unwrap_or_default();
                let places = self.places.clone();
                let mut why =
                    failure::unreachable(starting::another(&places, self.protocol, &data));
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
            let handle = params["callbacks"].as_str().map(str::to_owned);
            link.spells(&mut params)
                .and_then(|()| self.serves(&link, handle.as_deref()))
                .map_err(|handle| {
                    failure::lost(format!(
                        "{handle} ended with the session with the coganchor controller it was of."
                    ))
                })?;
            if method == "callbacks.close"
                && let Some(handle) = &handle
            {
                self.forgets(&link, handle);
            }
            // Its exit was told of before this is answered, but by a controller of an earlier
            // Humanize, which says nothing of it.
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

    /// Answers a callbacks handle that was opened here on a connection before this one. One
    /// that was not opened here may be another session's.
    fn serves(&self, link: &Link, callbacks: Option<&str>) -> Result<(), String> {
        let Some(handle) = callbacks else {
            return Ok(());
        };
        match lock(&self.state).callbacks.get(handle) {
            Some(of) if *of != link.number() => Err(handle.to_owned()),
            _ => Ok(()),
        }
    }

    fn forgets(&self, link: &Link, handle: &str) {
        lock(&self.state).callbacks.remove(handle);
        link.forgets(handle);
    }

    fn closes(&self) {
        let mut state = lock(&self.state);
        state.ended = true;
        let link = state.link.take();
        drop(state);
        if let Some(link) = link {
            link.peer.close();
        }
    }
}

/// A callbacks handle just opened, which is closed where nobody takes it.
struct Opened {
    session: Arc<Shared>,
    link: Arc<Link>,
    handle: String,
}

impl Opened {
    fn taken(mut self) -> String {
        std::mem::take(&mut self.handle)
    }
}

impl Drop for Opened {
    fn drop(&mut self) {
        if self.handle.is_empty() {
            return;
        }
        self.session.forgets(&self.link, &self.handle);
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let (link, params) = (self.link.clone(), json!({ "callbacks": self.handle }));
        runtime.spawn(async move { link.peer.call("callbacks.close", params).await });
    }
}

const WENT: &str = "The session with the coganchor controller ended.";

#[async_trait]
impl ControllerSession for Session {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        Ok(self.0.calls(method, params).await?.1)
    }

    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<Told> {
        let (to, told) = mpsc::unbounded_channel();
        let link = lock(&self.0.state).link.clone();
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
        let session = self.0.clone();
        let opens = carried(async move {
            let (link, said) = session.calls(METHOD, json!({})).await?;
            let Some(handle) = said["callbacks"].as_str().map(str::to_owned) else {
                return Err(failure::unreadable(METHOD));
            };
            if !link.answers(&handle, answering) {
                return Err(failure::lost(WENT));
            }
            let mut state = lock(&session.state);
            state.callbacks.insert(handle.clone(), link.number());
            drop(state);
            Ok(Opened {
                session,
                link,
                handle,
            })
        });
        opens.await.map(Opened::taken)
    }

    fn close(&self) {
        self.0.closes();
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        self.close();
    }
}
