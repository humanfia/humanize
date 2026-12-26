//! Black-box tests of the files carried over a session.

mod common;
mod written;

use serde_json::json;

use written::{Home, carried, sent};

/// REQ-DAEMON-035: what is written in pieces, in order and as much as was declared, is whole.
#[test]
fn a_file_is_written_at_its_end_and_no_further_than_declared() {
    let home = Home::new().started();
    let mut client = home.client();
    let made = client.does("files.create", json!({"name": "e.hmzepic", "size": 5}));
    let handle = &made["handle"];
    let write = |offset: u64, data: &str| json!({"handle": handle, "offset": offset, "data": data});

    let early = client.call("files.write", write(3, "eHk="));
    assert_eq!(early["error"]["code"], 409);
    assert_eq!(early["error"]["message"], "Write at 0.");
    assert_eq!(
        client.does("files.write", write(0, "YWJj")),
        json!({"size": 3})
    );
    let again = client.call("files.write", write(0, "YWJj"));
    assert_eq!(again["error"]["message"], "Write at 3.");
    let past = client.call("files.write", write(3, "eHl6"));
    assert_eq!(past["error"]["code"], 413);
    let garbled = client.call("files.write", write(3, "not base64"));
    assert_eq!(garbled["error"]["code"], -32602);
    assert_eq!(
        client.does("files.write", write(3, "ZGU=")),
        json!({"size": 5})
    );
}

/// REQ-DAEMON-035: a handle is of the session that opened it alone, and of its own kind.
#[test]
fn a_handle_is_no_other_sessions() {
    let home = Home::new().started();
    let (mut one, mut other) = (home.client(), home.client());
    let handle = sent(&mut one, "a", b"abc");

    let asked = json!({"handle": handle, "offset": 3, "data": ""});
    let read = json!({"handle": handle, "offset": 0, "length": 1});
    for (method, params) in [
        ("files.write", asked.clone()),
        ("files.read", read.clone()),
        ("files.close", json!({"handle": handle})),
    ] {
        let said = other.call(method, params);
        assert_eq!(said["error"]["code"], 404);
        let why = format!("There is no file {handle}.");
        assert_eq!(said["error"]["message"], why);
    }
    // A write handle is not one to read.
    assert_eq!(one.call("files.read", read)["error"]["code"], 404);
    one.does("files.write", asked);
    assert_eq!(
        one.does("files.close", json!({"handle": handle})),
        json!({})
    );
    let gone = one.call("files.close", json!({"handle": handle}));
    assert_eq!(gone["error"]["code"], 404);
}

/// REQ-DAEMON-035: a handle ends with its session, and what it held is gone from the disk.
#[test]
fn a_handle_ends_with_its_session() {
    let home = Home::new().started();
    let files = home.env.tmp.path().join("cache/hmz/files");
    let held = || std::fs::read_dir(&files).map_or(0, Iterator::count);
    let mut client = home.client();
    sent(&mut client, "a", b"abc");
    assert_eq!(held(), 1);
    drop(client);
    let until = std::time::Instant::now() + std::time::Duration::from_secs(10);
    while held() > 0 {
        assert!(std::time::Instant::now() < until, "the file is still held");
        std::thread::sleep(std::time::Duration::from_millis(10));
    }
}

/// REQ-DAEMON-035: a handle a method took is gone, however that went.
#[test]
fn a_file_taken_ends_its_handle() {
    let home = Home::new().started();
    let mut client = home.client();
    let whole = sent(&mut client, "e.hmzepic", b"no bundle");
    let made = client.does("files.create", json!({"name": "e.hmzepic", "size": 5}));
    let partial = made["handle"].as_str().unwrap().to_owned();

    let refused = client.call("runs.import", json!({"handle": whole}));
    assert_eq!(refused["error"]["code"], 400);
    let refused = client.call("runs.import", json!({"handle": partial}));
    assert_eq!(refused["error"]["code"], 409);
    assert_eq!(refused["error"]["message"], "The file is not whole yet.");
    for handle in [whole, partial] {
        let gone = client.call("runs.import", json!({"handle": handle}));
        assert_eq!(gone["error"]["code"], 404);
    }
}

/// REQ-DAEMON-035: a file is read from anywhere in it, a piece at a time to its end.
#[test]
fn a_file_is_read_a_piece_at_a_time() {
    let home = Home::new();
    let epic = home.epic("20260102T000000.000Z-aaaaaa");
    let bytes: Vec<u8> = (0..70_001_u32).flat_map(u32::to_le_bytes).collect();
    let digest = epic.artifact("counted.bin", &bytes);
    let home = home.started();
    let mut client = home.client();
    let asked = json!({"name": "20260102T000000.000Z-aaaaaa", "digest": digest});
    let said = client.does("runs.artifact", asked);
    let handle = said["handle"].as_str().unwrap();

    assert_eq!(carried(&mut client, handle, 65_536), bytes);
    let asked = json!({"handle": handle, "offset": bytes.len() + 9, "length": 4});
    assert_eq!(
        client.does("files.read", asked),
        json!({"data": "", "eof": true})
    );
    // A read handle is not one to write, nor one a method takes.
    let asked = json!({"handle": handle, "offset": 0, "data": ""});
    assert_eq!(client.call("files.write", asked)["error"]["code"], 404);
    let taken = client.call("runs.import", json!({"handle": handle}));
    assert_eq!(taken["error"]["code"], 404);
    client.does("files.close", json!({"handle": handle}));
    // What was read in place is still there.
    assert!(epic.at.join("artifacts").join(digest).is_file());
}
