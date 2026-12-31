//! The socket and the lines over it: who is let in, what one connection carries, what is handed
//! out and given up.

use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::time::Duration;

use futures_util::future::join_all;
use proptest::prelude::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::bench::{Bench, Wire, agent, env};
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::run::Outcome;

fn done(value: Value) -> Outcome {
    Outcome::Done(value)
}

/// REQ-FLOW-014.
#[tokio::test(flavor = "multi_thread")]
async fn only_the_holder_of_the_token_is_answered() {
    let bench = Bench::new(json!({})).on_sockets();
    let ran = bench.runs(|wire: Wire| async move {
        let socket = wire.socket();
        let mode = std::fs::metadata(&socket).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
        assert!(
            socket
                .file_name()
                .unwrap()
                .to_str()
                .unwrap()
                .starts_with("flow-")
        );
        let mut wrong = wire.connects(Some("not it")).await;
        assert_eq!(wrong.hears().await, None);
        Ok(json!({"value": null}))
    });
    assert_eq!(ran.await.unwrap(), done(Value::Null));
}

/// REQ-FLOW-014, REQ-FLOW-017: a worker need not hold open the connection it gives a call up on.
#[tokio::test(flavor = "multi_thread")]
async fn what_was_said_by_one_that_has_hung_up_is_heard() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!({}))]}),
        FakeAgent::serving("Fake1", &[], (0..20).map(|_| Takes::Waits)),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let agent = &call["agents"]["worker"]["agent"];
        let mut turns = Vec::new();
        for n in 0..20 {
            let (id, session) = (format!("gone{n}"), wire.opens(agent).await?);
            let said = json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": id}});
            let lines = format!("{}\n{said}\n", wire.hello());
            let mut one = std::os::unix::net::UnixStream::connect(wire.socket()).unwrap();
            one.write_all(lines.as_bytes()).unwrap();
            turns.push((id, session));
        }
        // Whichever of the two is read first: a turn ends in no other way.
        let turns = turns.into_iter().map(|(id, session)| {
            let turn = json!({
                "agent": agent, "session": session, "prompt": "wait",
                "default_env": call["default_env"]["env"],
            });
            let wire = &wire;
            async move {
                let why = wire.calls(&id, "agent.run", turn).await.unwrap_err();
                assert_eq!(why.kind(), "Cancelled", "{id}");
            }
        });
        let heard = tokio::time::timeout(Duration::from_secs(60), join_all(turns));
        heard.await.expect("each is heard");
        Ok(json!({"value": null}))
    });
    assert_eq!(ran.await.unwrap(), done(Value::Null));
}

