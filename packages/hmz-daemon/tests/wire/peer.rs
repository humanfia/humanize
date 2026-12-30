//! The peer against the framing and call rules of the four JSON-RPC wires it carries.

use std::io;
use std::pin::Pin;
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll};
use std::time::Duration;

use hmz_daemon::wire::peer::{CallError, Closed, Nothing};
use hmz_daemon::wire::{Call, Fault, Peer, PeerConfig, Serve, fault::code};
use serde_json::{Value, json};
use tokio::io::{
    AsyncBufReadExt, AsyncReadExt, AsyncWrite, AsyncWriteExt, BufReader, DuplexStream, duplex,
};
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
        ("", code::PARSE),
        (
            r#"{"jsonrpc":"2.0","id":1,"method":"a","params":{"b":NaN}}"#,
            code::PARSE,
        ),
        (r#"{"jsonrpc":"2.0"}"#, code::INVALID_REQUEST),
    ] {
        test.write_all(format!("{line}\n").as_bytes())
            .await
            .unwrap();
        let answer = said(&mut test).await;
        assert_eq!(answer["error"]["code"], json!(code), "{line}");
        assert_eq!(answer["id"], Value::Null, "{line}");
        assert!(answer["error"]["data"]["kind"].is_string(), "{line}");
    }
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
    let why = "That is more than an answer here may carry.";
    assert_eq!(
        (
            &answer["id"],
            &answer["error"]["code"],
            &answer["error"]["message"]
        ),
        (&json!(1), &json!(413), &json!(why))
    );
    // And the session goes on.
    test.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"a\"}\n")
        .await
        .unwrap();
    handed.recv().await.unwrap().answer(json!("z"));
    assert_eq!(said(&mut test).await["result"], json!("z"));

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
    // What follows on any of those dropped is dropped too.
    assert_eq!(peer.falls(), 1);
    for (falls, n) in [(0, 5), (1, 6)] {
        peer.notify_since(falls, "told", json!({"n": n})).unwrap();
    }
    assert_eq!(said(&mut test).await["params"], json!({"n": 6}));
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

/// Lines, of every wire here: a call too long for a line is refused where it is made and nothing
/// of it is sent, and a notification too long is let go of; what is sent next goes on.
#[tokio::test]
async fn what_is_too_long_for_a_line_is_never_sent() {
    let mut config = PeerConfig::SESSION;
    config.longest = 256;
    let (one, peer, _handed) = raw(config);
    let mut test = BufReader::new(one);
    let long = json!({"pad": "é".repeat(100), "more": "z".repeat(100)});
    let Err(CallError::Refused(fault)) = peer.request("a", long.clone()) else {
        panic!("it was sent");
    };
    assert_eq!(
        (fault.code, fault.message.as_str()),
        (413, "That is more than a call here may carry.")
    );
    assert_eq!(peer.notify("b", long), Ok(()));
    assert_eq!(peer.traffic(), (0, 0));
    peer.notify("c", json!({"pad": "é"})).unwrap();
    // The first there is, with nothing escaped that need not be.
    let mut line = String::new();
    let read = timeout(SOON, test.read_line(&mut line)).await;
    read.unwrap().unwrap();
    let expected = "{\"jsonrpc\":\"2.0\",\"method\":\"c\",\"params\":{\"pad\":\"é\"}}\n";
    assert_eq!(line, expected);
}

/// JSON-RPC: a call answered with an error that is no error object has failed all the same.
#[tokio::test]
async fn an_error_that_is_none_is_an_internal_one() {
    let (one, peer, _handed) = raw(PeerConfig::SESSION);
    let mut test = BufReader::new(one);
    for error in [json!("no"), json!(3), json!([]), json!({}), json!(false)] {
        let mut pending = peer.request("a", json!({})).unwrap();
        let id = said(&mut test).await["id"].clone();
        let answer = json!({"jsonrpc": "2.0", "id": id, "error": error});
        test.write_all(format!("{answer}\n").as_bytes())
            .await
            .unwrap();
        let answered = timeout(SOON, pending.wait()).await;
        let answered = answered.unwrap_or_else(|_| panic!("{error} answers nothing"));
        let refused = Err(CallError::Refused(Fault::new(code::INTERNAL, "")));
        assert_eq!(answered, refused, "{error}");
    }
}

