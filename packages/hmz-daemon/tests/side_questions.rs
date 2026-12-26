//! Black-box tests of side questions, `btw.*` and `epic.aside`, over a harness driver of format 1
//! whose agent answers a prompt it does not know with the prompt.

mod common;

use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// A home with the double installed, a daemon in it, and one chat between its turns.
struct Home {
    client: RpcClient,
    workspace: String,
    slot: String,
    chat: String,
    sub: String,
    /// The session of the chat's assistant, as `<agent>/<n>`.
    key: String,
    /// Everything the chat's frontend was told.
    seen: Vec<Value>,
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let daemon = Some(env.spawn_foreground());
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        let source = double("harness");
        client.does("harnessdrivers.install", json!({ "source": source }));
        let workspace = env.workspace.to_string_lossy().into_owned();
        let given = json!({"workspace": workspace, "agent": "double/m:high", "task": "echo hi"});
        let started = client.does("chat.start", given);
        let text = |name: &str| started[name].as_str().unwrap().to_owned();
        let (slot, chat) = (text("slot"), text("chat"));
        let given = json!({"workspace": workspace, "slot": slot});
        let sub = client.does("epic.attach", given)["sub"]
            .as_str()
            .unwrap()
            .to_owned();
        let mut home = Self {
            client,
            workspace,
            slot,
            chat,
            sub,
            key: String::new(),
            seen: Vec::new(),
            daemon,
            env,
        };
        let opened = home.until("session", |one| one["type"] == "opened");
        home.key = opened["key"].as_str().unwrap().to_owned();
        home.until("wait for the next line", |one| {
            one["type"] == "asked" && one["mode"] == "listen"
        });
        home
    }

    /// Waits for a message of the chat, reading past every other.
    fn until(&mut self, what: &str, is: impl Fn(&Value) -> bool) -> Value {
        let until = Instant::now() + Duration::from_secs(10);
        while Instant::now() < until {
            let Some(said) = self.client.next() else {
                break;
            };
            if said["params"]["sub"] == json!(self.sub) {
                let said = said["params"]["message"].clone();
                self.seen.push(said.clone());
                if is(&said) {
                    return said;
                }
            }
        }
        panic!("no {what} came: {:#?}", self.seen);
    }

    /// What `btw.ask` is asked with of the chat's assistant.
    fn question(&self, aside: &str, question: &str) -> Value {
        json!({
            "workspace": self.workspace, "chat": self.chat, "aside": aside, "to": self.key,
            "question": question,
        })
    }

    fn listed(&mut self) -> Value {
        let about = json!({"workspace": self.workspace, "chat": self.chat});
        self.client.does("btw.list", about)["asides"].take()
    }

    /// The parameters of every call of a method the double's processes were told, but for the
    /// session beside the chat that gives it a title.
    fn heard(&self, method: &str) -> Vec<Value> {
        let at = self.env.data.join("hmz/harnessdrivers/double/heard.jsonl");
        let said = std::fs::read_to_string(at).unwrap();
        let said: Vec<Value> = said
            .lines()
            .map(|one| serde_json::from_str(one).unwrap())
            .collect();
        let is_title = |one: &&Value| {
            let name = one["params"]["agent"]["name"].as_str();
            name.is_some_and(|name| name.starts_with("title-"))
        };
        let titles = said.iter().filter(is_title);
        let titles: Vec<&Value> = titles.map(|one| &one["params"]["session_id"]).collect();
        said.iter()
            .filter(|one| one["method"] == method)
            .map(|one| &one["params"])
            .filter(|one| !titles.contains(&&one["session_id"]))
            .cloned()
            .collect()
    }

    /// Asks something of the chat's frontend.
    fn asks(&mut self, method: &str, mut said: Value) -> Value {
        said["sub"] = json!(self.sub);
        self.client.call(method, said)
    }

    /// How many directories side conversations have of their own.
    fn scratches(&self) -> usize {
        let found = std::fs::read_dir(self.env.state.join("hmz/asides"));
        found.map_or(0, Iterator::count)
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        let hosts = self.env.runtime().join("hmz/hosts");
        for one in std::fs::read_dir(hosts).into_iter().flatten().flatten() {
            if one.path().extension().is_none_or(|kind| kind != "json") {
                continue;
            }
            let said = std::fs::read_to_string(one.path()).unwrap_or_default();
            let said: Value = serde_json::from_str(&said).unwrap_or_default();
            if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
                let pid = nix::unistd::Pid::from_raw(pid as i32);
                let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
        self.daemon.take();
    }
}

