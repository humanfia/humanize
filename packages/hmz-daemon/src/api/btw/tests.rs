use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::{Notify, mpsc};

use super::asides::Asides;
use super::link::{Linked, Reaching};
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;

mod past;
mod run;

/// A host telling each frontend its run so far, and answering what was written ahead.
struct Host {
    slot: &'static str,
    epic: &'static str,
    chat: &'static str,
    forks: bool,
    told: Mutex<Option<mpsc::UnboundedSender<Value>>>,
    /// Everything asked of it, in order.
    asked: Mutex<Vec<Value>>,
    /// What each turn answers; past the last, `an answer`.
    answers: Mutex<VecDeque<Result<&'static str, RpcError>>>,
    /// Held up, a side conversation is opened once it is let on.
    opening: AtomicBool,
    /// Held up, a turn waits until it is let on.
    held: AtomicBool,
    goes: Notify,
    attached: Mutex<usize>,
    link: Mutex<Weak<Link>>,
}

impl Host {
    fn new(slot: &'static str, epic: &'static str, chat: &'static str) -> Self {
        Self {
            slot,
            epic,
            chat,
            forks: true,
            told: Mutex::default(),
            asked: Mutex::default(),
            answers: Mutex::default(),
            opening: AtomicBool::new(false),
            held: AtomicBool::new(false),
            goes: Notify::new(),
            attached: Mutex::default(),
            link: Mutex::default(),
        }
    }

    fn answers(self, said: impl IntoIterator<Item = Result<&'static str, RpcError>>) -> Self {
        *lock(&self.answers) = said.into_iter().collect();
        self
    }

    async fn tells(&self, message: Value) {
        let sent = lock(&self.told).as_ref().unwrap().send(message);
        sent.unwrap();
        settles().await;
    }

    /// What was asked of it, without the words.
    fn asked(&self) -> Vec<Value> {
        let mut asked = lock(&self.asked).clone();
        for one in &mut asked {
            one.as_object_mut().unwrap().shift_remove("prompt");
        }
        asked
    }

    fn prompts(&self) -> Vec<String> {
        let asked = lock(&self.asked);
        let prompts = asked.iter().filter_map(|one| one["prompt"].as_str());
        prompts.map(str::to_owned).collect()
    }
}

struct Machine(Vec<Arc<Host>>);

struct Link(Arc<Host>, AtomicBool);

#[async_trait]
impl Reaching for Machine {
    async fn attach(
        &self,
        _workspace: &str,
        slot: &str,
        heard: mpsc::UnboundedSender<Value>,
    ) -> Result<Arc<dyn Linked>, RpcError> {
        let host = self.0.iter().find(|one| one.slot == slot).unwrap();
        for message in [
            json!({"type": "welcome"}),
            json!({"type": "started", "seq": 1, "run": 1, "began": 0.0}),
            json!({"type": "opened", "seq": 2, "run": 1, "key": "coder/1", "agent": "coder"}),
            json!({"type": "run", "state": "running", "flow": "ralph", "task": "fix it"}),
            json!({"type": "live", "seq": 2}),
        ] {
            heard.send(message).unwrap();
        }
        *lock(&host.told) = Some(heard);
        *lock(&host.attached) += 1;
        let link = Arc::new(Link(host.clone(), AtomicBool::new(false)));
        *lock(&host.link) = Arc::downgrade(&link);
        Ok(link)
    }

    async fn holding(&self, _workspace: &str, epic: &str) -> Option<String> {
        let found = self
            .0
            .iter()
            .find(|one| epic == one.epic || epic == one.chat);
        found.map(|one| one.slot.to_owned())
    }
}

#[async_trait]
impl Linked for Link {
    async fn ask(&self, said: Map<String, Value>) -> RpcResult {
        let host = &self.0;
        let said = Value::Object(said);
        let opened = {
            let mut asked = lock(&host.asked);
            asked.push(said.clone());
            asked
                .iter()
                .filter(|one| one["do"] == "aside" && one["side"].is_null())
                .count()
        };
        if said["do"] == "unaside" {
            return Ok(json!({}));
        }
        if said["side"].is_null() {
            if host.opening.load(Ordering::SeqCst) {
                host.goes.notified().await;
            }
            let forked = host.forks && said["fork"] == true;
            return Ok(json!({"side": format!("s{opened}"), "forked": forked}));
        }
        if host.held.load(Ordering::SeqCst) {
            host.goes.notified().await;
        }
        let answer = lock(&host.answers).pop_front().unwrap_or(Ok("an answer"));
        answer.map(|one| json!({ "answer": one }))
    }

    fn is_gone(&self) -> bool {
        self.1.load(Ordering::SeqCst)
    }

    fn drops(&self) {
        self.1.store(true, Ordering::SeqCst);
        lock(&self.0.told).take();
    }
}