/// Lines: those that came whole ahead of one too long, in one read with it, are carried out.
#[tokio::test]
async fn what_came_whole_ahead_of_a_line_too_long_is_handed_on() {
    let mut config = PeerConfig::SESSION;
    config.longest = 64;
    let (mut one, peer, mut handed) = raw(config);
    let mut all = String::new();
    for id in 0..3 {
        let line = format!("{{\"jsonrpc\":\"2.0\",\"id\":{id},\"method\":\"a\"}}\n");
        all.push_str(&line);
    }
    all.push_str(&"x".repeat(65));
    one.write_all(all.as_bytes()).await.unwrap();
    timeout(SOON, peer.closed()).await.unwrap();
    for id in 0..3 {
        let call = timeout(SOON, handed.recv()).await.unwrap().unwrap();
        assert_eq!(call.id, Some(json!(id)));
    }
}

/// JSON-RPC: an end that serves nothing answers a call -32601, rather than leave it waiting.
#[tokio::test]
async fn an_end_that_serves_nothing_has_no_method() {
    let (_asks, answers, _handed) = pair(PeerConfig::SESSION);
    let mut pending = answers.request("a.b", json!({})).unwrap();
    let answered = timeout(SOON, pending.wait()).await;
    let none = Fault::new(code::METHOD_NOT_FOUND, "There is no method a.b.");
    assert_eq!(answered.expect("it waits"), Err(CallError::Refused(none)));
}

/// Lines: one of exactly the longest is read, its line feed among it, and one byte more is not,
/// wherever it is cut as it comes; those ahead of it are read all the same.
#[tokio::test]
async fn the_longest_line_is_read_and_no_longer_one() {
    use hmz_daemon::wire::line::{Read, next};
    for held in [1, 3, 8, 64] {
        let mut from = BufReader::with_capacity(held, b"a\n\n1234567\n12345678\n".as_slice());
        for line in [b"a".as_slice(), b"", b"1234567"] {
            let read = next(&mut from, 8, true).await.unwrap();
            assert_eq!(read, Read::Line(line.to_vec()), "{held}");
        }
        assert_eq!(next(&mut from, 8, true).await.unwrap(), Read::TooLong);
        assert_eq!(next(&mut from, 8, true).await.unwrap(), Read::End);
    }
}