fn eventually(what: &str, is: impl Fn() -> bool) {
    let until = Instant::now() + Duration::from_secs(10);
    while !is() {
        assert!(Instant::now() < until, "{what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn refused(answer: &Value) -> (i64, &str) {
    let error = &answer["error"];
    let message = error["message"].as_str();
    (error["code"].as_i64().expect("a refusal"), message.unwrap())
}

/// `btw.ask`, `btw.list`, `btw.leave`: a side question of a chat is answered by a fork of its
/// session that writes nothing, later ones go on in it, and the chat never hears of any.
#[test]
fn a_chat_is_asked_beside_itself() {
    let mut home = Home::new();
    assert_eq!(home.listed(), json!([]));
    let own = home.heard("session.open")[0]["session_id"].clone();

    let asked = home.question("a", "  what\nnow? ");
    let answer = home.client.does("btw.ask", asked);
    let expected = json!({
        "aside": "a", "to": home.key, "question": "what now?", "answer": answer["answer"],
    });
    assert_eq!(answer, expected);
    let said = answer["answer"].as_str().unwrap();
    assert!(said.starts_with("You are now a read-only side copy of the flow session"));
    assert!(
        said.ends_with("<user_question>\nwhat now?\n</user_question>"),
        "{said}"
    );
    let opened = home.heard("session.open");
    assert_eq!(opened.len(), 2);
    assert_eq!(opened[1]["fork_of"], own);
    assert_eq!(opened[1]["sessions"], opened[0]["sessions"]);
    assert_eq!(opened[1]["placement"], opened[0]["placement"]);
    assert_eq!(opened[1]["permission"]["preset"], json!("read-only"));

    let again = home.question("a", "and then?");
    let again = home.client.does("btw.ask", again);
    let said = "<user_question>\nand then?\n</user_question>";
    assert_eq!(again["answer"], json!(said));
    assert_eq!(home.heard("session.open").len(), 2);
    let listed = json!([
        {"aside": "a", "to": home.key, "question": "", "said": [answer, again]},
    ]);
    assert_eq!(home.listed(), listed);

    // The chat goes on, having been told nothing: its next record follows its last.
    let last = home.seen.iter().filter_map(|one| one["seq"].as_u64()).max();
    let given = json!({"workspace": home.workspace, "slot": home.slot, "text": "echo on"});
    home.client.does("chat.say", given);
    let next = home.until("record", |one| one["seq"].is_u64());
    assert_eq!(next["seq"].as_u64(), last.map(|one| one + 1), "{next}");

    let left = json!({"workspace": home.workspace, "aside": "a"});
    assert_eq!(home.client.does("btw.leave", left), json!({}));
    assert_eq!(home.listed(), json!([]));
    let closed = home.heard("session.close");
    assert_eq!(closed[0]["session_id"], opened[1]["session_id"]);
    assert_eq!(home.scratches(), 0);
}

/// `btw.ask`: a chat that has folded away is asked on the workspace's own host, from a copy of
/// the conversation it kept.
#[test]
fn a_chat_that_ended_is_asked_from_what_it_kept() {
    let mut home = Home::new();
    let given = json!({"workspace": home.workspace, "slot": home.slot, "text": ""});
    home.client.does("chat.say", given);
    home.until("end", |one| one["type"] == "ended");
    let sub = json!({"sub": home.sub});
    home.client.does("epic.detach", sub);
    let until = Instant::now() + Duration::from_secs(10);
    while home.client.does("hosts.list", json!({}))["held"] != json!([]) {
        assert!(Instant::now() < until, "the chat's host goes");
        std::thread::sleep(Duration::from_millis(50));
    }

    let asked = home.question("a", "why?");
    let answer = home.client.does("btw.ask", asked);
    assert!(
        answer["answer"]
            .as_str()
            .unwrap()
            .contains("read-only side copy")
    );
    let opened = home.heard("session.open");
    let kept = &opened[1]["carry_on"];
    assert_eq!(kept["harness"], json!("double"), "{:#}", opened[1]);
    let named = kept["id"].as_str().unwrap();
    let own = opened[0]["session_id"].as_str().unwrap();
    assert_eq!(named, format!("conversation-{}", &own[..8]));
    let at = format!("{}/double", opened[0]["sessions"].as_str().unwrap());
    assert_eq!(kept["at"], json!(at));
    assert_eq!(opened[1]["permission"]["preset"], json!("read-only"));
    assert_eq!(home.scratches(), 1);

    let mut other = home.question("b", "why?");
    other["to"] = json!("nobody/1");
    let other = home.client.call("btw.ask", other);
    let why = format!("{} opened no session nobody/1.", home.chat);
    assert_eq!(refused(&other), (404, &*why));

    home.client
        .does("btw.leave", json!({"workspace": home.workspace}));
    eventually("its own directory goes with it", || home.scratches() == 0);
}

/// `btw.ask`: 400 for what is no session, 404 for an epic or a session there is none of, and
/// 409 with what the harness said of a turn that failed.
#[test]
fn a_side_question_of_nothing_is_refused() {
    let mut home = Home::new();
    let (chat, key) = (home.chat.clone(), home.key.clone());
    let mut asks = |name: &str, value: Value| {
        let mut asked = home.question("a", "q");
        asked[name] = value;
        home.client.call("btw.ask", asked)
    };
    let why = "A side question is asked of a session, as <agent>/<n>.";
    assert_eq!(refused(&asks("to", json!("coder"))), (400, why));
    let why = "There is no epic nothing.";
    assert_eq!(refused(&asks("chat", json!("nothing"))), (404, why));
    let why = format!("{} opened no session critic/1.", chat);
    assert_eq!(refused(&asks("to", json!("critic/1"))), (404, &*why));
    let view = json!({
        "workspace": home.workspace, "aside": "a", "to": key, "question": "q",
    });
    let why = format!("{} has no conversation to ask", key);
    assert_eq!(refused(&home.client.call("btw.ask", view)), (404, &*why));
    assert_eq!(home.listed(), json!([]));
}

/// `epic.aside`, `epic.unaside`: a frontend's own side conversations, open to no other and
/// closed with it, and what is refused with 409.
#[test]
fn a_frontend_opens_and_asks_side_conversations() {
    let mut home = Home::new();
    let key = home.key.clone();
    for (said, why) in [
        (
            json!({}),
            "an aside is about a conversation, or asks an agent",
        ),
        (
            json!({"key": "nobody/1"}),
            "nobody/1 has no conversation to ask",
        ),
        (json!({"side": "s9", "prompt": "hi"}), "no aside s9 is open"),
        (
            json!({"runs": "nonsense"}),
            "nonsense is not an agent that can be made here",
        ),
    ] {
        assert_eq!(refused(&home.asks("epic.aside", said)), (409, why));
    }
    let closes = home.asks("epic.unaside", json!({"side": "s1"}));
    assert_eq!(refused(&closes), (409, "no aside s1 is open"));

    let opened = home.asks("epic.aside", json!({"key": key}));
    assert_eq!(opened["result"], json!({"side": "s1", "forked": false}));
    let opened = home.asks("epic.aside", json!({"runs": "double/m:low", "cwd": "/"}));
    assert_eq!(opened["result"], json!({"side": "s2", "forked": false}));
    assert_eq!(home.scratches(), 2);
    let sessions = home.heard("session.open");
    assert!(sessions[1]["sessions"] != sessions[0]["sessions"]);
    assert_eq!(sessions[2]["placement"]["workdir"], json!("/"));
    let turn = json!({"side": "s2", "prompt": "echo  yes "});
    assert_eq!(
        home.asks("epic.aside", turn)["result"],
        json!({"answer": "yes"})
    );
    let turn = json!({"side": "s2", "prompt": "fail HarnessUnrecoverable The CLI said no."});
    assert_eq!(
        refused(&home.asks("epic.aside", turn)),
        (409, "The CLI said no.")
    );

    // Another frontend has none of them.
    let given = json!({"workspace": home.workspace, "slot": home.slot});
    let other = home.client.does("epic.attach", given)["sub"].clone();
    let turn = json!({"sub": other, "side": "s2", "prompt": "echo no"});
    let turn = home.client.call("epic.aside", turn);
    assert_eq!(refused(&turn), (409, "no aside s2 is open"));

    assert_eq!(
        home.asks("epic.unaside", json!({"side": "s1"}))["result"],
        json!({})
    );
    assert_eq!(home.scratches(), 1);
    home.asks("epic.detach", json!({}));
    eventually("the rest close with their frontend", || {
        home.scratches() == 0
    });
}

/// `epic.board`, `epic.unsay`, `epic.say`: 409 for a run with no board, for a line that is not
/// waiting, and for one said to a chat other than by `chat.say`.
#[test]
fn a_chat_has_no_board_and_takes_no_line_of_an_epic() {
    let mut home = Home::new();
    let said = home.asks("epic.board", json!({"key": "todo", "value": "x"}));
    assert_eq!(refused(&said), (409, "this run has no board"));
    for (method, said) in [
        ("epic.say", json!({"text": "hello"})),
        ("epic.unsay", json!({"id": "l1"})),
    ] {
        assert_eq!(refused(&home.asks(method, said)).0, 409, "{method}");
    }
}
