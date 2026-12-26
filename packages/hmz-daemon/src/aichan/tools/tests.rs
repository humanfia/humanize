use std::sync::Mutex;
use std::time::Duration;

use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixListener;
use tokio::sync::Notify;

use super::*;
use crate::session::lock;

/// REQ-DAEMON-001: an answer longer than a turn could hold is cut, and says by how much.
#[test]
fn a_long_answer_is_cut_and_says_so() {
    let whole = "\u{e9}".repeat(MOST);
    assert_eq!(told(json!(whole)), whole);
    let cut = told(json!(format!("{whole}abcde")));
    assert_eq!(cut, format!("{whole}\n... cut: 5 more characters"));
}

/// REQ-DAEMON-001: the setting she is shown how to write is one `settings.set` takes.
#[test]
fn the_setting_she_is_shown_to_write_can_be_written() {
    let all = offered(Link::new("/nowhere/ai-0.sock".into(), String::new()));
    let takes = &all
        .iter()
        .find(|one| one.name == "settings_set")
        .unwrap()
        .parameters;
    let told = &takes["properties"]["values"]["description"];
    let (_, shown) = told.as_str().unwrap().split_once("e.g. ").unwrap();
    let shown: Map<String, Value> = serde_json::from_str(shown.trim_end_matches('.')).unwrap();
    assert!(!shown.is_empty());
    let spec = &crate::rpc::catalog().methods["settings.set"];
    crate::rpc::validate_params(spec, &shown).unwrap();
}

/// REQ-DAEMON-001: a tool that fails is answered with the kind of failure it was.
#[tokio::test]
async fn a_tool_that_fails_says_how() {
    let all = offered(Link::new("/nowhere/ai-0.sock".into(), String::new()));
    let of = |name: &str| all.iter().find(|one| one.name == name).unwrap();
    let why = of("settings_get").call.call(Map::new()).await;
    assert_eq!(why.unwrap_err().kind, "ConnectionError");
    let why = of("say").call.call(Map::new()).await;
    assert_eq!(why.unwrap_err().kind, "ValidationError");
}

/// A daemon at the far end of her link: what it was asked, a list for each session, and
/// whether that session is over.
#[derive(Default)]
struct Heard {
    sessions: Mutex<Vec<Vec<(String, Value)>>>,
    over: Notify,
}

impl Heard {
    /// What was asked in the only session there was, but its hello.
    fn asked(&self) -> Vec<(String, Value)> {
        let sessions = lock(&self.sessions);
        assert_eq!(sessions.len(), 1, "{sessions:?}");
        assert_eq!(sessions[0][0].0, "session.hello");
        sessions[0][1..].to_vec()
    }
}

/// What a daemon answers a method, or None where it refuses it.
type Answers = fn(&str) -> Option<Value>;

/// Her tools in the scope of the workspace `/w`, over a link to a daemon that answers each
/// method with what `answers` says of it, or refuses it.
fn linked(answers: Answers) -> (Vec<Tool>, Arc<Heard>, tempfile::TempDir) {
    let held = tempfile::tempdir().unwrap();
    let at = held.path().join("l");
    let listener = UnixListener::bind(&at).unwrap();
    let heard = Arc::new(Heard::default());
    let hears = heard.clone();
    tokio::spawn(async move {
        while let Ok((stream, _)) = listener.accept().await {
            let at = {
                let mut sessions = lock(&hears.sessions);
                sessions.push(Vec::new());
                sessions.len() - 1
            };
            let hears = hears.clone();
            tokio::spawn(async move {
                let (from, mut to) = stream.into_split();
                let mut lines = BufReader::new(from).lines();
                while let Ok(Some(line)) = lines.next_line().await {
                    let line: Value = serde_json::from_str(&line).unwrap();
                    let method = line["method"].as_str().unwrap().to_owned();
                    let mut answer = json!({"jsonrpc": "2.0", "id": line["id"]});
                    match answers(&method) {
                        Some(said) => answer["result"] = said,
                        None => answer["error"] = json!({"code": 403, "message": "no"}),
                    }
                    lock(&hears.sessions)[at].push((method, line["params"].clone()));
                    to.write_all(format!("{answer}\n").as_bytes())
                        .await
                        .unwrap();
                }
                hears.over.notify_one();
            });
        }
    });
    (offered(Link::new(at, "/w".to_owned())), heard, held)
}