/// What serves an end may hold that end itself, as a session of the daemon does: once the session
/// has closed neither keeps the other, whichever end closed it.
#[tokio::test]
async fn an_end_that_closed_lets_go_of_what_served_it() {
    #[derive(Default)]
    struct Holds(std::sync::OnceLock<Peer>);
    impl Serve for Holds {
        fn serve(&self, _: Call) {}
    }
    for theirs in [true, false] {
        let (one, other) = tokio::io::duplex(1 << 16);
        let holds = Arc::new(Holds::default());
        let held = Arc::downgrade(&holds);
        let (from, to) = tokio::io::split(one);
        let peer = Peer::new(from, to, PeerConfig::SESSION, holds.clone());
        assert!(holds.0.set(peer.clone()).is_ok());
        drop(holds);
        if theirs {
            drop(other);
        } else {
            peer.close();
        }
        timeout(SOON, peer.closed()).await.unwrap();
        drop(peer);
        let goes = async {
            while held.strong_count() > 0 {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let gone = timeout(SOON, goes).await;
        assert!(gone.is_ok(), "it is held for good, theirs: {theirs}");
    }
}

/// A pipe nobody reads any more, which says so once it is written to.
struct Broken(mpsc::UnboundedSender<()>);

impl AsyncWrite for Broken {
    fn poll_write(self: Pin<&mut Self>, _: &mut Context<'_>, _: &[u8]) -> Poll<io::Result<usize>> {
        let _ = self.0.send(());
        Poll::Ready(Err(io::ErrorKind::BrokenPipe.into()))
    }

    fn poll_flush(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }

    fn poll_shutdown(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<io::Result<()>> {
        Poll::Ready(Ok(()))
    }
}

/// An end that has written to one that is gone, and what is left to read of that one.
async fn unwritable() -> (DuplexStream, Peer, mpsc::UnboundedReceiver<Call>) {
    let (theirs, from) = duplex(1 << 16);
    let (calls, handed) = mpsc::unbounded_channel();
    let (broke, mut breaks) = mpsc::unbounded_channel();
    let serve = Arc::new(Handed(calls));
    let peer = Peer::new(from, Broken(broke), PeerConfig::SESSION, serve);
    peer.notify("lost", json!({})).unwrap();
    breaks.recv().await.unwrap();
    for _ in 0..10 {
        tokio::task::yield_now().await;
    }
    (theirs, peer, handed)
}

/// REQ-DAEMON-039: what a runner says last is what its notice is made of.
#[tokio::test(start_paused = true)]
async fn what_an_end_said_last_is_taken_by_one_that_cannot_write_to_it() {
    let (mut theirs, peer, mut handed) = unwritable().await;
    // Whoever has something to ask looks for another by that, and is refused by this one.
    assert!(peer.is_closed());
    let unsent = peer.call("status", json!({})).await;
    assert_eq!(unsent, Err(CallError::Unsent));
    assert_eq!(peer.notify("lost", json!({})), Err(Closed));
    let last = concat!(
        r#"{"jsonrpc":"2.0","id":1,"method":"unanswerable"}"#,
        "\n",
        r#"{"jsonrpc":"2.0","method":"went","params":{"how":"done"}}"#,
        "\n",
    );
    theirs.write_all(last.as_bytes()).await.unwrap();
    drop(theirs);
    let last = handed.recv().await.expect("it is taken");
    assert_eq!(
        (&*last.method, &last.params["how"]),
        ("went", &json!("done"))
    );
    // At its end, and not after a while.
    timeout(Duration::from_millis(1), peer.closed())
        .await
        .unwrap();
    assert_eq!(peer.why().as_deref(), Some("broken pipe"));
    drop(last);
    assert!(handed.recv().await.is_none());
}

#[tokio::test(start_paused = true)]
async fn a_call_waits_no_longer_on_an_end_that_takes_nothing() {
    for answered in [true, false] {
        let (mut theirs, from) = duplex(1 << 16);
        let (to, taken) = duplex(1 << 16);
        let peer = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
        let mut asked = peer.request("status", json!({})).unwrap();
        let mut taken = BufReader::new(taken);
        assert_eq!(said(&mut taken).await["method"], "status");
        drop(taken);
        peer.notify("lost", json!({})).unwrap();
        for _ in 0..10 {
            tokio::task::yield_now().await;
        }
        if answered {
            let answer = json!({"jsonrpc": "2.0", "id": asked.id(), "result": 7});
            let answer = format!("{answer}\n");
            theirs.write_all(answer.as_bytes()).await.unwrap();
        }
        let outcome = timeout(Duration::from_millis(1_100), asked.wait()).await;
        let expected = if answered {
            Ok(json!(7))
        } else {
            Err(CallError::Closed)
        };
        assert_eq!(outcome.unwrap(), expected);
    }
}

#[tokio::test(start_paused = true)]
async fn an_end_that_takes_nothing_is_closed_soon_and_at_once_where_that_is_asked() {
    let (_theirs, peer, _handed) = unwritable().await;
    timeout(Duration::from_millis(1_100), peer.closed())
        .await
        .unwrap();
    let (_theirs, peer, _handed) = unwritable().await;
    let closes = timeout(Duration::from_millis(1), peer.closed()).await;
    assert!(closes.is_err(), "what it said last is not read");
    peer.close();
    timeout(Duration::from_millis(1), peer.closed())
        .await
        .unwrap();
}