/// REQ-FLOW-014, REQ-FLOW-017.
#[tokio::test(flavor = "multi_thread")]
async fn a_call_given_up_is_answered_so_and_its_id_is_no_other_calls() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!({"capabilities": ["SteeringAgentMixin"]}))]}),
        FakeAgent::serving("Fake1", &["steering"], [Takes::Waits]),
    )
    .on_sockets();
    let spec = bench.launch.spec.clone();
    let (agents, told) = (bench.agent.clone(), bench.told.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let agent = &call["agents"]["worker"]["agent"];
        let session = wire.call("session.open", json!({"agent": agent})).await?;
        let turn = |prompt: &str| {
            json!({
                "agent": agent, "session": session["session"], "prompt": prompt,
                "default_env": call["default_env"]["env"],
            })
        };
        let (gave_up, ()) = tokio::join!(wire.calls("one", "agent.run", turn("wait")), async {
            while agents.asked().is_empty() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            wire.cancels("one").await;
        });
        let why = gave_up.unwrap_err();
        assert_eq!((why.code, why.kind()), (-32800, "Cancelled"));
        while !told.all().iter().any(|one| one.0 == "ends") {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        // One answered already changes nothing; one that comes first is answered as it arrives.
        // What one connection says is taken in as it was said.
        let mut line = wire.connects(None).await;
        for id in ["one", "two"] {
            let said = json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": id}});
            line.says(&said.to_string()).await.unwrap();
        }
        let why = line.asks("two", "agent.run", turn("never")).await;
        let why = why.unwrap_err();
        assert_eq!(why.kind(), "Cancelled");
        assert_eq!(wire.call("agent.run", turn("goes")).await?["text"], "goes");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let prompts: Vec<_> = bench.agent.asked().into_iter().map(|one| one.1).collect();
    assert_eq!(prompts, ["wait", "goes"]);
}

/// REQ-FLOW-015.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_handed_out_is_answered_once() {
    let bench = Bench::new(json!({}));
    let ran = bench.runs(|wire: Wire| async move {
        let mut line = wire.connects(None).await;
        let longest = json!({"protocol": "1", "wait": 61});
        let why = line.asks("u", "worker.take", longest).await.unwrap_err();
        assert_eq!(why.kind(), "InvalidParams");
        for id in ["d99", ""] {
            let done = wire.call("worker.done", json!({"id": id, "result": {}}));
            assert_eq!(done.await.unwrap_err().kind(), "NotFound");
        }
        let why = wire.call("no.such", json!({})).await.unwrap_err();
        assert_eq!((why.code, why.kind()), (-32601, "MethodNotFound"));
        let why = wire
            .call("call.end", json!({"call": "c0"}))
            .await
            .unwrap_err();
        assert_eq!((why.code, why.kind()), (-32602, "InvalidParams"));
        Ok(json!({"value": [1, 2]}))
    });
    assert_eq!(ran.await.unwrap(), done(json!([1, 2])));
}

/// REQ-FLOW-015: one `worker.take` at a time. Not over a socket, where nothing says when the
/// first is under way.
#[tokio::test]
async fn a_second_take_is_refused_while_one_waits() {
    let talk = crate::flow::talk::Talk::new();
    let takes = async |id: &str, wait: u64| {
        let line = json!({
            "jsonrpc": "2.0", "id": id, "method": "worker.take",
            "params": {"protocol": "1", "wait": wait},
        });
        let speaker = crate::flow::talk::Speaker::default();
        let said = talk
            .answer(line.to_string().as_bytes(), &speaker, &Nobody)
            .await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
    };
    let said = tokio::select! {
        biased;
        _ = takes("first", 60) => panic!("there is nothing to take"),
        said = takes("second", 0) => said,
    };
    let why = &said["error"];
    assert_eq!(
        (&why["code"], &why["data"]["kind"]),
        (&json!(-32600), &json!("InvalidRequest"))
    );
}

/// REQ-FLOW-015: with nothing to do it is answered so once its time is up, and not before.
#[tokio::test]
async fn a_take_with_nothing_to_take_is_answered_as_its_time_is_up() {
    let talk = crate::flow::talk::Talk::new();
    let speaker = crate::flow::talk::Speaker::default();
    let line = json!({
        "jsonrpc": "2.0", "id": "1", "method": "worker.take",
        "params": {"protocol": "1", "wait": 1},
    })
    .to_string();
    let began = std::time::Instant::now();
    let said = talk.answer(line.as_bytes(), &speaker, &Nobody);
    let said = tokio::time::timeout(Duration::from_secs(20), said).await;
    let said: Value = serde_json::from_slice(&said.unwrap().unwrap()).unwrap();
    assert_eq!(said["result"], json!({"calls": [], "stop": false}));
    assert!(began.elapsed() >= Duration::from_millis(990));
}

