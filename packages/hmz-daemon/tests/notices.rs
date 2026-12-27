//! Black-box tests of the notices a daemon sends of what its runs come to.

mod common;

use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// A home with a harness driver in it, and a daemon. What it started ends with it.
struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let daemon = Some(env.spawn_foreground());
        let home = Self { daemon, env };
        let source = double("harness");
        home.client()
            .does("harnessdrivers.install", json!({"source": source}));
        home
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn restart(&mut self) {
        self.daemon.take();
        self.daemon = Some(self.env.spawn_foreground());
    }

    /// Starts a chat, and answers its slot.
    fn chat(&self, client: &mut RpcClient, task: &str) -> Value {
        let given =
            json!({"workspace": self.env.workspace, "agent": "double/m:high", "task": task});
        let started = client.does("chat.start", given);
        json!({"workspace": self.env.workspace, "slot": started["slot"]})
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        let hosts = self.env.runtime().join("hmz/hosts");
        for one in std::fs::read_dir(hosts).into_iter().flatten().flatten() {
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

fn say(client: &mut RpcClient, chat: &Value, text: &str) {
    let mut given = chat.clone();
    given["text"] = json!(text);
    client.does("chat.say", given);
}

/// The next notice sent of a subscription.
fn notice(client: &mut RpcClient, sub: &Value) -> Value {
    let until = Instant::now() + Duration::from_secs(15);
    while Instant::now() < until {
        match client.next() {
            Some(said) if said["method"] == "notices.event" && said["params"]["sub"] == *sub => {
                return said["params"]["notice"].clone();
            }
            _ => {}
        }
    }
    panic!("no notice came");
}

fn quiet(client: &mut RpcClient) {
    if let Some(said) = client.next_soon() {
        panic!("told of {said}");
    }
}

/// REQ-DAEMON-039: a turn of a chat done and a question waiting are each told once, to every
/// client that subscribed, and kept to be read again.
#[test]
fn what_a_chat_comes_to_is_told_of_once() {
    let home = Home::new();
    // One that hears nothing more keeps it from nobody.
    let mut gone = home.client();
    gone.does("notices.subscribe", json!({}));
    drop(gone);
    let mut stuck = home.client();
    stuck.does("notices.subscribe", json!({}));
    let (mut first, mut second) = (home.client(), home.client());
    let none = first.does("notices.list", json!({}));
    assert_eq!(none, json!({"notices": [], "last": 0}));
    let subs = [&mut first, &mut second].map(|one| one.does("notices.subscribe", json!({})));
    assert_eq!(subs[0]["last"], 0);
    // What stood as it was first looked at is no news: the look comes before the chat.
    std::thread::sleep(Duration::from_millis(500));
    let chat = home.chat(&mut first, "echo hello");
    let done = notice(&mut first, &subs[0]["sub"]);
    assert_eq!(done["kind"], "done", "{done}");
    assert_eq!(done["flow"], "chat");
    assert_eq!(done["slot"], chat["slot"]);
    assert_eq!(done["workspace"], chat["workspace"]);
    assert_eq!(done["epic"], "");
    assert_ne!(done["chat"], "");
    assert_eq!(notice(&mut second, &subs[1]["sub"]), done);

    say(&mut first, &chat, "ask Which?|red|blue");
    let asked = notice(&mut first, &subs[0]["sub"]);
    assert_eq!(asked["kind"], "asked", "{asked}");
    assert_eq!(asked["text"], "Which?");
    assert!(asked["id"].as_i64() > done["id"].as_i64());
    quiet(&mut first);

    let kept = first.does("notices.list", json!({}));
    assert_eq!(kept, json!({"notices": [done, asked], "last": asked["id"]}));
    let kept = first.does("notices.list", json!({"after": done["id"]}));
    assert_eq!(kept["notices"], json!([asked]));
}

/// REQ-DAEMON-039: a client coming back hears what it missed first, and then what is new; one
/// that names no notice hears what is new alone; one that unsubscribed hears nothing more.
#[test]
fn coming_back_after_an_id() {
    let home = Home::new();
    let mut client = home.client();
    let from = client.does("notices.subscribe", json!({"after": 0}));
    std::thread::sleep(Duration::from_millis(500));
    let chat = home.chat(&mut client, "echo one");
    let one = notice(&mut client, &from["sub"]);
    say(&mut client, &chat, "echo two");
    let two = notice(&mut client, &from["sub"]);

    let mut back = home.client();
    let sub = back.does("notices.subscribe", json!({"after": one["id"]}));
    assert_eq!(sub["last"], two["id"]);
    assert_eq!(notice(&mut back, &sub["sub"]), two);
    let mut fresh = home.client();
    let new = fresh.does("notices.subscribe", json!({}));
    assert_eq!(new["last"], two["id"]);
    quiet(&mut fresh);
    say(&mut client, &chat, "echo three");
    let three = notice(&mut back, &sub["sub"]);
    assert_eq!(notice(&mut fresh, &new["sub"]), three);
    assert!(three["id"].as_i64() > two["id"].as_i64());

    assert_eq!(
        back.does("notices.unsubscribe", json!({"sub": sub["sub"]})),
        json!({})
    );
    let again = back.call("notices.unsubscribe", json!({"sub": sub["sub"]}));
    assert_eq!(again["error"]["code"], 410);
    let why = format!("There is no subscription {}.", sub["sub"].as_str().unwrap());
    assert_eq!(again["error"]["message"], why);
    say(&mut client, &chat, "echo four");
    assert!(
        notice(&mut client, &from["sub"])["id"].as_i64() < three["id"].as_i64().map(|one| one + 1)
    );
    assert!(notice(&mut client, &from["sub"])["id"].as_i64() > three["id"].as_i64());
    quiet(&mut back);
}

/// REQ-DAEMON-039: a question open before a daemon started is no news to it, and what is, is
/// numbered after every notice of the daemon before.
#[test]
fn a_daemon_starting_tells_only_of_what_is_new() {
    let mut home = Home::new();
    let mut client = home.client();
    let sub = client.does("notices.subscribe", json!({}));
    std::thread::sleep(Duration::from_millis(500));
    let chat = home.chat(&mut client, "ask Which?|red|blue");
    let asked = notice(&mut client, &sub["sub"]);
    assert_eq!(asked["kind"], "asked");

    home.restart();
    let mut client = home.client();
    let sub = client.does("notices.subscribe", json!({"after": 0}));
    assert_eq!(sub["last"], asked["id"], "it goes on from there");
    quiet(&mut client);
    assert_eq!(client.does("notices.list", json!({}))["notices"], json!([]));
    // When it was asked is between a runner and its daemon alone.
    let stands = client.does("hosts.status", chat.clone());
    let of = |one: &Value| one.as_object().unwrap().keys().cloned().collect::<Vec<_>>();
    assert_eq!(
        of(&stands["pending"][0]),
        ["question", "role", "text", "mode"]
    );
    say(&mut client, &chat, "blue");
    let done = notice(&mut client, &sub["sub"]);
    assert_eq!(done["kind"], "done");
    assert!(done["id"].as_i64() > asked["id"].as_i64());
}
