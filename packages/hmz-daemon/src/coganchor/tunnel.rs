//! A TCP connection made from another machine.

use std::sync::Arc;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio::sync::{Mutex, mpsc};

use super::link::Told;
use super::{CHUNK, failure};
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;

/// A connection, whose sending half is ended by dropping it, and all of it by its anchor's
/// closing. What arrives is kept until it is read, however much.
pub struct Tunnel {
    session: Arc<dyn ControllerSession>,
    id: String,
    arrived: Mutex<Arrived>,
    sending: Mutex<()>,
}

struct Arrived {
    told: mpsc::UnboundedReceiver<Told>,
    ended: bool,
}

impl Tunnel {
    pub(super) fn opened(
        session: Arc<dyn ControllerSession>,
        said: Value,
    ) -> Result<Self, Failure> {
        let id = said["tunnel"].as_str();
        let id = id.ok_or_else(|| failure::unreadable("tunnel.open"))?;
        let arrived = Arrived {
            told: session.follow(id),
            ended: false,
        };
        Ok(Self {
            id: id.to_owned(),
            session,
            arrived: Mutex::new(arrived),
            sending: Mutex::new(()),
        })
    }

    /// Sends bytes, all of them before what another caller sends after.
    pub async fn send(&self, data: &[u8]) -> Result<(), Failure> {
        let _sending = self.sending.lock().await;
        for some in data.chunks(CHUNK) {
            let params = json!({ "tunnel": self.id, "data": STANDARD.encode(some) });
            self.session.call("tunnel.send", params).await?;
        }
        Ok(())
    }

    /// Ends what is sent. What the far end sends still arrives.
    pub async fn finish(&self) -> Result<(), Failure> {
        let _sending = self.sending.lock().await;
        self.session.call("tunnel.send", self.ending()).await?;
        Ok(())
    }

    fn ending(&self) -> Value {
        json!({ "tunnel": self.id, "data": "", "eof": true })
    }

    /// What arrived next, or None once the far end has ended what it sends.
    pub async fn receive(&self) -> Result<Option<Vec<u8>>, Failure> {
        let mut arrived = self.arrived.lock().await;
        while !arrived.ended {
            let Some((_, said)) = arrived.told.recv().await.filter(|one| one.0 != "closed") else {
                let why = format!("The connection {} ended with its session.", self.id);
                return Err(failure::lost(why));
            };
            arrived.ended = said["eof"] == true;
            let data = STANDARD.decode(said["data"].as_str().unwrap_or_default());
            let data = data.map_err(|_| failure::unreadable("tunnel.data"))?;
            if !data.is_empty() {
                return Ok(Some(data));
            }
        }
        Ok(None)
    }
}

impl Drop for Tunnel {
    fn drop(&mut self) {
        if let Ok(runtime) = tokio::runtime::Handle::try_current() {
            let (session, params) = (self.session.clone(), self.ending());
            runtime.spawn(async move { session.call("tunnel.send", params).await });
        }
    }
}
