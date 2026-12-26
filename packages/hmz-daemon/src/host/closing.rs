//! What a runner waits for as it goes: its runs, their workers and their drivers, and for how long.

use std::time::Duration;

use tokio::time::{Instant, sleep};

use super::tests::{flow, held};
use crate::flow::Workers;
use crate::runner::lets_go;

const fn secs(many: u64) -> Duration {
    Duration::from_secs(many)
}

/// REQ-DAEMON-028: a run that ends only a while after its worker, as one that closes what it made
/// first, is waited for, though every driver is gone before.
#[tokio::test(start_paused = true)]
async fn a_run_that_ends_after_its_worker_and_every_driver_is_waited_for() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let workers = Workers::default();
    let worker = workers.hold().unwrap();
    let began = Instant::now();
    tokio::spawn(async move {
        sleep(secs(20)).await;
        drop(worker);
        sleep(secs(3)).await;
        one.ends.notify_one();
    });
    lets_go(&held.host, &workers, sleep(secs(1))).await;
    assert_eq!(began.elapsed().as_secs(), 23);
}

/// REQ-DAEMON-026: a chat, which has no worker, that waits for a driver that hangs has the driver
/// ended meanwhile, in time for the runner to go by itself.
#[tokio::test(start_paused = true)]
async fn a_chat_that_waits_for_a_driver_that_hangs_holds_nothing_up() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let began = Instant::now();
    let drivers = async {
        assert_eq!(began.elapsed().as_secs(), 15);
        sleep(secs(20)).await;
        one.ends.notify_one();
    };
    lets_go(&held.host, &Workers::default(), drivers).await;
    assert_eq!(began.elapsed().as_secs(), 35);
}

/// REQ-DAEMON-026, REQ-DAEMON-028: a run that never ends is given up in time for the runner to go
/// by itself, however often it was told to close; and it has a while to say how it ended, however
/// late its worker went.
#[tokio::test(start_paused = true)]
async fn a_run_that_never_ends_is_given_up_in_time() {
    for (late, over) in [(0, 35), (20, 35), (34, 39), (60, 65)] {
        let held = held("", [flow("attempt-1", false)]);
        let (client, _) = held.attach(None);
        held.starts(&client, "attempt-1").await;
        let workers = Workers::default();
        let worker = workers.hold().unwrap();
        let began = Instant::now();
        tokio::spawn(async move {
            sleep(secs(late)).await;
            drop(worker);
        });
        held.host.close().await;
        lets_go(&held.host, &workers, sleep(secs(1))).await;
        assert_eq!(began.elapsed().as_secs(), over, "{late}");
    }
}