/// REQ-FLOW-018, INV-FLOW-006, INV-FLOW-009.
#[tokio::test(flavor = "multi_thread")]
async fn a_line_too_long_closes_its_connection_and_a_blob_carries_what_no_line_does() {
    let bench = Bench::new(json!({
        "envs": [env("files", &["FilesEnvMixin"], json!({}))],
    }))
    .on_sockets();
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let mut line = wire.connects(None).await;
        let long = json!({"path": "x".repeat(70_000)}).to_string();
        line.says(&long).await.unwrap();
        let said = line.hears().await.unwrap();
        assert_eq!(
            (&said["error"]["code"], said.get("id")),
            (&json!(413), None)
        );
        assert_eq!(line.hears().await, None);

        let call = wire.begins(&spec).await?;
        let env = &call["envs"]["files"]["env"];
        let whole: Vec<u8> = (0..200_000u32).map(|one| (one % 251) as u8).collect();
        let sha256 = hex::encode(Sha256::digest(&whole));
        let made = json!({"size": whole.len(), "sha256": sha256});
        let blob = wire.call("blob.create", made).await?["id"].clone();
        for (at, some) in whole.chunks(32_000).enumerate() {
            use base64::Engine as _;
            let data = base64::engine::general_purpose::STANDARD.encode(some);
            let piece = json!({"blob": blob, "offset": at * 32_000, "data": data});
            wire.call("blob.write", piece).await?;
        }
        let data = json!({"$blob": {"id": blob, "size": whole.len(), "sha256": sha256}});
        let write = json!({"env": env, "path": "big", "data": data});
        wire.call("env.write", write).await?;
        let read = json!({"env": env, "path": "big"});
        let read = wire.call("env.read", read).await?;
        assert_eq!(read["data"]["$blob"]["size"], 200_000);
        assert_eq!(read["data"]["$blob"]["sha256"], json!(sha256));
        wire.call("blob.close", json!({"blob": blob})).await?;
        let why = wire.call("blob.read", json!({"blob": blob, "offset": 0, "length": 1}));
        assert_eq!(why.await.unwrap_err().kind(), "NotFound");
        Ok(json!({"value": "y".repeat(100)}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-018: a blob not written to its end, or not the bytes it was said to be, is taken by no
/// call: what names it is refused, and does nothing.
#[tokio::test(flavor = "multi_thread")]
async fn a_blob_that_is_not_whole_is_taken_by_no_call() {
    use base64::Engine as _;
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", []),
    );
    let spec = bench.launch.spec.clone();
    let agents = bench.agent.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        let whole = "x".repeat(100_000);
        let sha256 = hex::encode(Sha256::digest(&whole));
        // The second is as long as it says, and another text.
        for (of, written) in [("x", 45_056), ("y", whole.len())] {
            let made = json!({"size": whole.len(), "sha256": sha256});
            let blob = wire.call("blob.create", made).await?["id"].clone();
            let mut at = 0;
            while at < written {
                let some = (written - at).min(32_768);
                let data = base64::engine::general_purpose::STANDARD.encode(of.repeat(some));
                let piece = json!({"blob": blob, "offset": at, "data": data});
                wire.call("blob.write", piece).await?;
                at += some;
            }
            let prompt = json!({"$blob": {"id": blob, "size": whole.len(), "sha256": sha256}});
            let turn = json!({
                "agent": worker, "session": session, "prompt": prompt,
                "default_env": call["default_env"]["env"],
            });
            let why = wire.call("agent.run", turn).await.unwrap_err();
            assert_eq!((why.code, why.kind()), (409, "Conflict"), "{of}");
            assert!(agents.asked().is_empty(), "{of}");
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// Carries out whatever it is asked, and answers what it was given.
#[derive(Default)]
struct Echoes(std::sync::Mutex<Vec<String>>);

#[async_trait::async_trait]
impl crate::flow::talk::Dispatch for Echoes {
    async fn call(
        &self,
        _: &crate::wire::flow::RequestId,
        method: &str,
        params: Value,
        _: &crate::flow::talk::Speaker,
    ) -> Result<Value, crate::wire::Fault> {
        self.0.lock().unwrap().push(method.to_owned());
        Ok(params)
    }
}

/// REQ-FLOW-018: while a worker neither reads nor closes any of as much as is kept for it, a call
/// whose answer may be long is refused as `TooLarge` before anything is done. One that gives
/// something back is not, nor is one the worker may do nothing else meanwhile.
#[tokio::test(start_paused = true)]
async fn a_worker_that_reads_nothing_is_refused_before_anything_is_done() {
    let talk = crate::flow::talk::Talk::keeping(150_000);
    let speaker = crate::flow::talk::Speaker::default();
    let done = Echoes::default();
    let asks = async |method: &str, params: Value| {
        let line = json!({"jsonrpc": "2.0", "id": "a", "method": method, "params": params});
        let line = line.to_string();
        let said = talk.answer(line.as_bytes(), &speaker, &done).await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
    };
    let long = json!({"text": "x".repeat(100_000)});
    let first = asks("agent.run", long.clone()).await["result"]["text"]["$blob"]["id"].clone();
    assert!(first.is_string());
    assert!(asks("agent.run", long.clone()).await["result"]["text"]["$blob"].is_object());
    let why = asks("agent.run", long.clone()).await["error"].clone();
    assert_eq!(why["code"], 413);
    assert_eq!(why["data"]["kind"], "TooLarge");
    let began = tokio::time::Instant::now();
    for method in ["call.end", "agent.derive"] {
        assert_eq!(asks(method, json!({})).await["result"], json!({}));
    }
    assert!(began.elapsed() < Duration::from_secs(1));
    asks("blob.close", json!({"blob": first})).await;
    assert!(asks("agent.run", long).await["result"]["text"]["$blob"].is_object());
    let done = done.0.into_inner().unwrap();
    let twice = ["agent.run", "agent.run"];
    assert_eq!(done[..2], twice);
    assert_eq!(done[2..], ["call.end", "agent.derive", "agent.run"]);
}

/// REQ-FLOW-018: one that goes on reading what it was answered has its calls wait for that, not
/// refused.
#[tokio::test(start_paused = true)]
async fn a_worker_that_is_still_reading_has_its_calls_wait() {
    let talk = crate::flow::talk::Talk::keeping(150_000);
    let speaker = crate::flow::talk::Speaker::default();
    let asks = async |id: &str, method: &str, params: Value| {
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let line = line.to_string();
        let done = Echoes::default();
        let said = talk.answer(line.as_bytes(), &speaker, &done).await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
    };
    let long = json!({"text": "x".repeat(200_000)});
    let first = asks("1", "agent.run", long.clone()).await["result"]["text"]["$blob"].clone();
    let reads = async {
        for at in 0..10 {
            tokio::time::sleep(Duration::from_secs(20)).await;
            let piece = json!({"blob": first["id"], "offset": at, "length": 1});
            assert!(asks("r", "blob.read", piece).await["result"].is_object());
        }
        asks("c", "blob.close", json!({"blob": first["id"]})).await;
    };
    let (said, ()) = tokio::join!(asks("2", "agent.run", long), reads);
    assert!(said["result"]["text"]["$blob"].is_object(), "{said}");
}

/// REQ-FLOW-018: nor is a call refused once there is room, however that came to be.
#[tokio::test(start_paused = true)]
async fn a_call_waits_for_what_is_given_up_too() {
    use crate::wire::flow::{FlowDescribeParams, WorkerCall};
    let talk = crate::flow::talk::Talk::keeping(150_000);
    let speaker = crate::flow::talk::Speaker::default();
    let (at, entry) = ("/flow".into(), "x".repeat(200_000));
    let waiting = talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }));
    let line = json!({"jsonrpc": "2.0", "id": "a", "method": "echo", "params": {"text": "x"}});
    let line = line.to_string();
    let began = tokio::time::Instant::now();
    let (said, ()) = tokio::join!(talk.answer(line.as_bytes(), &speaker, &Nobody), async {
        tokio::time::sleep(Duration::from_secs(5)).await;
        talk.gives_up(&waiting.id);
    });
    let said: Value = serde_json::from_slice(&said.unwrap()).unwrap();
    assert_eq!(said["result"], json!({"text": "x"}));
    assert!(began.elapsed() < Duration::from_secs(6));
}

/// REQ-FLOW-015: a `worker.take` whose own id leaves no room for the next call is told so, and the
/// call is there for the one after it.
#[tokio::test]
async fn a_call_there_is_no_room_for_is_not_lost() {
    use crate::wire::flow::{FlowDescribeParams, WorkerCall};
    let talk = crate::flow::talk::Talk::new();
    let speaker = crate::flow::talk::Speaker::default();
    let (at, entry) = ("/flow".into(), "x".repeat(63_000));
    talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }));
    let takes = async |id: &str| {
        let line = json!({
            "jsonrpc": "2.0", "id": id, "method": "worker.take",
            "params": {"protocol": "1", "wait": 0},
        });
        let line = line.to_string();
        let said = talk.answer(line.as_bytes(), &speaker, &Nobody).await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
    };
    let why = takes(&"t".repeat(5000)).await["error"].clone();
    assert_eq!(why["data"]["kind"], "TooLarge");
    let said = takes("t").await;
    assert_eq!(said["result"]["calls"].as_array().unwrap().len(), 1);
}

