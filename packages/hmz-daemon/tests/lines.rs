//! What a session is said and answers a line at a time: asyncapi.yaml, Lines, over the daemon's own
//! socket.

mod common;

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::time::{Duration, Instant};

use common::{IsolatedEnv, RpcClient};
use serde_json::{Value, json};

/// The bytes a line may have at most, its line feed aside.
const LONGEST: usize = 33_554_432;

fn client(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

/// A session that said its hello, which writes what bytes a test has.
fn session(env: &IsolatedEnv) -> (UnixStream, BufReader<UnixStream>) {
    let mut stream = UnixStream::connect(env.sock()).unwrap();
    let within = Some(Duration::from_secs(60));
    stream.set_read_timeout(within).unwrap();
    let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
    let hello = call("hello", "session.hello", &hello);
    stream.write_all((hello + "\n").as_bytes()).unwrap();
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    assert_eq!(said(&mut reader)["id"], "hello");
    (stream, reader)
}

fn call(id: &str, method: &str, params: &Value) -> String {
    json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}).to_string()
}

fn said(reader: &mut BufReader<UnixStream>) -> Value {
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    serde_json::from_str(&line).unwrap_or_else(|why| panic!("{why}: {line:?}"))
}

/// A line that is no JSON is refused with no id and the session goes on: one of nothing at all, one
/// that is no text, and one of a number JSON has none of.
#[test]
fn a_line_that_is_no_json_is_refused_whatever_it_is() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let (mut stream, mut reader) = session(&env);
    let number = br#"{"jsonrpc": "2.0", "id": 1, "method": "hosts.list", "params": {"a": NaN}}"#;
    for line in [&b""[..], b"\xff\xfe", number] {
        stream.write_all(&[line, b"\n"].concat()).unwrap();
        let refused = json!({"code": -32700, "message": "Send JSON."});
        let refused = json!({"jsonrpc": "2.0", "id": null, "error": refused});
        assert_eq!(said(&mut reader), refused, "{line:?}");
    }
    let asked = call("after", "hosts.list", &json!({}));
    stream.write_all((asked + "\n").as_bytes()).unwrap();
    let after = said(&mut reader);
    assert_eq!(after["id"], "after");
    assert!(after.get("result").is_some(), "{after}");
}

/// A line as long as one may be is a call like any other.
#[test]
fn the_longest_line_is_taken() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let (mut stream, mut reader) = session(&env);
    let mut line = call("long", "hosts.list", &json!({})).into_bytes();
    line.resize(LONGEST, b' ');
    line.push(b'\n');
    stream.write_all(&line).unwrap();
    let answered = said(&mut reader);
    assert_eq!(answered["id"], "long");
    assert!(answered.get("result").is_some(), "{answered}");
}

/// A call that came whole ahead of a line too long is carried out, though the session ends there.
#[test]
fn what_came_ahead_of_a_line_too_long_is_carried_out() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let (mut stream, _reader) = session(&env);
    let here = env.workspace.canonicalize().unwrap();
    let asked = json!({"workspace": here});
    let mut lines = call("ahead", "workspaces.add", &asked).into_bytes();
    lines.push(b'\n');
    lines.resize(lines.len() + LONGEST + 1, b' ');
    // The daemon closes before it has read it all.
    let _ = stream.write_all(&lines);
    let mut other = client(&env);
    let until = Instant::now() + Duration::from_secs(20);
    loop {
        let listed = other.does("workspaces.list", json!({}));
        let mut all = listed["workspaces"].as_array().unwrap().iter();
        if all.any(|one| one["path"] == json!(here)) {
            break;
        }
        assert!(Instant::now() < until, "{listed}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// asyncapi.yaml, Lines: text is written as it is, in UTF-8, and not by its escapes.
#[test]
fn text_is_answered_as_itself() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let (mut stream, mut reader) = session(&env);
    let named = "\u{fc}ber \u{6f22}\u{5b57} \u{1f600}";
    let at = env.workspace.canonicalize().unwrap().join(named);
    std::fs::create_dir(&at).unwrap();
    let asked = call("add", "workspaces.add", &json!({"workspace": at}));
    stream.write_all((asked + "\n").as_bytes()).unwrap();
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    assert!(line.contains(named), "{line}");
    let answered: Value = serde_json::from_str(&line).unwrap();
    assert_eq!(answered["result"]["kept"], json!(at));
}

/// `rpc.discover` answers openrpc.json, every part of it.
#[test]
fn the_document_is_answered_whole() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let whole = include_str!("../../../protocol/daemon/openrpc.json");
    let whole: Value = serde_json::from_str(whole).unwrap();
    let answered = client(&env).does("rpc.discover", json!({}));
    assert!(answered == whole);
}

/// Parameters are held to the types the document says: an integer is written as one, and is no
/// truth value. Every one the method does not take is named, in the order they came.
#[test]
fn parameters_are_of_the_types_the_document_says() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    for (params, why) in [
        (
            r#"{"handle": "h", "offset": 0.0, "length": 1}"#,
            "files.read takes offset as integer.",
        ),
        (
            r#"{"handle": "h", "offset": true, "length": 1}"#,
            "files.read takes offset as integer.",
        ),
        (
            r#"{"y": 1, "handle": "h", "x": 2, "offset": 0, "length": 1}"#,
            "files.read takes no y, x.",
        ),
    ] {
        // As it is written, which a value of it need not keep.
        let line = r#"{"jsonrpc": "2.0", "id": "typed", "method": "files.read", "params": "#;
        client.send_raw(&format!("{line}{params}}}"));
        let said = client.read_json();
        let refused = json!({"code": -32602, "message": why});
        assert_eq!(said["error"], refused, "{params}");
    }
}
