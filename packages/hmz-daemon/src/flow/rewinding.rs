//! A flow's rewind of an environment, beside the turns that other epics and chats have open.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;

use super::failing::failure;
use crate::desk::worked_by;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::run::{Others, Told};

/// How long one given up is waited for, which writes until it is dead.
const DYING: Duration = Duration::from_secs(120);

/// A rewind going, until this is dropped: once it is dead, others may begin their turns.
struct Going {
    driver: Arc<dyn EnvDriver>,
    others: Option<Others>,
}

impl Drop for Going {
    fn drop(&mut self) {
        let Some(others) = self.others.take() else {
            return;
        };
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let driver = self.driver.clone();
        // Whatever is asked next waits for it.
        runtime.spawn(async move {
            let _ = tokio::time::timeout(DYING, driver.stat(".")).await;
            drop(others);
        });
    }
}

/// Rewinds an environment, or refuses it where a session of another epic or chat works there.
pub(super) async fn rewinds(
    told: Option<&Arc<dyn Told>>,
    driver: &Arc<dyn EnvDriver>,
    to: &str,
) -> Result<(), Failure> {
    let refused = |why: Failure| failure(ErrorKind::RewindError, why.message);
    let others = match told {
        Some(told) => told.rewinds(&driver.placement()).await.map_err(refused)?,
        None => Others::default(),
    };
    let here = worked_by(&**driver, &others.working).await;
    if let Some(one) = here.map_err(refused)? {
        let who = if one.of.is_empty() {
            "another epic or chat"
        } else {
            &one.of
        };
        return Err(refused(Failure::new(
            "",
            format!(
                "{who} is working in {}: its {} has a turn open, so nothing is rewound",
                driver.workdir(),
                one.role
            ),
        )));
    }
    let mut going = Going {
        driver: driver.clone(),
        others: Some(others),
    };
    driver.rewind(to, true).await?;
    going.others = None;
    Ok(())
}