/// REQ-FLOW-018: what the worker never hears of is not kept: that of a call given up before it was
/// handed out, and of an answer that is too long even so.
#[tokio::test]
async fn nothing_is_kept_of_what_is_never_said() {
    use crate::wire::flow::{FlowDescribeParams, WorkerCall};
    let talk = crate::flow::talk::Talk::keeping(150_000);
    let speaker = crate::flow::talk::Speaker::default();
    let (at, entry) = ("/flow".into(), "x".repeat(200_000));
    let waiting = talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }));
    assert!(talk.blobs.has_room().is_err());
    talk.gives_up(&waiting.id);
    talk.blobs.has_room().unwrap();
    let mut many: serde_json::Map<String, Value> = (0..20_000)
        .map(|at| (format!("k{at}"), at.into()))
        .collect();
    many.insert("text".into(), "x".repeat(200_000).into());
    let echo = json!({"jsonrpc": "2.0", "id": "a", "method": "echo", "params": many});
    let echo = echo.to_string();
    let said = talk.answer(echo.as_bytes(), &speaker, &Nobody).await;
    let said: Value = serde_json::from_slice(&said.unwrap()).unwrap();
    let why = &said["error"]["message"];
    assert_eq!(why, "What echo answers is too long for a line.");
    talk.blobs.has_room().unwrap();
    // Nor of one whose connection closed first.
    let line = json!({
        "jsonrpc": "2.0", "id": "a", "method": "echo", "params": {"text": "x".repeat(200_000)},
    });
    let line = line.to_string();
    let said = talk.answer(line.as_bytes(), &speaker, &Nobody).await;
    assert!(talk.blobs.has_room().is_err());
    talk.unheard(&said.unwrap());
    talk.blobs.has_room().unwrap();
}