async fn settles() {
    for _ in 0..32 {
        tokio::task::yield_now().await;
    }
}

struct Held {
    asides: Arc<Asides>,
    hosts: Vec<Arc<Host>>,
    _root: tempfile::TempDir,
}

impl Held {
    fn new(hosts: impl IntoIterator<Item = Host>) -> Self {
        let root = tempfile::tempdir().unwrap();
        let hosts: Vec<_> = hosts.into_iter().map(Arc::new).collect();
        let reach = Arc::new(Machine(hosts.clone()));
        let asides = Asides::new("/work", Places::under(root.path()), reach);
        Self {
            asides,
            hosts,
            _root: root,
        }
    }

    async fn ask(&self, name: &str, epic: &str, question: &str) -> RpcResult {
        self.asides.ask(name, "coder/1", epic, question).await
    }
}

fn answered(answer: &str) -> RpcResult {
    Ok(json!({"aside": "a", "to": "coder/1", "question": "q", "answer": answer}))
}

fn named(asides: &Asides, epic: &str) -> Vec<String> {
    let said = asides.listed(epic);
    let names = said.iter().map(|one| one["aside"].as_str().unwrap());
    names.map(str::to_owned).collect()
}

/// `btw.ask`: the first question opens a fork, a later one goes on in it, and the run the host
/// tells of as it is attached to closes nothing.
#[tokio::test(start_paused = true)]
async fn an_aside_goes_on_in_the_fork_it_opened() {
    let held = Held::new([Host::new("", "e1", "")]);
    assert_eq!(held.ask("a", "", "q").await, answered("an answer"));
    assert_eq!(held.ask("a", "", "q").await, answered("an answer"));

    let host = &held.hosts[0];
    let turn = json!({"side": "s1", "do": "aside"});
    let opens = json!({"key": "coder/1", "fork": true, "do": "aside"});
    assert_eq!(host.asked(), [opens, turn.clone(), turn]);
    let prompts = host.prompts();
    assert!(prompts[0].starts_with("You are now a read-only side copy"));
    assert_eq!(prompts[1], "<user_question>\nq\n</user_question>");

    let said = json!({"aside": "a", "to": "coder/1", "question": "q", "answer": "an answer"});
    let listed = json!({"aside": "a", "to": "coder/1", "question": "", "said": [said, said]});
    assert_eq!(held.asides.listed(""), [listed]);
    assert_eq!(held.asides.listed("e1"), Vec::<Value>::new());
}

/// `btw.ask`: a fork that fails or says nothing is closed, and a new session of the agent is
/// told how the run stands instead, as is one where the harness cannot fork.
#[tokio::test(start_paused = true)]
async fn a_fork_that_will_not_answer_is_asked_as_a_copy() {
    let refused = || Err(RpcError::conflict("it has landed no turn"));
    for (forks, first) in [(true, Some(Ok(""))), (true, Some(refused())), (false, None)] {
        let mut host = Host::new("", "e1", "").answers(first.into_iter().chain([Ok("a copy")]));
        host.forks = forks;
        let held = Held::new([host]);
        assert_eq!(held.ask("a", "", "q").await, answered("a copy"));
        let host = &held.hosts[0];
        let opens = json!({"key": "coder/1", "fork": true, "do": "aside"});
        let turn = |side: &str| json!({"side": side, "do": "aside"});
        let expected = if forks {
            let closes = json!({"do": "unaside", "side": "s1"});
            let copies = json!({"key": "coder/1", "do": "aside"});
            vec![opens, turn("s1"), closes, copies, turn("s2")]
        } else {
            vec![opens, turn("s1")]
        };
        assert_eq!(host.asked(), expected);
        let told = host.prompts().pop().unwrap();
        for line in [
            "flow: ralph",
            "task: fix it",
            "workspace: /work",
            "finished: no",
        ] {
            assert!(told.lines().any(|one| one == line), "{line} in {told}");
        }
    }
}

/// `btw.ask`: a copy is told what its own agent did and what the flow said, and nothing of another
/// agent.
#[tokio::test(start_paused = true)]
async fn a_copy_is_told_of_its_own_agent_alone() {
    let mut host = Host::new("", "e1", "");
    host.forks = false;
    let held = Held::new([host]);
    held.ask("a", "", "q").await.unwrap();
    let host = &held.hosts[0];
    for (agent, text) in [("coder", "mine"), ("critic", "another's")] {
        let said = json!({
            "type": "event", "seq": 3, "run": 1, "agent": agent, "kind": "text", "text": text,
            "tokens": {}, "spent": {}, "cost": null, "mono": 1.0,
        });
        host.tells(said).await;
    }
    host.tells(json!({"type": "printed", "seq": 4, "text": "the flow's\n"}))
        .await;
    held.ask("b", "", "q").await.unwrap();
    let told = host.prompts().pop().unwrap();
    assert!(
        told.contains("mine") && told.contains("the flow's"),
        "{told}"
    );
    assert!(!told.contains("another's"), "{told}");
}