async fn does(tools: &[Tool], name: &str, given: Value) -> Result<String, Failure> {
    let one = tools.iter().find(|one| one.name == name).unwrap();
    let given = given.as_object().unwrap().clone();
    Ok(one.call.call(given).await?.out)
}

/// REQ-DAEMON-001: a side question is asked of what the host she names holds, or with no slot
/// of the workspace's own, and its aside is left; one she may not leave is answered still.
#[tokio::test]
async fn a_side_question_is_of_what_its_host_holds() {
    let of_epic = |method: &str| match method {
        "hosts.status" => Some(json!({"epic": "e1", "chat": ""})),
        "btw.ask" => Some(json!({"answer": "because"})),
        _ => Some(json!({})),
    };
    let of_chat = |method: &str| match method {
        "hosts.status" => Some(json!({"epic": "", "chat": "c1"})),
        "btw.ask" => Some(json!({"answer": "because"})),
        "btw.leave" => None,
        _ => Some(json!({})),
    };
    let all: [(Answers, &str, &str); 3] = [
        (of_epic, "", ""),
        (of_epic, "exec:0a", "e1"),
        (of_chat, "chat:0a", "c1"),
    ];
    for (answers, slot, epic) in all {
        let (tools, heard, _at) = linked(answers);
        let given = json!({"slot": slot, "key": "a/1", "question": "why"});
        let said = does(&tools, "ask_session", given).await.unwrap();
        assert_eq!(said, "because");
        let aside = format!("ai-chan:{epic}:a/1");
        let asked = json!({
            "workspace": "/w", "epic": epic, "aside": aside, "to": "a/1", "question": "why",
        });
        let left = json!({"workspace": "/w", "aside": aside});
        let mut expected = vec![
            ("btw.ask".to_owned(), asked),
            ("btw.leave".to_owned(), left),
        ];
        if !slot.is_empty() {
            let to = json!({"workspace": "/w", "slot": slot});
            expected.insert(0, ("hosts.status".to_owned(), to));
        }
        assert_eq!(heard.asked(), expected);
    }
}

/// REQ-DAEMON-001: what a method is given whole reaches it whole, a null too, which is what
/// takes the graph of a nous away; a parameter of a tool left out says nothing.
#[tokio::test]
async fn a_null_said_of_a_method_reaches_it() {
    let (tools, heard, _at) = linked(|_| Some(json!({})));
    let graphless = json!({"name": "n", "graph": null});
    let given = json!({"method": "nous.set", "params": graphless});
    does(&tools, "hmz_call", given).await.unwrap();
    let given = json!({"name": "n", "values": {"graph": null}});
    does(&tools, "nous_set", given).await.unwrap();
    does(&tools, "usage", json!({"days": 3})).await.unwrap();
    let expected = [
        ("nous.set", graphless.clone()),
        ("nous.set", graphless),
        ("runs.usage", json!({"days": 3, "workspace": "/w"})),
    ];
    assert_eq!(heard.asked(), expected.map(|one| (one.0.to_owned(), one.1)));
}

/// REQ-DAEMON-001: every tool of hers goes over the one session her conversation opened, which
/// is over once the conversation is.
#[tokio::test]
async fn her_session_is_opened_once_and_let_go_of() {
    let (tools, heard, _at) = linked(|_| Some(json!({})));
    assert!(lock(&heard.sessions).is_empty(), "opened for nothing");
    for name in ["overview", "epics_list", "nous_list", "settings_get"] {
        does(&tools, name, json!({})).await.unwrap();
    }
    assert_eq!(heard.asked().len(), 5);
    drop(tools);
    let over = tokio::time::timeout(Duration::from_secs(5), heard.over.notified());
    over.await.expect("it is closed with her conversation");
}
