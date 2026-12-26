//! The peer against the framing and call rules of the four JSON-RPC wires it carries.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use hmz_wire::peer::{CallError, Nothing};
use hmz_wire::{Call, Fault, Peer, PeerConfig, Serve, fault::code, line};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream, duplex};
use tokio::sync::mpsc;
use tokio::time::timeout;

const SOON: Duration = Duration::from_secs(5);

/// Hands every call on to the test.
struct Handed(mpsc::UnboundedSender<Call>);

impl Serve for Handed {
    fn serve(&self, call: Call) {
        let _ = self.0.send(call);
    }
}

fn pair(config: PeerConfig) -> (Peer, Peer, mpsc::UnboundedReceiver<Call>) {
    let (one, other) = duplex(1 << 16);
    let (calls, handed) = mpsc::unbounded_channel();
    let (from, to) = tokio::io::split(one);
    let asks = Peer::new(from, to, config.clone(), Arc::new(Nothing));
    let (from, to) = tokio::io::split(other);
    let answers = Peer::new(from, to, config, Arc::new(Handed(calls)));
    (asks, answers, handed)
}

/// A peer whose other end is the test, writing raw lines.
fn raw(config: PeerConfig) -> (DuplexStream, Peer, mpsc::UnboundedReceiver<Call>) {
    let (one, other) = duplex(1 << 20);
    let (calls, handed) = mpsc::unbounded_channel();
    let (from, to) = tokio::io::split(other);
    (
        one,
        Peer::new(from, to, config, Arc::new(Handed(calls))),
        handed,
    )
}

async fn said(from: &mut BufReader<DuplexStream>) -> Value {
    let mut line = String::new();
    timeout(SOON, from.read_line(&mut line))
        .await
        .unwrap()
        .unwrap();
    serde_json::from_str(&line).unwrap()
}

#[tokio::test]
async fn answers_come_back_to_their_own_calls_in_any_order() {
    let (asks, _answers, mut handed) = pair(PeerConfig::DRIVER);
    let mut one = asks.request("one", json!({"n": 1})).unwrap();
    let mut two = asks.request("two", json!({"n": 2})).unwrap();
    let first = handed.recv().await.unwrap();
    let second = handed.recv().await.unwrap();
    assert_eq!(
        (first.method.as_str(), second.method.as_str()),
        ("one", "two")
    );
    let echoed = Value::Object(second.params.clone());
    second.answer(echoed);
    assert_eq!(two.wait().await, Ok(json!({"n": 2})));
    first.fail(Fault::of(409, "Conflict", "no"));
    assert_eq!(
        one.wait().await,
        Err(CallError::Refused(Fault::of(409, "Conflict", "no")))
    );
}

#[tokio::test]
async fn both_ends_call_at_once_with_the_same_ids() {
    let (one, other) = duplex(1 << 16);
    let (calls, mut handed) = mpsc::unbounded_channel();
    let (from, to) = tokio::io::split(one);
    let left = Peer::new(
        from,
        to,
        PeerConfig::DRIVER,
        Arc::new(Handed(calls.clone())),
    );
    let (from, to) = tokio::io::split(other);
    let right = Peer::new(from, to, PeerConfig::DRIVER, Arc::new(Handed(calls)));
    let mut a = left.request("a", json!({})).unwrap();
    let mut b = right.request("b", json!({})).unwrap();
    assert_eq!(a.id(), b.id());
    for _ in 0..2 {
        let call = handed.recv().await.unwrap();
        let method = call.method.clone();
        call.answer(json!({"was": method}));
    }
    assert_eq!(a.wait().await, Ok(json!({"was": "a"})));
    assert_eq!(b.wait().await, Ok(json!({"was": "b"})));
}

