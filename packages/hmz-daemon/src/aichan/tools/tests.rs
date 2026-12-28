mod heard;

use std::sync::Mutex;
use std::time::Duration;

use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};

use super::*;
use crate::rpc::catalog;
use crate::session::lock;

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

/// The far end of her link: answers every call as it is told to, and keeps what it was asked.
struct Far {
    held: tempfile::TempDir,
    heard: Arc<Mutex<Vec<(String, Value)>>>,
}

impl Far {
    fn new(answers: impl Fn(&str) -> Value + Send + Sync + 'static) -> Self {
        let held = tempfile::tempdir().unwrap();
        let listener = UnixListener::bind(held.path().join("l")).unwrap();
        let heard: Arc<Mutex<Vec<(String, Value)>>> = Arc::default();
        let hears = Arc::clone(&heard);
        let answers = Arc::new(answers);
        tokio::spawn(async move {
            while let Ok((stream, _)) = listener.accept().await {
                tokio::spawn(answered(stream, Arc::clone(&answers), Arc::clone(&hears)));
            }
        });
        Self { held, heard }
    }

    fn link(&self, workspace: &str) -> Arc<Link> {
        let at = self.held.path().join("l");
        Arc::new(Link::new(at, workspace.to_owned()))
    }

    /// What it was asked since it was last asked this, but for the session itself.
    fn asked(&self) -> Vec<(String, Value)> {
        let mut heard = lock(&self.heard);
        let asked = std::mem::take(&mut *heard).into_iter();
        asked.filter(|one| one.0 != "session.hello").collect()
    }
}

/// Answers every call of one session to its end.
async fn answered(
    stream: UnixStream,
    answers: Arc<impl Fn(&str) -> Value>,
    hears: Arc<Mutex<Vec<(String, Value)>>>,
) {
    let (from, mut to) = stream.into_split();
    let mut lines = BufReader::new(from).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        let line: Value = serde_json::from_str(&line).unwrap();
        let method = line["method"].as_str().unwrap_or("").to_owned();
        let answer = answers(&method);
        lock(&hears).push((method, line["params"].clone()));
        let answer = json!({"jsonrpc": "2.0", "id": line["id"], "result": answer});
        let answer = format!("{answer}\n");
        to.write_all(answer.as_bytes()).await.unwrap();
    }
}

/// Has a tool called, which is answered at once or is not at all.
async fn called(link: &Arc<Link>, tool: &str, given: Value) -> Result<String, Failure> {
    let answer = tokio::time::timeout(Duration::from_secs(10), carried(link, tool, given)).await;
    answer.unwrap_or_else(|_| panic!("{tool} was never answered"))
}

/// REQ-DAEMON-001: her tools say the workspace of her scope where she names none, and at the
/// scope of the daemon none; and every call of hers goes over one session.
#[tokio::test]
async fn a_tool_works_in_the_workspace_of_her_scope() {
    let far = Far::new(|_| json!({}));
    let link = far.link("/w");
    for (tool, method) in [
        ("epics_list", "runs.list"),
        ("env_list", "hosts.env.list"),
        ("env_read", "hosts.env.read"),
        ("env_write", "hosts.env.write"),
        ("env_exec", "hosts.env.exec"),
        ("env_grep", "hosts.env.grep"),
    ] {
        for (named, of) in [(Value::Null, "/w"), (json!("/other"), "/other")] {
            let given = json!({"workspace": named, "slot": "chat:0a", "more": 1});
            assert_eq!(called(&link, tool, given).await.unwrap(), "{}");
            let whole = json!({"workspace": of, "slot": "chat:0a", "more": 1});
            assert_eq!(far.asked(), [(method.to_owned(), whole)]);
        }
    }
    let given = json!({"workspace": null, "limit": 3});
    called(&far.link(""), "epics_list", given).await.unwrap();
    let whole = json!({"limit": 3});
    assert_eq!(far.asked(), [("runs.list".to_owned(), whole)]);

    let far = Far::new(|_| json!({}));
    let link = far.link("/w");
    for _ in 0..3 {
        called(&link, "nous_list", json!({})).await.unwrap();
    }
    let hellos = lock(&far.heard).clone().into_iter();
    let hellos = hellos.filter(|one| one.0 == "session.hello");
    assert_eq!(hellos.count(), 1);
}