/// `btw.ask`: 400 for what is no session, attaching to nothing, and 404 for a session the epic
/// going did not open.
#[tokio::test(start_paused = true)]
async fn only_a_session_is_asked() {
    let held = Held::new([Host::new("", "e1", "")]);
    for to in [
        "", "coder", "coder/0", "a b/1", "coder/x", "coder/01", "a/b/1", "/1",
    ] {
        let why = "A side question is asked of a session, as <agent>/<n>.";
        let said = held.asides.ask("a", to, "", "q").await;
        assert_eq!(said, Err(RpcError::bad_request(why)), "{to}");
    }
    assert_eq!(*lock(&held.hosts[0].attached), 0);
    let said = held.asides.ask("a", "critic/1", "", "q").await;
    let why = "critic/1 has no conversation to ask";
    assert_eq!(said, Err(RpcError::not_found(why)));
    assert_eq!(held.asides.listed(""), Vec::<Value>::new());
}

/// `btw.ask`, `btw.list`: a chat is asked on the host of its own slot, and listed by its name.
#[tokio::test(start_paused = true)]
async fn a_chat_is_asked_on_its_own_host() {
    let held = Held::new([Host::new("", "e1", ""), Host::new("chat:ab", "", "c2")]);
    assert_eq!(held.ask("a", "c2", "q").await, answered("an answer"));
    assert_eq!(held.ask("b", "e1", "q").await.unwrap()["aside"], "b");
    assert_eq!(*lock(&held.hosts[0].attached), 1);
    assert_eq!(*lock(&held.hosts[1].attached), 1);
    assert_eq!(named(&held.asides, "c2"), ["a"]);
    assert_eq!(named(&held.asides, "e1"), ["b"]);
    assert_eq!(named(&held.asides, ""), Vec::<String>::new());
}

/// `btw.ask`: 409 while it is still answering; the question is listed meanwhile.
#[tokio::test(start_paused = true)]
async fn one_question_is_answered_at_a_time() {
    let held = Held::new([Host::new("", "e1", "")]);
    let host = &held.hosts[0];
    held.ask("a", "", "q").await.unwrap();
    host.held.store(true, Ordering::SeqCst);
    let asks = async {
        settles().await;
        assert_eq!(held.asides.listed("")[0]["question"], "q");
        let why = "btw is still answering the last question asked of it.";
        assert_eq!(held.ask("a", "", "r").await, Err(RpcError::conflict(why)));
        host.goes.notify_one();
    };
    let (answer, ()) = tokio::join!(held.ask("a", "", "q"), asks);
    assert_eq!(answer, answered("an answer"));
}

/// `btw.ask`: 502 for an empty answer and the host's own refusal otherwise; an aside whose
/// first question fails is closed and not kept, and one that has answered is.
#[tokio::test(start_paused = true)]
async fn an_aside_that_never_answered_is_not_kept() {
    let why = || RpcError::conflict("the model is gone");
    let empty = RpcError::new(502, "The agent returned no answer.");
    let answers = [Ok(""), Ok(""), Ok("yes"), Err(why()), Ok("")];
    let held = Held::new([Host::new("", "e1", "").answers(answers)]);
    assert_eq!(held.ask("a", "", "q").await, Err(empty.clone()));
    assert_eq!(held.asides.listed(""), Vec::<Value>::new());
    let last = held.hosts[0].asked().pop();
    assert_eq!(last, Some(json!({"do": "unaside", "side": "s2"})));

    assert_eq!(held.ask("a", "", "q").await, answered("yes"));
    assert_eq!(held.ask("a", "", "q").await, Err(why()));
    assert_eq!(held.ask("a", "", "q").await, Err(empty));
    assert_eq!(named(&held.asides, ""), ["a"]);

    let held = Held::new([Host::new("", "e1", "").answers([Err(why()), Err(why())])]);
    assert_eq!(held.ask("a", "", "q").await, Err(why()));
    assert_eq!(held.asides.listed(""), Vec::<Value>::new());
    let last = held.hosts[0].asked().pop();
    assert_eq!(last, Some(json!({"do": "unaside", "side": "s2"})));
}

/// `btw.leave`: closes one aside, or every one, and the side conversations with them.
#[tokio::test(start_paused = true)]
async fn leaving_closes_one_aside_or_every_one() {
    let held = Held::new([Host::new("", "e1", "")]);
    for name in ["a", "b", "c"] {
        held.ask(name, "", "q").await.unwrap();
    }
    held.asides.leave(Some("b")).await;
    assert_eq!(named(&held.asides, ""), ["a", "c"]);
    held.asides.leave(None).await;
    assert_eq!(held.asides.listed(""), Vec::<Value>::new());
    let asked = held.hosts[0].asked();
    let closed = asked.iter().filter(|one| one["do"] == "unaside");
    let closed: Vec<_> = closed.map(|one| one["side"].as_str().unwrap()).collect();
    assert_eq!(closed, ["s2", "s1", "s3"]);
}