#[tokio::test]
async fn a_dropped_call_is_given_up_at_the_other_end_and_answered_once() {
    let (asks, _answers, mut handed) = pair(PeerConfig::DRIVER);
    let waiting = asks.clone();
    let task = tokio::spawn(async move { waiting.call("slow", json!({})).await });
    let call = handed.recv().await.unwrap();
    assert!(!call.cancelled.is_cancelled());
    task.abort();
    timeout(SOON, call.cancelled.cancelled()).await.unwrap();
    call.fail(Fault::cancelled());
    // The late answer settles nothing and breaks nothing.
    let mut next = asks.request("next", json!({})).unwrap();
    handed.recv().await.unwrap().answer(json!({}));
    assert_eq!(next.wait().await, Ok(json!({})));
}

#[tokio::test]
async fn a_cancelled_call_still_waits_for_its_answer() {
    let (asks, _answers, mut handed) = pair(PeerConfig::SESSION);
    let mut pending = asks.request("slow", json!({})).unwrap();
    let call = handed.recv().await.unwrap();
    pending.cancel();
    timeout(SOON, call.cancelled.cancelled()).await.unwrap();
    call.fail(Fault::cancelled());
    let Err(CallError::Refused(fault)) = pending.wait().await else {
        panic!("it was answered");
    };
    assert!(fault.is_cancelled());
}

#[tokio::test]
async fn closing_fails_what_waits_and_cancels_what_is_served() {
    let (asks, answers, mut handed) = pair(PeerConfig::DRIVER);
    let mut pending = asks.request("slow", json!({})).unwrap();
    let call = handed.recv().await.unwrap();
    answers.close();
    assert_eq!(pending.wait().await, Err(CallError::Closed));
    assert!(call.cancelled.is_cancelled());
    timeout(SOON, asks.closed()).await.unwrap();
    assert!(matches!(
        asks.request("late", json!({})),
        Err(CallError::Unsent)
    ));
    assert!(asks.notify("late", json!({})).is_err());
}

#[tokio::test]
async fn a_call_let_go_of_unanswered_is_an_internal_error() {
    let (asks, _answers, mut handed) = pair(PeerConfig::DRIVER);
    let mut pending = asks.request("lost", json!({})).unwrap();
    drop(handed.recv().await.unwrap());
    let Err(CallError::Refused(fault)) = pending.wait().await else {
        panic!("it was answered");
    };
    assert_eq!(
        (fault.code, fault.kind()),
        (code::INTERNAL, "InternalError")
    );
}

#[tokio::test]
async fn lines_that_are_no_call_are_refused_without_ending_the_session() {
    let (one, _peer, mut handed) = raw(PeerConfig::DRIVER);
    let mut test = BufReader::new(one);
    for (line, code) in [
        ("nonsense", code::PARSE),
        ("[]", code::INVALID_REQUEST),
        ("3", code::INVALID_REQUEST),
        (r#"{"id":1,"method":"a"}"#, code::INVALID_REQUEST),
        (
            r#"{"jsonrpc":"2.0","id":1.5,"method":"a"}"#,
            code::INVALID_REQUEST,
        ),
        (
            r#"{"jsonrpc":"2.0","id":null,"method":"a"}"#,
            code::INVALID_REQUEST,
        ),
        (
            r#"{"jsonrpc":"2.0","id":true,"method":"a"}"#,
            code::INVALID_REQUEST,
        ),
        (r#"{"jsonrpc":"2.0"}"#, code::INVALID_REQUEST),
        ("", code::PARSE),
        // JSON has no such number.
        (
            r#"{"jsonrpc":"2.0","id":1,"method":"a","params":{"n":NaN}}"#,
            code::PARSE,
        ),
    ] {
        test.write_all(format!("{line}\n").as_bytes())
            .await
            .unwrap();
        let answer = said(&mut test).await;
        assert_eq!(answer["error"]["code"], json!(code), "{line}");
        assert_eq!(answer["id"], Value::Null, "{line}");
        assert!(answer["error"]["data"]["kind"].is_string(), "{line}");
    }
    test.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"\xff\"}\n")
        .await
        .unwrap();
    let answer = said(&mut test).await;
    assert_eq!(answer["error"]["code"], json!(code::PARSE), "no UTF-8");
    assert_eq!(answer["id"], Value::Null);
    let bad = "{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"a\",\"params\":[]}\n";
    test.write_all(bad.as_bytes()).await.unwrap();
    assert_eq!(said(&mut test).await["id"], json!(7));
    test.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":\"x\",\"method\":\"a\"}\n")
        .await
        .unwrap();
    handed.recv().await.unwrap().answer(json!({}));
    assert_eq!(
        said(&mut test).await,
        json!({"jsonrpc": "2.0", "id": "x", "result": {}})
    );
}