/// REQ-DAEMON-001: a call to what a host holds is made attached to it, which is let go of; and
/// one that holds nothing is asked no side question.
#[tokio::test]
async fn a_host_is_attached_to_for_one_call() {
    let far = Far::new(|method| match method {
        "epic.attach" => json!({"sub": "s1"}),
        "hosts.status" => json!({"epic": "", "chat": null}),
        _ => json!({}),
    });
    let link = far.link("/w");
    let given = json!({"workspace": null, "slot": "", "text": "hi"});
    called(&link, "say", given).await.unwrap();
    let asked = far.asked();
    let to = json!({"workspace": "/w", "slot": "", "replay": false});
    let wanted = [
        ("epic.attach", to),
        ("epic.say", json!({"text": "hi", "sub": "s1"})),
        ("epic.detach", json!({"sub": "s1"})),
    ];
    assert_eq!(
        asked,
        wanted.map(|(method, said)| (method.to_owned(), said))
    );

    let given = json!({"workspace": null, "slot": "exec:0a", "key": "k", "question": "?"});
    let why = called(&link, "ask_session", given).await.unwrap_err();
    let says = "The host exec:0a holds no epic to ask a session of.";
    assert_eq!((&*why.kind, &*why.message), ("LookupError", says));
    let asked: Vec<_> = far.asked().into_iter().map(|one| one.0).collect();
    assert_eq!(asked, ["hosts.status"]);
}

/// REQ-DAEMON-001: any method is called with all it was given, a null among it, and an answer
/// longer than she could read is cut and says so.
#[tokio::test]
async fn any_method_is_called_whole_and_a_long_answer_is_cut() {
    let far = Far::new(|method| match method {
        "settings.get" => json!("é".repeat(MOST + 7)),
        _ => json!({"a": [1]}),
    });
    let link = far.link("/w");
    let params = json!({"none": null, "some": {"of": null}});
    let given = json!({"method": "nous.set", "params": params});
    let answer = called(&link, "hmz_call", given).await.unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(&answer).unwrap(),
        json!({"a": [1]})
    );
    assert_eq!(far.asked(), [("nous.set".to_owned(), params)]);

    let given = json!({"workspace": null});
    let answer = called(&link, "settings_get", given).await.unwrap();
    let (told, cut) = answer.split_once('\n').unwrap();
    assert_eq!(told.chars().count(), MOST);
    assert_eq!(cut, "... cut: 7 more characters");
}

/// REQ-DAEMON-001: she is listed every method she may be able to call, what each does, and none
/// that no scope of hers reaches.
#[test]
fn what_no_scope_reaches_is_not_listed() {
    let listed = methods(&catalog().doc, "");
    let listed = listed.as_array().unwrap();
    let names: Vec<&str> = listed
        .iter()
        .map(|one| one["method"].as_str().unwrap())
        .collect();
    for one in listed {
        assert!(!one["summary"].as_str().unwrap().is_empty(), "{one}");
    }
    let mut never = 0;
    for (name, spec) in &catalog().methods {
        let reached = spec.reach_scope != "never";
        assert_eq!(names.contains(&&**name), reached, "{name}");
        never += usize::from(!reached);
    }
    assert!(never > 0 && !names.contains(&"secrets.list"));
    let some = methods(&catalog().doc, "env.");
    let some = some.as_array().unwrap().iter();
    assert!(some.clone().count() > 0);
    assert!(
        some.clone()
            .all(|one| one["method"].as_str().unwrap().starts_with("env."))
    );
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

/// REQ-DAEMON-001: an answer longer than a turn could hold is cut, and says by how much.
#[test]
fn a_long_answer_is_cut_and_says_so() {
    let whole = "\u{e9}".repeat(MOST);
    assert_eq!(told(json!(whole)), whole);
    let cut = told(json!(format!("{whole}abcde")));
    assert_eq!(cut, format!("{whole}\n... cut: 5 more characters"));
}