/// REQ-FLOW-015, REQ-FLOW-018: as many calls go as one line carries, and one it does not carry
/// goes with the next, whatever the size they come to.
#[tokio::test]
async fn calls_that_nearly_fill_a_line_are_all_handed_out() {
    use crate::wire::flow::{FlowDescribeParams, WorkerCall};
    let speaker = crate::flow::talk::Speaker::default();
    let id = "t".repeat(100);
    let take = json!({
        "jsonrpc": "2.0", "id": id, "method": "worker.take",
        "params": {"protocol": "1", "wait": 0},
    });
    let take = take.to_string();
    for size in (32_000..32_500).step_by(5) {
        let talk = crate::flow::talk::Talk::new();
        for size in [32_000, size] {
            let (at, entry) = ("/flow".into(), "x".repeat(size));
            talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }));
        }
        let mut came = 0;
        for _ in 0..2 {
            let said = talk.answer(take.as_bytes(), &speaker, &Nobody).await;
            let said: Value = serde_json::from_slice(&said.unwrap()).unwrap();
            let calls = said["result"]["calls"].as_array();
            came += calls.unwrap_or_else(|| panic!("{size}: {said}")).len();
        }
        assert_eq!(came, 2, "{size}");
    }
}

/// REQ-FLOW-018: what a blob holds is not searched for others, so a call handed out names its own
/// where they stand, and is whole once those are read.
#[tokio::test]
async fn a_long_call_names_its_blobs_where_they_stand() {
    use crate::wire::flow::{FlowDescribeParams, WorkerCall};
    let talk = crate::flow::talk::Talk::keeping(150_000);
    let speaker = crate::flow::talk::Speaker::default();
    let (at, entry) = ("/flow".into(), "x".repeat(200_000));
    talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }));
    let take = json!({
        "jsonrpc": "2.0", "id": "t", "method": "worker.take",
        "params": {"protocol": "1", "wait": 0},
    });
    let take = take.to_string();
    let said = talk.answer(take.as_bytes(), &speaker, &Nobody).await;
    let said: Value = serde_json::from_slice(&said.unwrap()).unwrap();
    let params = &said["result"]["calls"][0]["params"];
    assert_eq!(params["at"], "/flow");
    assert_eq!(params["entry"]["$blob"]["size"], 200_000);
    // It is the only one there is.
    talk.blobs
        .close(params["entry"]["$blob"]["id"].as_str().unwrap());
    talk.blobs.has_room().unwrap();
}