#[tokio::test]
async fn an_id_in_use_is_refused_and_the_first_call_still_answered() {
    let (one, _peer, mut handed) = raw(PeerConfig::SESSION);
    let mut test = BufReader::new(one);
    let line = b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"a\"}\n";
    test.write_all(line).await.unwrap();
    let call = handed.recv().await.unwrap();
    test.write_all(line).await.unwrap();
    let refused = said(&mut test).await;
    assert_eq!(
        (&refused["id"], &refused["error"]["code"]),
        (&Value::Null, &json!(-32600))
    );
    assert!(refused["error"].get("data").is_none());
    call.answer(json!(1));
    assert_eq!(said(&mut test).await["result"], json!(1));
}

#[tokio::test]
async fn a_line_too_long_is_read_past_on_a_driver_wire_and_ends_a_session() {
    let mut config = PeerConfig::DRIVER;
    config.longest = 256;
    let (one, _peer, mut handed) = raw(config.clone());
    let mut test = BufReader::new(one);
    test.write_all(&[b'x'; 256]).await.unwrap();
    test.write_all(b"\n{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"a\"}\n")
        .await
        .unwrap();
    assert_eq!(
        said(&mut test).await["error"]["code"],
        json!(code::TOO_LARGE)
    );
    // An answer that would be too long is replaced by 413 for its own id.
    handed.recv().await.unwrap().answer(json!("y".repeat(300)));
    let answer = said(&mut test).await;
    assert_eq!(
        (&answer["id"], &answer["error"]["code"]),
        (&json!(1), &json!(413))
    );

    config.reads_past = false;
    let (mut one, peer, _handed) = raw(config);
    one.write_all(&[b'x'; 257]).await.unwrap();
    timeout(SOON, peer.closed()).await.unwrap();
    let mut rest = Vec::new();
    one.read_to_end(&mut rest).await.unwrap();
    assert!(rest.is_empty());
}

#[tokio::test]
async fn what_waits_past_the_limit_loses_its_notifications_and_keeps_its_answers() {
    struct Behind(Mutex<Vec<Vec<u8>>>, mpsc::UnboundedSender<Call>);
    impl Serve for Behind {
        fn serve(&self, call: Call) {
            let _ = self.1.send(call);
        }
        fn behind(&self, peer: &Peer, dropped: Vec<Vec<u8>>) {
            self.0.lock().unwrap().extend(dropped);
            let _ = peer.notify("told", json!({"gone": true}));
        }
    }
    let mut config = PeerConfig::SESSION;
    config.behind = Some(4000);
    let (one, other) = duplex(64);
    let (calls, mut handed) = mpsc::unbounded_channel();
    let serve = Arc::new(Behind(Mutex::default(), calls));
    let (from, to) = tokio::io::split(other);
    let peer = Peer::new(from, to, config, serve.clone());
    let mut test = BufReader::new(one);
    test.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"a\"}\n")
        .await
        .unwrap();
    let call = handed.recv().await.unwrap();
    peer.notify("told", json!({"n": 0, "pad": "z".repeat(1000)}))
        .unwrap();
    tokio::time::sleep(Duration::from_millis(50)).await;
    call.answer(json!("kept"));
    for n in 1..5 {
        peer.notify("told", json!({"n": n, "pad": "z".repeat(1000)}))
            .unwrap();
    }
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert_eq!(said(&mut test).await["params"]["n"], json!(0));
    assert_eq!(said(&mut test).await["result"], json!("kept"));
    assert_eq!(said(&mut test).await["params"], json!({"gone": true}));
    assert_eq!(serve.0.lock().unwrap().len(), 4);
}

