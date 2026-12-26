//! Models, prices and releases, as they are published and as they are kept.

pub mod figures;
pub mod listing;
pub mod loose;
pub mod models;
mod multiples;
pub mod prices;
pub mod published;
pub mod releases;
mod source;
pub mod spelling;
#[cfg(test)]
pub(crate) mod testing;

use std::sync::Arc;
use std::time::Duration;

use crate::api::DaemonApp;
use crate::seam::reach::Clock as _;

pub use listing::{Listing, Price, Reckoning};
pub use prices::PriceList;
pub use releases::Releases;

/// How old what is kept may get before it is asked for again.
pub const STALE: Duration = Duration::from_secs(24 * 3600);

/// Learns the newest release as the daemon starts, and once a day after.
pub fn begins(app: &Arc<DaemonApp>) {
    let releases = app.part::<Releases>();
    tokio::spawn(async move {
        loop {
            releases.refresh().await;
            crate::seam::reach::SystemClock.sleep(STALE).await;
        }
    });
}

/// Whether a file was written within the day.
fn fresh(at: &std::path::Path, now: std::time::SystemTime) -> bool {
    let written = std::fs::metadata(at).and_then(|one| one.modified());
    // One written after `now` is new too, as a clock set back leaves it.
    written.is_ok_and(|at| now.duration_since(at).is_ok_and(|age| age < STALE) || at > now)
}
