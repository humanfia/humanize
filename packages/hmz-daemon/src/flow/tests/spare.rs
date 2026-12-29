//! A worker started before anybody asks anything of one, by a clock that a test moves.

use std::sync::Arc;
use std::time::Duration;

use serde_json::json;

use super::bench::{Bench, STANDS, Wire};
use super::declares::gone;
use super::ending::until;
use crate::flow::Workers;
use crate::flow::worker::Launch;
use crate::plugins::Python;

/// What the worker of a bench is started with, as Humanize's own.
fn launch(bench: &Bench) -> Launch {
    let site = bench.home.path().join("site");
    let flows = site.join("hmz/flows");
    std::fs::create_dir_all(&flows).unwrap();
    std::fs::write(flows.join("worker.py"), "").unwrap();
    Launch {
        program: "/bin/sh".into(),
        args: ["-c", STANDS].map(str::to_owned).into(),
        cwd: Some(bench.launch.flow.at.clone()),
        ours: Some(Python {
            program: "/bin/sh".into(),
            flows,
            path: vec![site],
            harnessdrivers: "/nowhere".into(),
            envdrivers: "/nowhere".into(),
            version: String::new(),
            implementation: String::new(),
            platform: String::new(),
        }),
    }
}

fn starts(bench: &Bench, launch: Launch) {
    let clock = bench.clock.clone();
    bench.workers.starts_ahead(launch, &bench.places(), clock);
}

async fn is_up(bench: &Bench) {
    let at = bench.launch.flow.at.join("pid");
    until("one is started", || at.exists()).await;
}

/// REQ-DAEMON-073 (Nobody asks): it is told to stop once it was there for 60 seconds, and not
/// before; and it is none that this process stays for.
#[tokio::test(flavor = "multi_thread")]
async fn req_daemon_073_one_nobody_asks_is_told_to_stop() {
    let bench = Bench::new(json!({}));
    let wire = Wire::default();
    let ours = launch(&bench);
    starts(&bench, ours.clone());
    is_up(&bench).await;
    let at = bench.launch.flow.at.clone();
    let served = tokio::spawn(async move { wire.serves(&at).await });
    bench.is_waited(60).await;
    bench.passes(59).await;
    tokio::time::sleep(Duration::from_millis(200)).await;
    assert!(bench.is_up() && !served.is_finished());
    assert!(bench.workers.gone().is_some());
    bench.passes(2).await;
    // The double goes so once it is answered `stop`.
    let served = tokio::time::timeout(Duration::from_secs(20), served).await;
    served.expect("it is told to stop").unwrap();
    gone(&bench).await;
    // It is not there any more for whoever asks.
    assert!(bench.workers.takes_ahead(&ours).await.is_none());
}

/// REQ-DAEMON-073: the workers of a process are over once this one is gone too, which is ended at
/// once where it asked for no call yet; and none is started after.
#[tokio::test(flavor = "multi_thread")]
async fn req_daemon_073_none_is_left_as_its_process_goes() {
    let bench = Bench::new(json!({}));
    starts(&bench, launch(&bench));
    is_up(&bench).await;
    // No clock moves for it: it is given no time.
    let ends = tokio::time::timeout(Duration::from_secs(20), bench.workers.end()).await;
    ends.expect("it is waited for no longer");
    assert!(!bench.is_up());

    let pid = bench.launch.flow.at.join("pid");
    std::fs::remove_file(&pid).unwrap();
    starts(&bench, launch(&bench));
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(!pid.exists());
}

/// REQ-DAEMON-072: it is taken once, and by nobody who would start another one.
#[tokio::test(flavor = "multi_thread")]
async fn req_daemon_072_one_is_taken_for_just_what_it_was_started_with() {
    let bench = Bench::new(json!({}));
    let workers: &Arc<Workers> = &bench.workers;
    let ours = launch(&bench);
    starts(&bench, ours.clone());
    is_up(&bench).await;
    let mut others = [(); 3].map(|()| ours.clone());
    others[0].args.push("--more".to_owned());
    others[1].cwd = Some(bench.launch.workspace.clone());
    others[2].program = "/bin/cat".into();
    for other in &others {
        assert!(workers.takes_ahead(other).await.is_none());
    }
    assert!(bench.is_up(), "it waits for whoever starts the same");
    let kept = workers.takes_ahead(&ours).await;
    let kept = kept.expect("it is there");
    assert!(workers.takes_ahead(&ours).await.is_none());
    kept.worker.ends(true).await;
    gone(&bench).await;
}