/// REQ-DAEMON-020 keeps every answer: a client that reads none is not asked for more of them than
/// are bounded, and is heard again once it reads.
#[tokio::test]
async fn no_more_is_read_of_an_end_that_reads_none_of_its_answers() {
    let mut config = PeerConfig::SESSION;
    config.unread = Some(4000);
    let (one, other) = duplex(256);
    let (calls, mut handed) = mpsc::unbounded_channel();
    let (from, to) = tokio::io::split(other);
    let _peer = Peer::new(from, to, config, Arc::new(Handed(calls)));
    tokio::spawn(async move {
        while let Some(call) = handed.recv().await {
            call.answer(json!("z".repeat(1000)));
        }
    });
    let (from, mut to) = tokio::io::split(one);
    let asked = Arc::new(std::sync::atomic::AtomicUsize::new(0));
    let counts = asked.clone();
    let asks = tokio::spawn(async move {
        for id in 0..200 {
            let line = format!("{{\"jsonrpc\":\"2.0\",\"id\":{id},\"method\":\"a\"}}\n");
            to.write_all(line.as_bytes()).await.unwrap();
            counts.store(id, std::sync::atomic::Ordering::Relaxed);
        }
        to
    });
    tokio::time::sleep(Duration::from_millis(300)).await;
    let taken = asked.load(std::sync::atomic::Ordering::Relaxed);
    assert!((4..50).contains(&taken), "{taken} were taken");
    let mut from = BufReader::new(from);
    for id in 0..200 {
        let mut line = String::new();
        let read = timeout(SOON, from.read_line(&mut line)).await;
        read.unwrap().unwrap();
        let said: Value = serde_json::from_str(&line).unwrap();
        assert_eq!(said["id"], json!(id));
    }
    asks.await.unwrap();
}

#[tokio::test]
async fn flushing_writes_what_waits_and_nothing_after_it() {
    let (one, peer, _handed) = raw(PeerConfig::SESSION);
    peer.notify("a", json!({})).unwrap();
    peer.flush_then_close();
    let _ = peer.notify("b", json!({}));
    let mut all = String::new();
    timeout(SOON, BufReader::new(one).read_to_string(&mut all))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(
        all,
        "{\"jsonrpc\":\"2.0\",\"method\":\"a\",\"params\":{}}\n"
    );
}