/// REQ-FLOW-017: a call is given up once, whoever gives it up again: what a flow does to end
/// would be given up too.
#[tokio::test]
async fn a_call_is_given_up_once() {
    let talk = crate::flow::talk::Talk::new();
    let speaker = crate::flow::talk::Speaker::default();
    let takes = async |id: &str| {
        let line = json!({
            "jsonrpc": "2.0", "id": id, "method": "worker.take",
            "params": {"protocol": "1", "wait": 0},
        });
        let said = talk
            .answer(line.to_string().as_bytes(), &speaker, &Nobody)
            .await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()["result"]["calls"].clone()
    };
    let waiting = talk.starts(crate::wire::flow::WorkerCall::FlowDescribe(
        crate::wire::flow::FlowDescribeParams {
            at: "/flow".into(),
            entry: "FLOW".into(),
        },
    ));
    let id = waiting.id.clone();
    assert_eq!(takes("1").await[0]["id"], json!(id));
    talk.cancels(&id);
    let told = takes("2").await;
    assert_eq!(told[0]["method"], "rpc.cancel");
    assert_eq!(told[0]["params"], json!({"id": id}));
    talk.cancels(&id);
    // Whoever waited for it goes, as one that is not waited for any more has it.
    tokio::select! {
        biased;
        _ = talk.waits(waiting) => panic!("it is not answered"),
        () = std::future::ready(()) => {}
    }
    assert_eq!(takes("3").await, json!([]));
}

/// REQ-FLOW-016: `stop` waits for whatever was handed out.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_is_told_to_stop_once_it_answered_all_it_was_handed() {
    let talk = crate::flow::talk::Talk::new();
    let waiting = talk.starts(crate::wire::flow::WorkerCall::FlowDescribe(
        crate::wire::flow::FlowDescribeParams {
            at: "/flow".into(),
            entry: "FLOW".into(),
        },
    ));
    let (nobody, speaker) = (Nobody, crate::flow::talk::Speaker::default());
    let asks = async |id: &str, method: &str, params: Value| {
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let said = talk
            .answer(line.to_string().as_bytes(), &speaker, &nobody)
            .await;
        serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
    };
    let take = json!({"protocol": "1", "wait": 0});
    let taken = asks("1", "worker.take", take.clone()).await;
    let handed = taken["result"]["calls"][0]["id"].clone();
    assert_eq!(handed, json!(waiting.id));
    talk.stops();
    let taken = asks("2", "worker.take", take.clone()).await;
    assert_eq!(taken["result"], json!({"calls": [], "stop": false}));
    let done = json!({"id": handed, "result": {}});
    let said = asks("3", "worker.done", done.clone()).await;
    assert_eq!(said["result"], json!({}));
    assert_eq!(asks("4", "worker.done", done).await["error"]["code"], 404);
    let taken = asks("5", "worker.take", take).await;
    assert_eq!(taken["result"], json!({"calls": [], "stop": true}));
    assert!(talk.is_over());
}

