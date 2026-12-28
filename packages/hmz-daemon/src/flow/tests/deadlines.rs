//! What a worker hears of a deadline, and when.

use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::Notify;

use super::bench::{Bench, Wire, agent, runs_out};
use super::calls::{begins, limit};
use super::steps::{Moment, Stepped, Steps, Then};
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::Budget;
use crate::session::lock;

/// REQ-FLOW-029: the answer of the turn a graceful deadline waited for is on its way to the
/// worker before the deadline is told.
#[tokio::test(flavor = "multi_thread")]
async fn a_graceful_deadline_is_told_after_the_answer_it_waited_for() {
    const ROUNDS: usize = 200;
    let steers = json!({"capabilities": ["SteeringAgentMixin"]});
    let bench = Bench::with(
        json!({"agents": [agent("worker", steers.clone())]}),
        FakeAgent::serving("Fake1", &["steering"], vec![Takes::Waits; ROUNDS]),
    );
    let spec = bench.launch.spec.clone();
    let (agents, clock) = (bench.agent.clone(), bench.clock.clone());
    // The connection each turn is asked for over, and what had come of it by the time its
    // call's deadline was told.
    let turning: Arc<Mutex<Option<UnixStream>>> = Arc::default();
    let heard: Arc<Mutex<Vec<String>>> = Arc::default();
    let (asked_over, hears) = (turning.clone(), heard.clone());
    let wire = Wire::default().answers("call.expire", move |_| {
        let mut said = [0; 4096];
        let mut line = lock(&asked_over);
        let read = line.as_mut().unwrap().read(&mut said).unwrap_or(0);
        lock(&hears).push(String::from_utf8_lossy(&said[..read]).into_owned());
        Ok(json!({}))
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        for round in 0..ROUNDS {
            let flow = json!({"agents": [agent("a", steers.clone())]});
            let given = json!({"agents": {"a": worker}, "budget": {"duration": 60.0}});
            let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
            let agent = &sub["agents"]["a"]["agent"];
            let session = wire.opens(agent).await?;
            let turn = json!({
                "jsonrpc": "2.0", "id": format!("turn-{round}"), "method": "agent.run",
                "params": {
                    "agent": agent, "session": session, "prompt": "p",
                    "default_env": sub["default_env"]["env"],
                },
            });
            let mut line = UnixStream::connect(wire.socket()).unwrap();
            line.write_all(format!("{}\n{turn}\n", wire.hello()).as_bytes())
                .unwrap();
            line.set_nonblocking(true).unwrap();
            *lock(&turning) = Some(line);
            while agents.asked().len() <= round {
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
            runs_out(&clock, 60).await;
            let word = json!({
                "agent": agent, "session": session, "prompt": "enough", "queued": false,
            });
            wire.call("agent.steer", word).await?;
            while lock(&heard).len() <= round {
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
            let said = lock(&heard)[round].clone();
            assert!(said.contains("enough"), "round {round}: {said:?}");
            wire.ends(&sub, false).await?;
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// Sends a text as a blob, and answers what stands for it.
async fn sends(wire: &Wire, text: &str) -> Value {
    let sha256 = hex::encode(Sha256::digest(text));
    let made = json!({"size": text.len(), "sha256": sha256});
    let blob = wire.call("blob.create", made).await.unwrap()["id"].clone();
    for (at, some) in text.as_bytes().chunks(45_056).enumerate() {
        let piece = json!({"blob": blob, "offset": at * 45_056, "data": STANDARD.encode(some)});
        wire.call("blob.write", piece).await.unwrap();
    }
    json!({"$blob": {"id": blob, "size": text.len(), "sha256": sha256}})
}

/// The text of an answer that names a blob, and the blob.
async fn fetches(wire: &Wire, answer: &Value) -> (String, Value) {
    let (blob, size) = (
        &answer["text"]["$blob"]["id"],
        &answer["text"]["$blob"]["size"],
    );
    let mut whole = Vec::new();
    while (whole.len() as u64) < size.as_u64().unwrap() {
        let piece = json!({"blob": blob, "offset": whole.len(), "length": 45_056});
        let piece = wire.call("blob.read", piece).await.unwrap();
        whole.extend(STANDARD.decode(piece["data"].as_str().unwrap()).unwrap());
    }
    (String::from_utf8(whole).unwrap(), blob.clone())
}

/// REQ-FLOW-029, REQ-FLOW-018: a worker that cancels a call as its deadline is told has by then
/// read all of an answer too long for a line.
#[tokio::test(flavor = "multi_thread")]
async fn a_long_answer_is_read_before_its_deadline_cancels_the_call() {
    const ROUNDS: usize = 30;
    let steers = json!({"capabilities": ["SteeringAgentMixin"]});
    let bench = Bench::with(
        json!({"agents": [agent("worker", steers.clone())]}),
        FakeAgent::serving("Fake1", &["steering"], vec![Takes::Waits; ROUNDS]),
    );
    let spec = bench.launch.spec.clone();
    let (agents, clock) = (bench.agent.clone(), bench.clock.clone());
    let expired = Arc::new(Notify::new());
    let expires = expired.clone();
    let wire = Wire::default().answers("call.expire", move |_| {
        expires.notify_one();
        Ok(json!({}))
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let long = "long ".repeat(40_000);
        for round in 0..ROUNDS {
            let flow = json!({"agents": [agent("a", steers.clone())]});
            let given = json!({"agents": {"a": worker}, "budget": {"duration": 60.0}});
            let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
            let agent = &sub["agents"]["a"]["agent"];
            let session = wire.opens(agent).await?;
            let word = json!({
                "agent": agent, "session": session, "prompt": sends(&wire, &long).await,
                "queued": false,
            });
            let turn = async {
                let answer = wire
                    .turns(&sub, (agent, &session), json!(null))
                    .await
                    .unwrap();
                fetches(&wire, &answer).await
            };
            let ends = async {
                while agents.asked().len() <= round {
                    tokio::time::sleep(Duration::from_millis(1)).await;
                }
                runs_out(&clock, 60).await;
                wire.call("agent.steer", word).await.unwrap();
            };
            let read = tokio::select! {
                biased;
                () = expired.notified() => None,
                read = async { tokio::join!(turn, ends).0 } => Some(read),
            };
            let (text, blob) = read.unwrap_or_else(|| panic!("round {round}: the answer is lost"));
            assert!(text == long);
            wire.call("blob.close", json!({"blob": blob})).await?;
            expired.notified().await;
            wire.ends(&sub, false).await?;
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-029: a duration is of the time that has passed, whatever the time of day is set to:
/// over a machine that slept, a clock put right, and the end of summer time.
#[tokio::test(flavor = "multi_thread")]
async fn a_duration_passes_by_no_time_of_day() {
    let bench = Bench::new(json!({}));
    let spec = bench.launch.spec.clone();
    let clock = bench.clock.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let within = json!({"budget": {"duration": 7200.0}});
        let sub = wire
            .call("call.begin", begins(&top, json!({}), within))
            .await?;
        tokio::time::sleep(Duration::from_millis(100)).await;
        for wall in [365 * 86400, 0, 3600] {
            clock.sets(std::time::UNIX_EPOCH + Duration::from_secs(wall));
            clock.passes(Duration::from_secs(2000));
            tokio::time::sleep(Duration::from_millis(50)).await;
            assert!(wire.taken("call.expire").is_empty(), "{wall}");
        }
        clock.passes(Duration::from_secs(1200));
        let said = wire.takes("call.expire").await;
        assert_eq!(said["call"], sub["call"]);
        wire.ends(&sub, false).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-029: a turn that finds the duration of a budget over it spent says that it is, in the
/// words of the flow whose it is, whoever finds it first: the daemon as the turn is asked for, or
/// the agent, as it takes the turn or while it works.
#[tokio::test(flavor = "multi_thread")]
async fn a_spent_duration_is_said_the_same_whoever_finds_it() {
    const SPENT: &str = "local/top:FLOW: its budget's duration is spent";
    // A graceful one lets the turn end that it passes in, so the next is what finds it.
    for (graceful, passes) in [
        (true, None),
        (true, Some(Moment::Asked)),
        (true, Some(Moment::UnderWay)),
        (false, None),
        (false, Some(Moment::Asked)),
        (false, Some(Moment::UnderWay)),
    ] {
        let mut bench = Bench::new(json!({"agents": [agent("worker", json!(null))]}));
        bench.launch.budget = Budget {
            duration: limit(60.0, graceful),
            ..Budget::default()
        };
        let clock = bench.clock.clone();
        let steps = Steps::new(|_| 0.0);
        steps.times(clock.clone());
        let moves = clock.clone();
        steps.at(move |moment, prompt| {
            if prompt == "last" && Some(moment) == passes {
                moves.passes(Duration::from_secs(61));
            }
            Then::GoesOn
        });
        bench.agents = Some(Arc::new(Stepped(steps)));
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            let on = (worker, &session);
            wire.turns(&top, on, json!({"prompt": "first"})).await?;
            if passes.is_none() {
                clock.passes(Duration::from_secs(61));
            }
            let last = wire.turns(&top, on, json!({"prompt": "last"})).await;
            if graceful && passes == Some(Moment::UnderWay) {
                assert_eq!(last.unwrap()["text"], "did last");
                return wire.turns(&top, on, json!({"prompt": "after"})).await;
            }
            last
        });
        let why = ran.await.unwrap_err();
        let said = (why.kind.as_str(), why.message.as_str());
        assert_eq!(said, ("DurationExceeded", SPENT), "{graceful} {passes:?}");
        assert!(why.fields.is_empty(), "it is not of a budget of the turn's");
    }
}

/// REQ-FLOW-029: a turn that ran out of the time it was itself given says so of itself.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_out_of_its_own_time_says_it_is_its_own() {
    let mut bench = Bench::new(json!({"agents": [agent("worker", json!(null))]}));
    bench.launch.budget = Budget {
        duration: limit(600.0, true),
        ..Budget::default()
    };
    let clock = bench.clock.clone();
    let steps = Steps::new(|_| 0.0);
    steps.times(clock.clone());
    steps.at(move |moment, _| {
        if moment == Moment::Asked {
            clock.passes(Duration::from_secs(61));
        }
        Then::GoesOn
    });
    bench.agents = Some(Arc::new(Stepped(steps)));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        let own = json!({"budget": {"duration": 60.0}});
        let why = wire.turns(&top, (worker, &session), own).await.unwrap_err();
        assert_eq!(why.kind(), "DurationExceeded");
        assert_eq!(why.message, "the turn's deadline has passed");
        let data = why.data.unwrap();
        assert!(data.to_string().contains(r#""own":true"#), "{data}");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}