/// asyncapi.yaml, Lines: a line of the longest length is taken, and those whole ahead of one too
/// long are carried out before the session closes.
#[tokio::test]
async fn the_longest_line_is_taken_and_what_is_ahead_of_a_longer_one_carried_out() {
    assert_eq!(line::longest::SESSION, 33_554_432 + 1);
    let mut config = PeerConfig::SESSION;
    config.longest = 256;
    let (mut one, peer, mut handed) = raw(config);
    let call = |long: usize| {
        let bare = r#"{"jsonrpc":"2.0","method":"a","params":{"p":""}}"#;
        let pad = "p".repeat(long - bare.len() - 1);
        format!(
            "{}\n",
            bare.replace(r#""p":"""#, &format!(r#""p":"{pad}""#))
        )
    };
    assert_eq!(call(256).len(), 256);
    // In one write, so that one read may find all three.
    let all = [call(256), call(100), call(257)].concat();
    one.write_all(all.as_bytes()).await.unwrap();
    timeout(SOON, peer.closed()).await.unwrap();
    let mut taken = Vec::new();
    while let Ok(call) = handed.try_recv() {
        taken.push(call.params["p"].as_str().unwrap().len());
    }
    assert_eq!(taken, [207, 51]);
}

/// asyncapi.yaml, Lines: what is more than a line may carry is refused in words, or dropped where
/// nobody waits for it, and the session goes on.
#[tokio::test]
async fn what_is_too_large_is_refused_in_words_and_the_session_goes_on() {
    let mut config = PeerConfig::SESSION;
    config.longest = 256;
    let (asks, _answers, mut handed) = pair(config);
    let large = || json!({"p": "x".repeat(300)});
    let refused = |why| CallError::Refused(Fault::new(code::TOO_LARGE, why));

    let why = asks.call("large", large()).await.unwrap_err();
    assert_eq!(why, refused("That is more than a call here may carry."));
    asks.notify("large", large()).unwrap();

    let mut asked = asks.request("one", json!({})).unwrap();
    let call = timeout(SOON, handed.recv()).await.unwrap().unwrap();
    assert_eq!(call.method, "one", "nothing too large was sent");
    call.answer(large());
    let why = timeout(SOON, asked.wait()).await.unwrap().unwrap_err();
    assert_eq!(why, refused("That is more than an answer here may carry."));

    let mut asked = asks.request("two", json!({})).unwrap();
    handed.recv().await.unwrap().answer(json!(2));
    assert_eq!(timeout(SOON, asked.wait()).await.unwrap(), Ok(json!(2)));
}

/// An error out of shape settles the call it answers all the same, and text goes out as itself.
#[tokio::test]
async fn an_answer_out_of_shape_still_settles_its_call() {
    let (one, peer, _handed) = raw(PeerConfig::SESSION);
    let mut test = BufReader::new(one);
    for (error, read) in [
        ("3", Fault::new(code::INTERNAL, "")),
        (
            r#"{"code":"x","message":4,"data":[]}"#,
            Fault::new(code::INTERNAL, ""),
        ),
    ] {
        let mut asked = peer.request("a", json!({"name": "日本"})).unwrap();
        let mut line = String::new();
        test.read_line(&mut line).await.unwrap();
        assert!(line.contains("日本"), "{line}");
        let id = serde_json::from_str::<Value>(&line).unwrap()["id"].clone();
        let answer = format!("{{\"jsonrpc\":\"2.0\",\"id\":{id},\"error\":{error}}}\n");
        test.write_all(answer.as_bytes()).await.unwrap();
        let answered = timeout(SOON, asked.wait()).await.unwrap();
        assert_eq!(answered, Err(CallError::Refused(read)), "{error}");
    }
}

/// An end that serves nothing refuses each call by its method, and a pipe that fails says why.
#[tokio::test]
async fn an_end_that_serves_nothing_says_so_and_a_pipe_that_fails_says_why() {
    let (one, other) = duplex(1 << 16);
    let (from, to) = tokio::io::split(other);
    let _peer = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
    let mut test = BufReader::new(one);
    test.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"a\"}\n")
        .await
        .unwrap();
    let refused = json!({"code": -32601, "message": "There is no method a."});
    assert_eq!(said(&mut test).await["error"], refused);

    struct Fails;
    impl tokio::io::AsyncRead for Fails {
        fn poll_read(
            self: std::pin::Pin<&mut Self>,
            _: &mut std::task::Context<'_>,
            _: &mut tokio::io::ReadBuf<'_>,
        ) -> std::task::Poll<std::io::Result<()>> {
            std::task::Poll::Ready(Err(std::io::Error::other("the carrier went")))
        }
    }
    let (to, _kept) = duplex(1 << 16);
    let peer = Peer::new(Fails, to, PeerConfig::SESSION, Arc::new(Nothing));
    timeout(SOON, peer.closed()).await.unwrap();
    assert_eq!(peer.why().as_deref(), Some("the carrier went"));
}
