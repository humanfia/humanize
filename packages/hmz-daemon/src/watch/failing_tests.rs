use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};

use crate::wire::harness::{DriverInfo, TallyEntry, TraceSession, TracesCollectParams};
use async_trait::async_trait;

use super::tests::{Rows, appends, row, seen};
use super::*;
use crate::seam::Failure;
use crate::watch::bill::Unpriced;

/// The logs of `Rows`, by a driver that fails now and then.
#[derive(Default)]
struct Failing {
    /// How often it was asked what it is.
    asked: AtomicUsize,
    /// How often more it does not say what it is.
    silent: AtomicUsize,
    /// How many more parts of a log it reads before it fails.
    reads: AtomicUsize,
    /// How many it fails on then.
    fails: AtomicUsize,
}

/// Takes one off a count, and answers whether there was one.
fn takes(from: &AtomicUsize) -> bool {
    let held = from.load(Ordering::Relaxed);
    from.store(held.saturating_sub(1), Ordering::Relaxed);
    held > 0
}

#[async_trait]
impl Logs for Failing {
    fn harnesses(&self) -> Vec<String> {
        Rows.harnesses()
    }
    async fn info(&self, harness: &str) -> Option<DriverInfo> {
        self.asked.fetch_add(1, Ordering::Relaxed);
        if takes(&self.silent) {
            return None;
        }
        Rows.info(harness).await
    }
    async fn collect(
        &self,
        harness: &str,
        asked: &TracesCollectParams,
    ) -> Result<Vec<TraceSession>, Failure> {
        Rows.collect(harness, asked).await
    }
    async fn tally(
        &self,
        harness: &str,
        rows: Vec<Map<String, Value>>,
    ) -> Result<Vec<TallyEntry>, Failure> {
        if !takes(&self.reads) && takes(&self.fails) {
            return Err(Failure::new("HarnessDropped", "it went"));
        }
        Rows.tally(harness, rows).await
    }
}

/// How many tokens a run is said to have spent.
fn spent(following: &Following) -> u64 {
    let figures = following.figures(1.0).unwrap();
    figures["spending"][0]["tokens"].as_u64().unwrap_or(0)
}

/// A run with one session, whose log is `s1.jsonl` under `kept`.
fn counting(kept: &Path) -> (Following, Tally, Counting) {
    let following = Following::new(Arc::new(Rows), Arc::new(Unpriced));
    let (tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
    lock(&counting.sessions).push(seen("all", "s1", kept));
    (following, tally, counting)
}

/// A row its driver fails on is passed over after a while, and what follows it is counted.
#[tokio::test]
async fn a_row_that_cannot_be_read_does_not_hold_up_the_rest() {
    let kept = tempfile::tempdir().unwrap();
    let log = kept.path().join("s1.jsonl");
    let (following, mut tally, counting) = counting(kept.path());
    appends(&log, &[row("r1", 7), json!({"odd": true}), row("r2", 5)]);
    for so_far in [0, 0, 0, 12, 12] {
        tally.reads(&Rows, &counting.bill, || 1.0).await;
        assert_eq!(spent(&following), so_far);
    }
    // One that fails on everything has read nothing: all of it is counted once it is back.
    appends(&log, &[row("r3", 1), row("r4", 2)]);
    let broken = Failing::default();
    broken.fails.store(usize::MAX, Ordering::Relaxed);
    for _ in 0..6 {
        tally.reads(&broken, &counting.bill, || 1.0).await;
    }
    assert_eq!(spent(&following), 12);
    broken.fails.store(0, Ordering::Relaxed);
    tally.reads(&broken, &counting.bill, || 1.0).await;
    assert_eq!(spent(&following), 15);
}

/// A log of many parts is read whole at one look; where its driver fails on one of them, those
/// before it are counted, and the next look goes on from it.
#[tokio::test]
async fn a_log_of_many_parts_is_counted_once() {
    let kept = tempfile::tempdir().unwrap();
    let log = kept.path().join("s1.jsonl");
    let (following, mut tally, counting) = counting(kept.path());
    // A part is one row at least.
    tally.at_once = 1;
    let failing = Failing::default();
    failing.reads.store(1, Ordering::Relaxed);
    failing.fails.store(1, Ordering::Relaxed);
    // Of no request, so that a row counted twice is seen.
    let plain = |output: u64| {
        let mut one = row("", output);
        one["request"] = Value::Null;
        one
    };
    appends(&log, &[plain(1), plain(10), plain(100)]);
    for so_far in [1, 111, 111] {
        tally.reads(&failing, &counting.bill, || 1.0).await;
        assert_eq!(spent(&following), so_far);
    }
    // Asked of row by row, one it never reads is passed over among parts as well.
    appends(&log, &[plain(1000), json!({"odd": true}), plain(10_000)]);
    for so_far in [1111, 1111, 1111, 11_111, 11_111] {
        tally.reads(&Rows, &counting.bill, || 1.0).await;
        assert_eq!(spent(&following), so_far);
    }
}

/// What a run is said to have spent that ends once its driver was asked `after` times.
async fn once_ended(failing: Failing, after: usize, rows: &[Value]) -> u64 {
    let kept = tempfile::tempdir().unwrap();
    appends(&kept.path().join("s1.jsonl"), rows);
    let failing = Arc::new(failing);
    let following = Following::new(failing.clone(), Arc::new(Unpriced));
    let began = mono();
    following.told(&json!({"type": "started", "run": 1, "began": began}));
    following.told(&json!({
        "type": "opened", "run": 1, "key": "ada/1", "agent": "ada", "cli": "all", "model": "big",
        "counts": ["output"], "person": false, "kept": kept.path(), "wall": 0.0,
    }));
    following.told(&json!({
        "type": "event", "run": 1, "agent": "ada", "session": "ada/1", "ident": "s1",
        "kind": "begins", "text": "", "whose": "", "tokens": {}, "spent": {}, "mono": began,
    }));
    let within = Duration::from_secs(20);
    let asked = async {
        while failing.asked.load(Ordering::Relaxed) < after {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    tokio::time::timeout(within, asked).await.unwrap();
    following.told(&json!({"type": "ended", "run": 1, "mono": mono()}));
    let counted = async {
        while spent(&following) == 0 {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    let _ = tokio::time::timeout(within, counted).await;
    spent(&following)
}

/// A run that ends soon after its driver failed still has what its logs say counted: there is no
/// look after the last one.
#[tokio::test]
async fn the_last_look_is_had_though_a_driver_fails() {
    let silent = Failing::default();
    silent.silent.store(1, Ordering::Relaxed);
    let dropped = Failing::default();
    dropped.fails.store(1, Ordering::Relaxed);
    let one = [row("r1", 7)];
    let odd = [row("r1", 7), json!({"odd": true}), row("r2", 5)];
    let (silent, dropped, odd) = tokio::join!(
        once_ended(silent, 1, &one),
        once_ended(dropped, 0, &one),
        once_ended(Failing::default(), 0, &odd),
    );
    assert_eq!((silent, dropped, odd), (7, 7, 12));
}