/// `btw.leave`: a side conversation still being opened is closed as it comes, and asked nothing:
/// nobody would be left to close it.
#[tokio::test(start_paused = true)]
async fn a_side_that_comes_once_it_was_left_is_closed() {
    let held = Held::new([Host::new("", "e1", "")]);
    let host = &held.hosts[0];
    host.opening.store(true, Ordering::SeqCst);
    let leaves = async {
        settles().await;
        held.asides.leave(Some("a")).await;
        host.goes.notify_one();
    };
    let (said, ()) = tokio::join!(held.ask("a", "", "q"), leaves);
    assert_eq!(said.unwrap_err().code, 409);
    let opens = json!({"key": "coder/1", "fork": true, "do": "aside"});
    let closes = json!({"do": "unaside", "side": "s1"});
    assert_eq!(host.asked(), [opens, closes]);
    assert_eq!(held.asides.listed(""), Vec::<Value>::new());
}

/// `btw.ask`: a new epic starting, or the host going, closes the asides about the one going,
/// asking nothing of the host, and one being opened meanwhile is refused with 409.
#[tokio::test(start_paused = true)]
async fn a_new_epic_closes_the_asides_about_the_last() {
    for message in [
        json!({"type": "started", "seq": 9, "run": 2, "began": 0.0}),
        json!({"type": "gone", "why": "the host went away"}),
    ] {
        let held = Held::new([Host::new("", "e1", "")]);
        let host = &held.hosts[0];
        held.ask("a", "", "q").await.unwrap();
        host.tells(message).await;
        assert_eq!(held.asides.listed(""), Vec::<Value>::new());
        assert!(host.asked().iter().all(|one| one["do"] == "aside"));
    }

    let held = Held::new([Host::new("", "e1", "").answers([Ok("")])]);
    let host = &held.hosts[0];
    host.held.store(true, Ordering::SeqCst);
    let starts = async {
        settles().await;
        host.tells(json!({"type": "started", "seq": 9, "run": 2, "began": 0.0}))
            .await;
        host.goes.notify_one();
    };
    let (said, ()) = tokio::join!(held.ask("a", "", "q"), starts);
    let why = "A new epic started, which closed what was asked.";
    assert_eq!(said, Err(RpcError::conflict(why)));
}

/// A host nothing is asked on is let go of after a minute, and not while an aside is open.
#[tokio::test(start_paused = true)]
async fn a_host_is_let_go_of_once_nothing_is_asked_on_it() {
    let held = Held::new([Host::new("", "e1", "")]);
    held.ask("a", "", "q").await.unwrap();
    tokio::time::sleep(Duration::from_secs(300)).await;
    assert!(lock(&held.hosts[0].told).is_some());
    held.asides.leave(None).await;
    tokio::time::sleep(Duration::from_secs(55)).await;
    assert!(lock(&held.hosts[0].told).is_some());
    tokio::time::sleep(Duration::from_secs(10)).await;
    assert!(lock(&held.hosts[0].told).is_none());
    held.ask("a", "", "q").await.unwrap();
    assert_eq!(*lock(&held.hosts[0].attached), 2);
}

/// The daemon's frontend ended for being behind, what it held on the host went with it: an
/// aside of the run going is closed, and none is asked by a name the host has forgotten.
#[tokio::test(start_paused = true)]
async fn an_aside_is_not_asked_by_what_an_earlier_attachment_held() {
    let held = Held::new([Host::new("", "e1", "")]);
    held.ask("a", "", "q").await.unwrap();
    let host = &held.hosts[0];
    let link = lock(&host.link).upgrade().unwrap();
    link.1.store(true, Ordering::SeqCst);
    let why = "A new epic started, which closed what was asked.";
    assert_eq!(held.ask("a", "", "q").await, Err(RpcError::conflict(why)));
    // Nor is the link kept, once it is of no use.
    let last = Arc::downgrade(&link);
    drop(link);
    assert!(last.upgrade().is_none());
    held.ask("a", "", "q").await.unwrap();
    // The fork it opens anew has heard nothing yet, and is told what it is.
    let told = host.prompts().pop().unwrap();
    assert!(
        told.starts_with("You are now a read-only side copy"),
        "{told}"
    );
    assert_eq!(
        host.asked()
            .iter()
            .filter(|one| one["key"] == "coder/1")
            .count(),
        2
    );

    host.tells(json!({"type": "gone", "why": "the host went away"}))
        .await;
    assert!(lock(&host.link).upgrade().is_none());
}
