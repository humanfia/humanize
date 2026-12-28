//! A machine or a worker there that goes silent, says too much, or hangs up.

use std::sync::Arc;
use std::time::Duration;

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::json;
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, Wire};
use super::controller::{Opens, Reaches};
use super::ending::until;
use super::far::afar;
use crate::seam::record::Ending;
use crate::seam::run::Outcome;
use crate::session::lock;

/// REQ-DAEMON-014: nothing a controller does not answer as a worker is started there holds a run
/// up that is stopped or forced, nor any run for more than two minutes.
#[tokio::test(flavor = "multi_thread")]
async fn a_start_there_that_hangs_gives_way() {
    for what in ["open", "answers", "flows.start"] {
        for how in ["stop", "force", "wait"] {
            let mut bench = Bench::new(json!({}));
            afar(&mut bench);
            let reaches = Reaches::of(&bench, None);
            let goes = CancellationToken::new();
            *lock(&reaches.stuck) = Some((what, goes.clone()));
            bench.controller = Some(Arc::new(Opens(reaches.clone())));
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.clone().run(bench.told.clone()));
            let waiting = format!("waiting {what}");
            until("it hangs", || !reaches.called(&waiting).is_empty()).await;
            match how {
                "stop" => running.stop(),
                "force" => running.force(),
                _ => {
                    bench.is_waited(120).await;
                    bench.passes(119).await;
                    assert!(!ran.is_finished());
                    bench.passes(2).await;
                }
            }
            let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
            let ran = ran.unwrap_or_else(|_| panic!("{what} holds up a {how}"));
            match ran.unwrap() {
                Ok(ran) => assert!(how != "wait" && ran == Outcome::Stopped),
                Err(why) => {
                    assert_eq!((how, why.code), ("wait", Some(502)), "{why}");
                    assert!(
                        why.message
                            .starts_with("remote flow_env worker launch failed: ")
                    );
                }
            }
            // A session that opens after all is closed too.
            goes.cancel();
            until("the session is closed", || {
                reaches.called("closed").len() == 1
            })
            .await;
            // One that was stopped is there as such, and one that never started is not.
            let ended: Vec<_> = lock(&bench.kept.made)
                .iter()
                .map(|one| one.ended())
                .collect();
            match how {
                "wait" => assert!(ended.is_empty()),
                _ => assert_eq!(ended, [Some(Ending::Stopped)]),
            }
        }
    }
}

/// What a worker there prints is told a line at a time, as it is but for one no line of a session
/// carries, and what it writes to its standard error is told to nobody.
#[tokio::test(flavor = "multi_thread")]
async fn a_printed_line_is_told_as_it_is_and_one_without_an_end_is_not_kept_whole() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let ran = bench.runs(|_| async move {
        let writes = |stream: u8, text: &str| {
            let data = STANDARD.encode(text);
            let said = json!({"sub": "s1", "stream": stream, "data": data});
            reaches.says("flows.output", said);
        };
        let says = |text: &str| writes(1, text);
        writes(2, "unsaid\n");
        says("\n  as it is\t \r\n");
        let long = "x".repeat(1_000_000);
        says(&long);
        says("\n");
        for _ in 0..34 {
            says(&long);
        }
        says("the end\nnext\nla");
        says("st");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let printed = bench.told.all().into_iter();
    let printed = printed.filter(|one| one.0 == "printed").map(|one| one.1);
    let mut printed: Vec<String> = printed.collect();
    printed.retain(|one| !["far up", "and"].contains(&one.as_str()));
    let long = "x".repeat(1_000_000);
    let too_long = "(a line too long to be shown)";
    let told = ["  as it is\t \r", &long, too_long, "next", "last"];
    let sizes: Vec<usize> = printed.iter().map(String::len).collect();
    assert!(printed == told, "{sizes:?}");
}

/// REQ-FLOW-016: a worker there that hangs up on the `worker.take` it waits for is taken for
/// dead, whether or not its process goes.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_there_that_hangs_up_is_taken_for_dead() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let ran = tokio::spawn(bench.loads().await.unwrap().run(bench.told.clone()));
    let cb = bench.launch.flow.at.join("cb");
    until("it is up", || cb.exists()).await;
    let said = std::fs::read_to_string(&cb).unwrap();
    let (token, socket) = said.split_once(':').unwrap();
    let wire = Wire::reaches(token, socket);
    let mut line = wire.connects(None).await;
    let take = json!({"protocol": "1", "wait": 60});
    let first = line.asks("1", "worker.take", take.clone()).await.unwrap();
    assert_eq!(first["calls"][0]["method"], "flow.params");
    let take = json!({"jsonrpc": "2.0", "id": "2", "method": "worker.take", "params": take});
    line.says(&take.to_string()).await.unwrap();
    tokio::time::sleep(Duration::from_millis(50)).await;
    drop(line);
    let ended = async {
        while !ran.is_finished() {
            bench.passes(11).await;
        }
        ran.await.unwrap().unwrap_err()
    };
    let why = tokio::time::timeout(Duration::from_secs(20), ended).await;
    let why = why.expect("it is given up");
    assert_eq!(
        why.message,
        "The worker of the flow closed its connection before the flow was over."
    );
}
