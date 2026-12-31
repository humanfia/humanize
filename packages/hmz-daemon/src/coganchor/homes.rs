//! A virtual home of a CLI, kept from one turn started in it to the next.

use std::sync::Arc;

use serde_json::json;

use super::{carried, failure};
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;

/// How a call is refused as a turn still runs in the home.
const RUNS: i64 = 409;
/// How it is refused as there is no such home.
const NONE: i64 = 404;

/// A home open. What is changed in it goes back to the user's as it is closed; dropped, it is
/// closed as well, and nobody hears of a failure.
pub struct Home {
    session: Arc<dyn ControllerSession>,
    handle: String,
    /// The directory of this machine that the `at` of a turn's home names.
    pub at: String,
    open: bool,
}

impl Home {
    pub async fn open(session: &Arc<dyn ControllerSession>) -> Result<Self, Failure> {
        const METHOD: &str = "homes.open";
        let session = session.clone();
        carried(async move {
            let said = session.call(METHOD, json!({})).await?;
            let text = |name: &str| said[name].as_str().map(str::to_owned);
            let (Some(handle), Some(at)) = (text("home"), text("at")) else {
                return Err(failure::unreadable(METHOD));
            };
            Ok(Self {
                session,
                handle,
                at,
                open: true,
            })
        })
        .await
    }

    /// Has it written back and removed. One that went with its session, or was closed, is.
    pub async fn close(&mut self) -> Result<(), Failure> {
        if !self.open {
            return Ok(());
        }
        let params = json!({ "home": self.handle });
        match self.session.call("homes.close", params).await {
            Err(why) if why.code != Some(NONE) && !failure::is_gone(&why) => return Err(why),
            // The controller closes those of a session that ends itself.
            _ => self.open = false,
        }
        Ok(())
    }

    /// Whether it was not closed as a turn still runs there, by what the controller knows.
    pub fn is_used(why: &Failure) -> bool {
        why.code == Some(RUNS)
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        let runtime = tokio::runtime::Handle::try_current();
        if let (true, Ok(runtime)) = (self.open, runtime) {
            let (session, params) = (self.session.clone(), json!({ "home": self.handle }));
            runtime.spawn(async move { session.call("homes.close", params).await });
        }
    }
}