struct Nobody;

#[async_trait::async_trait]
impl crate::flow::talk::Dispatch for Nobody {
    async fn call(
        &self,
        _: &crate::wire::flow::RequestId,
        method: &str,
        params: Value,
        _: &crate::flow::talk::Speaker,
    ) -> Result<Value, crate::wire::Fault> {
        assert_eq!(method, "echo");
        Ok(params)
    }
}

/// A text as it came, or read back piece by piece from the blob that stands for it.
async fn redeems(
    talk: &crate::flow::talk::Talk,
    speaker: &crate::flow::talk::Speaker,
    said: &Value,
) -> String {
    match said.get("$blob") {
        // Of a place the contract states no shape of, it is the JSON of what was there.
        Some(blob) => serde_json::from_slice(&holds(talk, speaker, blob).await).unwrap(),
        None => said.as_str().unwrap().to_owned(),
    }
}

/// The bytes a blob holds, piece by piece.
async fn holds(
    talk: &crate::flow::talk::Talk,
    speaker: &crate::flow::talk::Speaker,
    blob: &Value,
) -> Vec<u8> {
    use base64::Engine as _;
    let size = blob["size"].as_u64().unwrap();
    let mut whole = Vec::new();
    while (whole.len() as u64) < size {
        let length = (size - whole.len() as u64).min(32_768);
        let params = json!({"blob": blob["id"], "offset": whole.len(), "length": length});
        let line = json!({"jsonrpc": "2.0", "id": "r", "method": "blob.read", "params": params});
        let line = line.to_string();
        let said = talk.answer(line.as_bytes(), speaker, &Nobody).await;
        let said: Value = serde_json::from_slice(&said.unwrap()).unwrap();
        let data = said["result"]["data"].as_str().expect("a piece");
        whole.extend(
            base64::engine::general_purpose::STANDARD
                .decode(data)
                .unwrap(),
        );
    }
    whole
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// INV-FLOW-006: whatever comes, a line answered is at most 65536 bytes, and whole JSON.
    #[test]
    fn no_line_answered_is_longer_than_one_may_be(
        id in "\\PC{0,64}",
        method in prop_oneof![Just("env.read".to_owned()), "\\PC{0,40}"],
        text in "(?s).{0,2000}",
        times in 1usize..40,
    ) {
        let text = text.repeat(times);
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async {
            let talk = crate::flow::talk::Talk::new();
            let line = json!({
                "jsonrpc": "2.0", "id": id, "method": "echo", "params": {"text": text},
            });
            let speaker = crate::flow::talk::Speaker::default();
            let said = talk.answer(line.to_string().as_bytes(), &speaker, &Nobody).await;
            let said = said.unwrap();
            assert!(said.len() <= 65536, "{}", said.len());
            assert_eq!(said.last(), Some(&b'\n'));
            let said: Value = serde_json::from_slice(&said).unwrap();
            if let Some(result) = said.get("result") {
                let whole = redeems(&talk, &speaker, &result["text"]).await;
                assert!(whole == text, "{} bytes are not the {} said", whole.len(), text.len());
            }
            let junk = talk.answer(format!("{method}{text}").as_bytes(), &speaker, &Nobody).await;
            assert!(junk.is_none_or(|one| one.len() <= 65536));
        });
    }

    /// INV-FLOW-006: nor is one that hands out calls, however much they carry, which come whole and
    /// in order.
    #[test]
    fn no_line_handed_out_is_longer_than_one_may_be(
        entries in proptest::collection::vec(("(?s).{1,300}", 1usize..700), 1..6),
    ) {
        use crate::wire::flow::{FlowDescribeParams, WorkerCall};
        let entries: Vec<String> = entries.iter().map(|(one, times)| one.repeat(*times)).collect();
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let came = runtime.block_on(async {
            let talk = crate::flow::talk::Talk::new();
            let speaker = crate::flow::talk::Speaker::default();
            let waiting: Vec<_> = entries
                .iter()
                .map(|entry| {
                    let (at, entry) = ("/flow".into(), entry.clone());
                    talk.starts(WorkerCall::FlowDescribe(FlowDescribeParams { at, entry }))
                })
                .collect();
            let take = json!({
                "jsonrpc": "2.0", "id": "t", "method": "worker.take",
                "params": {"protocol": "1", "wait": 0},
            });
            let mut came = Vec::new();
            while came.len() < waiting.len() {
                let said = talk.answer(take.to_string().as_bytes(), &speaker, &Nobody).await;
                let said = said.unwrap();
                assert!(said.len() <= 65536, "{}", said.len());
                let said: Value = serde_json::from_slice(&said).unwrap();
                let calls = said["result"]["calls"].as_array().expect("calls").clone();
                assert!(!calls.is_empty(), "a call is left out");
                for call in calls {
                    assert_eq!(call["id"], json!(waiting[came.len()].id));
                    let mut params = call["params"].clone();
                    if let Some(blob) = params.get("$blob") {
                        let held = holds(&talk, &speaker, blob).await;
                        params = serde_json::from_slice(&held).unwrap();
                    }
                    let entry = &params["entry"];
                    came.push(match entry.get("$blob") {
                        Some(blob) => {
                            String::from_utf8(holds(&talk, &speaker, blob).await).unwrap()
                        }
                        None => entry.as_str().unwrap_or_else(|| panic!("{call}")).to_owned(),
                    });
                }
            }
            came
        });
        prop_assert!(came == entries);
    }

    /// INV-FLOW-009: a blob stands for its bytes only where their number and their SHA-256 are
    /// those it was made with and named by, and a call that names another does nothing.
    #[test]
    fn a_blob_is_used_only_as_the_bytes_it_is_named_for(
        // Of a place the contract states no shape of, one that is JSON of a list would be the list.
        text in "(?s)a.{0,300}",
        wrong in 0usize..8,
        at in any::<proptest::sample::Index>(),
        bit in 0u32..8,
    ) {
        use base64::Engine as _;
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let said = runtime.block_on(async {
            let talk = crate::flow::talk::Talk::new();
            let speaker = crate::flow::talk::Speaker::default();
            let asks = async |method: &str, params: Value| {
                let line = json!({"jsonrpc": "2.0", "id": "b", "method": method, "params": params});
                let said = talk.answer(line.to_string().as_bytes(), &speaker, &Nobody).await;
                serde_json::from_slice::<Value>(&said.unwrap()).unwrap()
            };
            let whole = text.clone().into_bytes();
            let (size, sha256) = (whole.len(), hex::encode(Sha256::digest(&whole)));
            let other = hex::encode(Sha256::digest(b"other"));
            let mut written = whole.clone();
            let mut made = json!({"size": size, "sha256": sha256});
            let mut named = made.clone();
            match wrong {
                0 => written[at.index(size)] ^= 1 << bit,
                1 => written.truncate(at.index(size)),
                2 => named["size"] = json!(size + 1 + at.index(9)),
                3 => named["sha256"] = json!(other),
                4 => {
                    made["sha256"] = json!(other);
                    named["sha256"] = json!(other);
                }
                _ => (),
            }
            let blob = asks("blob.create", made).await["result"]["id"].clone();
            let data = base64::engine::general_purpose::STANDARD.encode(&written);
            let piece = json!({"blob": blob, "offset": 0, "data": data});
            asks("blob.write", piece).await;
            named["id"] = blob;
            asks("echo", json!({"text": {"$blob": named}})).await
        });
        if wrong < 5 {
            prop_assert_eq!(&said["error"]["code"], &json!(409), "{}: {}", wrong, said);
            prop_assert_eq!(&said["error"]["data"]["kind"], &json!("Conflict"));
        } else {
            prop_assert_eq!(&said["result"]["text"], &json!(text));
        }
    }
}
