//! Black-box tests of a session: how it opens, how its calls are carried out side by side, given
//! up and carried out once. Derived from `protocol/daemon/{behavior.md,asyncapi.yaml}`.

mod common;

use std::fs::File;
use std::io::{BufRead, BufReader, ErrorKind, Write};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::pythons::{hosting, script};
use common::{DaemonGuard, IsolatedEnv, RpcClient};

fn local(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

/// A daemon whose Python says it is none once the pipe given with it is let go of, and so
/// `machines.drivers`, which asks a driver of format 0 on it, is answered no sooner. It is started as often as it is looked for.
fn slow(env: &IsolatedEnv) -> (Slow, PathBuf) {
    let (python, waits) = (env.tmp.path().join("python3"), env.tmp.path().join("waits"));
    nix::unistd::mkfifo(&waits, nix::sys::stat::Mode::S_IRWXU).unwrap();
    let text = format!("read -r _ < '{}'\nexit 1", waits.display());
    script(&python, &text);
    let old = env.data.join("hmz/envdrivers/old");
    std::fs::create_dir_all(&old).unwrap();
    let manifest = "format = \"0\"\ntype = \"env-driver\"\nid = \"old\"\nname = \"Old\"\n\
                    [driver]\nobject = \"old:Old\"\n";
    std::fs::write(old.join("hmz.toml"), manifest).unwrap();
    let child: Command = {
        let mut command = hosting(env, &python);
        command.arg("run");
        command.stdout(Stdio::null()).stderr(Stdio::null());
        command
    };
    let daemon = started(env, child);
    (Slow(daemon, waits.clone()), waits)
}

/// A daemon whose Python may be waiting still as the test ends.
struct Slow(DaemonGuard, PathBuf);

impl Drop for Slow {
    fn drop(&mut self) {
        self.0.kill();
        // Opened and closed, the pipe has come to its end for whoever reads it, if anybody does.
        let mut pipe = File::options();
        let _ = pipe
            .write(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(&self.1);
    }
}

/// Opens a pipe once somebody reads it, who waits until it is written to and closed.
fn read_by_now(pipe: &Path) -> File {
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        let opened = File::options()
            .write(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(pipe);
        match opened {
            Ok(pipe) => return pipe,
            Err(why) => assert!(Instant::now() < until, "nobody reads it: {why}"),
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Lets whoever reads a pipe a line at a time go on, those too who open it later, for as long as
/// it is kept open here.
fn lets_go(pipe: &mut File) {
    pipe.write_all(&[b'\n'; 1024]).unwrap();
}

fn started(env: &IsolatedEnv, mut command: Command) -> DaemonGuard {
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    daemon
}

fn request(id: impl Into<Value>, method: &str, params: Value) -> String {
    json!({"jsonrpc": "2.0", "id": id.into(), "method": method, "params": params}).to_string()
}

fn cancel(id: impl Into<Value>) -> String {
    json!({"jsonrpc": "2.0", "method": "session.cancel", "params": {"id": id.into()}}).to_string()
}

/// REQ-DAEMON-021: a session's first call is `session.hello`, and whatever comes first instead is
/// refused and not carried out.
#[test]
fn req_daemon_021_nothing_is_carried_out_before_hello() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    for (method, params) in [
        ("secrets.generate", json!({"name": "phone"})),
        ("no.such.method", json!({})),
        ("hosts.list", json!({"unexpected": 1})),
    ] {
        let said = client.call(method, params);
        assert_eq!(said["error"]["code"], -32600, "{said}");
        let why = "A client says session.hello first.";
        assert_eq!(said["error"]["message"], why);
    }
    assert!(client.hello().get("result").is_some());
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
}

/// REQ-DAEMON-021: a call sent right behind the hello is answered as well, each its own.
#[test]
fn req_daemon_021_hello_need_not_be_waited_for() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
    client.send_raw(&format!(
        "{}\n{}",
        request("first", "session.hello", hello),
        request("second", "hosts.list", json!({}))
    ));
    let mut ids = Vec::new();
    for _ in 0..2 {
        let said = client.read_json();
        assert!(said.get("result").is_some(), "{said}");
        ids.push(said["id"].as_str().unwrap().to_owned());
    }
    ids.sort();
    assert_eq!(ids, ["first", "second"]);
}

/// REQ-DAEMON-021: the same major version is admitted with a minor no later than the daemon's,
/// and any other is told the daemon's own, and which of the two is older.
#[test]
fn req_daemon_021_a_protocol_it_does_not_speak_is_refused() {
    const OLDER: &str = "held for frontends by a newer Humanize; `hmz` of it reads it";
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let newer = format!(
        "the runs on this machine are held by an older Humanize (pid {}); stop it with that version",
        daemon.0.id()
    );
    let hello = |protocol: &str| {
        let mut client = RpcClient::connect(&env.sock());
        let said = json!({"protocol": protocol, "client": {"name": "x", "kind": "cli"}});
        client.call("session.hello", said)
    };
    let named = nix::unistd::gethostname().unwrap();
    let named = named.to_str().unwrap().split('.').next().unwrap();
    assert_eq!(hello("4.16.0")["result"]["machine"], json!(named));
    for good in ["4.16.0", "4.0.0", "4.16.9", "4.2.1"] {
        assert!(hello(good).get("result").is_some(), "{good}");
    }
    for (bad, why) in [
        ("1.0.0", OLDER),
        ("3.99.0", OLDER),
        ("4.17.0", newer.as_str()),
        ("5.0.0", newer.as_str()),
    ] {
        let said = hello(bad);
        let refused = json!({"code": 426, "message": why, "data": {"protocol": "4.16.0"}});
        assert_eq!(said["error"], refused, "{bad}");
    }
    for bad in ["", "four", "4", "4.16", "v4.16.0"] {
        let said = hello(bad);
        assert_eq!(said["error"]["code"], -32602, "{bad}: {said}");
        let why = "session.hello takes protocol as a version.";
        assert_eq!(said["error"]["message"], why);
    }
}

/// REQ-DAEMON-021: a second hello is refused, and leaves the session as it was.
#[test]
fn req_daemon_021_a_second_hello_changes_nothing() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let said = client.hello();
    let why = "This session has already said hello.";
    assert_eq!(said["error"], json!({"code": -32600, "message": why}));
    client.does("hosts.list", json!({}));
}

/// REQ-DAEMON-021; asyncapi.yaml, Call: a client whose hello was refused calls nothing more on
/// the session, neither what it sent right behind that hello nor another hello.
#[test]
fn req_daemon_021_a_refused_client_calls_nothing_more() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let first = json!({"code": -32600, "message": "A client says session.hello first."});
    let second = json!({"code": -32600, "message": "This session has already said hello."});
    for (code, protocol, client) in [
        (426, "3.0.0", json!({"name": "x", "kind": "cli"})),
        (426, "4.17.0", json!({"name": "x", "kind": "cli"})),
        (-32602, "four", json!({"name": "x", "kind": "cli"})),
        (-32602, "4.16.0", json!({"name": 1, "kind": "cli"})),
        (403, "4.16.0", json!({"name": "x", "kind": "ai-chan"})),
    ] {
        let mut one = RpcClient::connect(&env.sock());
        let hello = json!({"protocol": protocol, "client": client});
        one.send_raw(&format!(
            "{}\n{}\n{}",
            request("hello", "session.hello", hello),
            request("behind", "secrets.generate", json!({"name": "phone"})),
            request(
                "again",
                "session.hello",
                json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}})
            ),
        ));
        let said: std::collections::BTreeMap<String, Value> = (0..3)
            .map(|_| one.read_json())
            .map(|said| {
                (
                    said["id"].as_str().unwrap().to_owned(),
                    said["error"].clone(),
                )
            })
            .collect();
        assert_eq!(said["hello"]["code"], code, "{said:?}");
        assert_eq!(said["behind"], first, "{protocol}");
        assert_eq!(said["again"], second, "{protocol}");
        let later = one.call("secrets.generate", json!({"name": "phone"}));
        assert_eq!(later["error"], first, "{protocol}");
        assert_eq!(one.hello()["error"], second, "{protocol}");
    }
    assert_eq!(local(&env).does("secrets.list", json!({})), json!([]));
}

/// REQ-DAEMON-021: a hello whose parameters the method does not take is none, and may be said
/// again.
#[test]
fn req_daemon_021_a_hello_that_is_none_may_be_said_again() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    let said = client.call("session.hello", json!({"protocol": "4.16.0"}));
    assert_eq!(said["error"]["code"], -32602, "{said}");
    assert!(client.hello().get("result").is_some());
    client.does("hosts.list", json!({}));
}

/// REQ-DAEMON-021, REQ-DAEMON-022: calls sent right behind the hello keep the order of those
/// naming one `sub`, and one of them cancelled is answered once.
#[test]
fn req_daemon_021_many_calls_right_behind_the_hello() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
    let mut lines = vec![request("hello", "session.hello", hello)];
    for nth in 0..50 {
        lines.push(request(nth, "epic.status", json!({"sub": "none"})));
    }
    lines.push(request("given up", "hosts.list", json!({})));
    lines.push(cancel("given up"));
    client.send_raw(&lines.join("\n"));
    let (mut order, mut others) = (Vec::new(), Vec::new());
    for _ in 0..52 {
        let said = client.read_json();
        match said["id"].as_i64() {
            Some(nth) => order.push(nth),
            None => others.push(said["id"].as_str().unwrap().to_owned()),
        }
    }
    assert_eq!(order, (0..50).collect::<Vec<_>>());
    others.sort();
    assert_eq!(others, ["given up", "hello"]);
    client.does("hosts.list", json!({}));
}

/// asyncapi.yaml, Lines: what is no call of the protocol is refused with no id, and the session
/// goes on.
#[test]
fn a_line_that_is_no_call_is_refused_and_the_session_goes_on() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    for (line, code, why) in [
        ("no json", -32700, "Send JSON."),
        ("[]", -32600, "Send one request a line."),
    ] {
        client.send_raw(line);
        let said = client.read_json();
        let refused = json!({"code": code, "message": why});
        assert_eq!(
            said,
            json!({"jsonrpc": "2.0", "id": null, "error": refused})
        );
    }
    client.does("hosts.list", json!({}));
}

/// asyncapi.yaml, Lines: a line longer than a reader accepts closes its session, and nobody
/// else's; one that comes in pieces is a line all the same.
#[test]
fn a_line_too_long_closes_its_session_alone() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut other = local(&env);
    let mut stream = UnixStream::connect(env.sock()).unwrap();
    let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
    let hello = request("hello", "session.hello", hello) + "\n";
    for piece in hello.as_bytes().chunks(20) {
        stream.write_all(piece).unwrap();
        std::thread::sleep(Duration::from_millis(5));
    }
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    let mut said = String::new();
    reader.read_line(&mut said).unwrap();
    assert!(said.contains("\"result\""), "{said}");
    let long = vec![b' '; 33_554_433];
    // The daemon closes before it has read it all.
    let _ = stream.write_all(&long);
    said.clear();
    assert!(!matches!(reader.read_line(&mut said), Ok(1..)), "{said}");
    other.does("hosts.list", json!({}));
}

/// REQ-DAEMON-022: calls of one session are carried out side by side; one that takes long delays
/// no other, and an id still in use is refused.
#[test]
fn req_daemon_022_a_slow_call_delays_no_other() {
    let env = IsolatedEnv::new();
    let (_daemon, waits) = slow(&env);
    let mut client = local(&env);
    client.send_raw(&request("slow", "machines.drivers", json!({})));
    client.send_raw(&request("slow", "hosts.list", json!({})));
    client.send_raw(&request("quick", "hosts.list", json!({})));
    let taken = client.read_json();
    let why = "That id is in use by another call.";
    assert_eq!(taken["id"], Value::Null, "{taken}");
    assert_eq!(taken["error"], json!({"code": -32600, "message": why}));
    let quick = client.read_json();
    assert_eq!(quick["id"], "quick", "{quick}");
    // Which goes on until now.
    let mut waits = read_by_now(&waits);
    lets_go(&mut waits);
    let slow = client.read_json();
    assert_eq!(slow["id"], "slow", "{slow}");
    // Answered, its id is free again.
    client.send_raw(&request("slow", "hosts.list", json!({})));
    assert_eq!(client.read_json()["id"], "slow");
}

/// asyncapi.yaml: a call of one session never delays another session, however many the one has
/// waiting; and each of those is answered once what it waits for comes.
#[test]
fn many_slow_calls_of_one_session_delay_no_other() {
    // More than the daemon has threads to wait with.
    const CALLS: u64 = 600;
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let archive = env.tmp.path().join("slow.hmzepic");
    nix::unistd::mkfifo(&archive, nix::sys::stat::Mode::S_IRWXU).unwrap();
    let mut busy = local(&env);
    for id in 0..CALLS {
        busy.send_raw(&request(id, "runs.import", json!({"path": archive})));
    }
    // Answered behind them, so they have all been taken on.
    busy.send_raw(&request("behind", "hosts.list", json!({})));
    assert_eq!(busy.read_json()["id"], "behind");

    let mut other = local(&env);
    other.patience = Duration::from_secs(10);
    let made = other.does("files.create", json!({"name": "a", "size": 1}));
    other.does("files.close", json!({"handle": made["handle"]}));
    other.does("secrets.list", json!({}));
    other.does("paths.complete", json!({"typed": "/"}));

    // Opened to be written and closed, the pipe has come to its end for whoever reads it by then:
    // again and again, until it is gone with the test's directory.
    std::thread::spawn(move || {
        loop {
            let mut pipe = File::options();
            let opened = pipe
                .write(true)
                .custom_flags(libc::O_NONBLOCK)
                .open(&archive);
            if opened.is_err_and(|why| why.kind() == ErrorKind::NotFound) {
                break;
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    });
    let mut answered = Vec::new();
    for _ in 0..CALLS {
        let said = busy.read_json();
        assert_eq!(said["error"]["code"], 400, "{said}");
        answered.push(said["id"].as_u64().unwrap());
    }
    answered.sort_unstable();
    assert_eq!(answered, (0..CALLS).collect::<Vec<_>>());
}

/// REQ-DAEMON-022: a call cancelled while it runs is answered once; the cancel is not, nor is one
/// naming a call answered already or never made.
#[test]
fn req_daemon_022_a_cancelled_call_is_answered_once() {
    let env = IsolatedEnv::new();
    let (_daemon, waits) = slow(&env);
    let mut client = local(&env);
    client.send_raw(&request("slow", "machines.drivers", json!({})));
    let mut waits = read_by_now(&waits);
    client.send_raw(&cancel("slow"));
    lets_go(&mut waits);
    let said = client.read_json();
    assert_eq!(said["id"], "slow", "{said}");
    let given_up = json!({"code": -32800, "message": "The call was cancelled."});
    assert!(
        said.get("result").is_some() || said["error"] == given_up,
        "{said}"
    );
    client.send_raw(&cancel("slow"));
    client.send_raw(&cancel("never"));
    client.send_raw(&cancel(7));
    client.send_raw(&request("last", "hosts.list", json!({})));
    let next = client.read_json();
    assert_eq!(next["id"], "last", "something else was sent: {next}");
}

/// REQ-DAEMON-003, REQ-DAEMON-022: a repeat of a write still going waits for its answer, and can
/// be given up without the write being.
#[test]
fn req_daemon_003_a_repeat_waits_for_the_first_and_can_be_given_up() {
    let env = IsolatedEnv::new();
    // A pipe, which keeps whoever reads it waiting until it is written to.
    let at = env.data.join("hmz").join("secrets.json");
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    nix::unistd::mkfifo(&at, nix::sys::stat::Mode::S_IRWXU).unwrap();
    let _daemon = env.spawn_foreground();
    let mut first = local(&env);
    let mut second = local(&env);
    let mut third = local(&env);
    let made = json!({"name": "phone", "idem": "once"});
    first.send_raw(&request("made", "secrets.generate", made.clone()));
    // It is being carried out once it reads them.
    let mut secrets = read_by_now(&at);
    second.send_raw(&request("again", "secrets.generate", made.clone()));
    third.send_raw(&request("again", "secrets.generate", made));
    third.send_raw(&cancel("again"));
    let given_up = third.read_json();
    let why = "The call was cancelled.";
    assert_eq!(given_up["error"], json!({"code": -32800, "message": why}));
    secrets.write_all(b"{}").unwrap();
    drop(secrets);
    let (first, second) = (first.read_json(), second.read_json());
    let secret = &first["result"]["secret"];
    assert!(secret.is_string(), "{first}");
    assert_eq!(first["result"], second["result"]);
    let held = std::fs::read_to_string(&at).unwrap();
    let held: Value = serde_json::from_str(&held).unwrap();
    assert_eq!(&held["phone"]["secret"], secret);
}

/// REQ-DAEMON-003: a write whose client left before it was answered ends all the same, and is what
/// that client is answered with as it comes back and repeats it.
#[test]
fn req_daemon_003_a_write_goes_on_without_its_client() {
    let env = IsolatedEnv::new();
    let at = env.data.join("hmz").join("secrets.json");
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    nix::unistd::mkfifo(&at, nix::sys::stat::Mode::S_IRWXU).unwrap();
    let _daemon = env.spawn_foreground();
    let mut first = local(&env);
    let mut again = local(&env);
    let made = json!({"name": "phone", "idem": "once"});
    first.send_raw(&request("made", "secrets.generate", made.clone()));
    let mut secrets = read_by_now(&at);
    drop(first);
    // Long enough for it to be seen to have left.
    std::thread::sleep(Duration::from_millis(300));
    again.send_raw(&request("again", "secrets.generate", made));
    secrets.write_all(b"{}").unwrap();
    drop(secrets);
    let again = again.read_json();
    let secret = &again["result"]["secret"];
    assert!(secret.is_string(), "{again}");
    let held = std::fs::read_to_string(&at).unwrap();
    let held: Value = serde_json::from_str(&held).unwrap();
    assert_eq!(&held["phone"]["secret"], secret);
}

/// asyncapi.yaml, `session`: a machine directory the daemon can no longer be named by is an
/// unforeseen failure to whatever asks, -32603 with the whole of why.
#[test]
fn a_daemon_that_cannot_be_named_says_the_whole_of_why() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut greeted = local(&env);
    let mut others = [(); 3].map(|()| RpcClient::connect(&env.sock()));
    let machine = env.runtime().join("hmz");
    let mut refused = |other: &mut RpcClient, why: &str| {
        let why = format!("Something went wrong here: {}{why}", machine.display());
        let why = json!({"code": -32603, "message": why});
        assert_eq!(other.hello()["error"], why);
        let at = json!({"workspace": env.workspace, "slot": "", "attempt": "ffffffffffff_x"});
        assert_eq!(greeted.call("epic.attach", at)["error"], why);
    };
    let away = env.tmp.path().join("away");
    std::fs::rename(env.runtime(), &away).unwrap();
    refused(&mut others[0], ": No such file or directory (os error 2)");
    std::fs::rename(&away, env.runtime()).unwrap();
    let name = machine.join("name");
    std::fs::remove_file(&name).unwrap();
    std::fs::create_dir(&name).unwrap();
    refused(&mut others[1], "/name: Is a directory (os error 21)");
    std::fs::set_permissions(&machine, std::fs::Permissions::from_mode(0o777)).unwrap();
    let why = " is not a directory only this user can write; remove it";
    refused(&mut others[2], why);
}

/// The same where its name cannot be written down: it says what was being written. On Linux alone
/// one process sets how much another may write.
#[cfg(target_os = "linux")]
#[test]
fn a_daemon_whose_name_cannot_be_written_says_to_what() {
    use std::os::unix::process::CommandExt;
    let env = IsolatedEnv::new();
    let mut command = env.cmd();
    command
        .arg("run")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(|| {
            libc::signal(libc::SIGXFSZ, libc::SIG_IGN);
            Ok(())
        });
    }
    let daemon = started(&env, command);
    let mut client = RpcClient::connect(&env.sock());
    // It answers, so what it writes as it starts is written.
    assert_eq!(
        client.call("hosts.list", json!({}))["error"]["code"],
        -32600
    );
    // As a disk that is full: no file grows past a few bytes from now on.
    let few = libc::rlimit {
        rlim_cur: 8,
        rlim_max: 8,
    };
    let pid = i32::try_from(daemon.0.id()).unwrap();
    // SAFETY: a plain system call on a process of this test's.
    let set = unsafe { libc::prlimit(pid, libc::RLIMIT_FSIZE, &few, std::ptr::null_mut()) };
    assert_eq!(set, 0);
    let refused = client.hello();
    let why = refused["error"]["message"].as_str().unwrap();
    let machine = env.runtime().join("hmz");
    let begins = format!("Something went wrong here: {}/.name.", machine.display());
    assert!(why.starts_with(&begins), "{why}");
    assert!(why.ends_with(".new: File too large (os error 27)"), "{why}");
}

/// REQ-DAEMON-003: a key is one device's: another that says the same has its own write carried
/// out, and is answered for that one.
#[test]
fn req_daemon_003_a_key_is_one_devices() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let mut devices: Vec<RpcClient> = ["phone", "tablet"]
        .into_iter()
        .map(|name| {
            client.does("secrets.generate", json!({"name": name}));
            let mut device = RpcClient::connect(&env.ingress_sock());
            device.send_unless_closed(&json!({"trusted": false, "device": name}).to_string());
            assert_eq!(device.hello()["result"]["device"], name);
            device
        })
        .collect();
    devices.push(client);
    for (at, device) in devices.iter_mut().enumerate() {
        let one = env.tmp.path().join(format!("one-{at}"));
        std::fs::create_dir(&one).unwrap();
        let one = one.canonicalize().unwrap();
        let said = json!({"workspace": one, "idem": "the-same"});
        let first = device.does("workspaces.add", said.clone());
        assert_eq!(first["kept"], json!(one));
        // Were it carried out again, it would be refused now.
        std::fs::remove_dir(&one).unwrap();
        assert_eq!(device.does("workspaces.add", said), first);
    }
}

/// REQ-DAEMON-003: a refusal is replayed as an answer is, one key is every session's of a
/// device, and a key the contract does not allow is refused with nothing carried out.
#[test]
fn req_daemon_003_what_a_key_is_kept_with() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let refused = client.call("secrets.rotate", json!({"name": "phone", "idem": "k"}));
    assert_eq!(refused["error"]["code"], 404, "{refused}");
    client.does("secrets.generate", json!({"name": "phone"}));
    let again = client.call("secrets.rotate", json!({"name": "phone", "idem": "k"}));
    assert_eq!(again["error"], refused["error"], "it was carried out again");

    // The key of one session is every session's of the same device.
    let other = local(&env).call("secrets.revoke", json!({"name": "phone", "idem": "k"}));
    let why = "That idem key was used for another method.";
    assert_eq!(other["error"], json!({"code": 409, "message": why}));

    let long = "x".repeat(65);
    for bad in ["", long.as_str()] {
        let said = client.call("secrets.revoke", json!({"name": "phone", "idem": bad}));
        assert_eq!(said["error"]["code"], -32602, "{said}");
    }
    let most = "é".repeat(64);
    client.does("secrets.revoke", json!({"name": "phone", "idem": most}));
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
}

/// Lets no file a daemon writes grow past so many bytes from now on, as a disk that is full; or
/// lets it write again.
/// On Linux alone one process sets that of another.
#[cfg(target_os = "linux")]
fn has_room_for(daemon: &DaemonGuard, bytes: libc::rlim_t) {
    let room = libc::rlimit {
        rlim_cur: bytes,
        rlim_max: libc::RLIM_INFINITY,
    };
    let pid = i32::try_from(daemon.0.id()).unwrap();
    // SAFETY: a plain system call on a process of this test's.
    let set = unsafe { libc::prlimit(pid, libc::RLIMIT_FSIZE, &room, std::ptr::null_mut()) };
    assert_eq!(set, 0);
}

/// A daemon that is told of a disk that is full rather than ended by it.
#[cfg(target_os = "linux")]
fn fills(env: &IsolatedEnv) -> DaemonGuard {
    use std::os::unix::process::CommandExt;
    let mut command = env.cmd();
    command
        .arg("run")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(|| {
            libc::signal(libc::SIGXFSZ, libc::SIG_IGN);
            Ok(())
        });
    }
    started(env, command)
}

/// REQ-DAEMON-003, INV-DAEMON-002: a write that fails part way leaves the file as it was with
/// nothing beside it, and its failure, which nobody foresaw, is what a repeat of it is answered.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_003_a_write_that_fails_part_way() {
    let env = IsolatedEnv::new();
    let daemon = fills(&env);
    let mut client = local(&env);
    client.does("secrets.generate", json!({"name": "phone"}));
    let at = env.data.join("hmz/secrets.json");
    let was = std::fs::read(&at).unwrap();
    let beside = || {
        let all = std::fs::read_dir(at.parent().unwrap()).unwrap();
        let mut all: Vec<_> = all.map(|one| one.unwrap().file_name()).collect();
        all.sort();
        all
    };
    let all = beside();

    has_room_for(&daemon, was.len() as libc::rlim_t);
    let made = json!({"name": "laptop", "idem": "k"});
    let refused = client.call("secrets.generate", made.clone());
    assert_eq!(refused["error"]["code"], -32603, "{refused}");
    let why = refused["error"]["message"].as_str().unwrap();
    assert!(why.contains("File too large"), "{why}");
    assert_eq!(std::fs::read(&at).unwrap(), was);
    assert_eq!(beside(), all);

    has_room_for(&daemon, libc::RLIM_INFINITY);
    let again = client.call("secrets.generate", made);
    assert_eq!(again["error"], refused["error"], "it was carried out again");
    assert_eq!(std::fs::read(&at).unwrap(), was);
    client.does("secrets.generate", json!({"name": "laptop"}));
}

/// asyncapi.yaml, Lines: a line of the longest a reader accepts, 33,554,432 bytes and its line
/// feed, is a call like any other.
#[test]
fn a_line_as_long_as_may_be_is_carried_out() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let mut line = request("long", "hosts.list", json!({}));
    line.push_str(&" ".repeat(33_554_432 - line.len()));
    client.send_raw(&line);
    let said = client.read_json();
    assert_eq!(
        (&said["id"], &said["error"]),
        (&json!("long"), &Value::Null)
    );
}

/// asyncapi.yaml, Lines: an answer that would not go in a line is 413 for its call, and the
/// session goes on.
#[test]
fn an_answer_too_long_for_a_line_is_refused_alone() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let look = format!("[tui]\ntheme = \"{}\"\n", "x".repeat(33_554_432));
    std::fs::write(env.settings_toml(), look).unwrap();
    // One built to be debugged takes seconds to read as much, and far longer on a busy machine.
    client.patience = Duration::from_secs(300);
    let said = client.call("settings.get", json!({}));
    let why = "That is more than an answer here may carry.";
    assert_eq!(said["error"], json!({"code": 413, "message": why}));
    std::fs::write(env.settings_toml(), "[tui]\ntheme = \"x\"\n").unwrap();
    let said = client.does("settings.get", json!({}));
    assert_eq!(said["look"]["theme"], "x");
}

/// asyncapi.yaml, Lines and `Call`: an empty line, bytes that are not UTF-8 and a token JSON has
/// not are no JSON; an id that is neither text nor a whole number makes no request. Each is
/// refused with no id, and the session goes on.
#[test]
fn a_line_of_no_json_and_an_id_of_no_call() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let mut stream = client.reader.get_ref().try_clone().unwrap();
    let nan = br#"{"jsonrpc": "2.0", "id": 1, "method": "notices.list", "params": {"after": NaN}}"#;
    for line in [b"".as_slice(), b"\"\xff\"", nan] {
        stream.write_all(line).unwrap();
        stream.write_all(b"\n").unwrap();
        let refused = json!({"code": -32700, "message": "Send JSON."});
        let expected = json!({"jsonrpc": "2.0", "id": null, "error": refused});
        assert_eq!(client.read_json(), expected, "{line:?}");
    }
    for id in [json!(true), json!(1.5), json!([]), Value::Null] {
        client.send_raw(&request(id.clone(), "hosts.list", json!({})));
        let why = "That is not a JSON-RPC 2.0 request.";
        let refused = json!({"code": -32600, "message": why});
        let expected = json!({"jsonrpc": "2.0", "id": null, "error": refused});
        assert_eq!(client.read_json(), expected, "{id}");
    }
    client.does("hosts.list", json!({}));
}

/// asyncapi.yaml, Lines: a message is UTF-8 with no escapes but those JSON needs, on one line.
#[test]
fn what_is_not_ascii_is_written_as_itself() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    client.send_raw(&request("é", "secrets.rotate", json!({"name": "ключ\n☃"})));
    let said = client.read_text();
    assert!(
        said.contains("\"é\"") && said.contains("ключ\\n☃"),
        "{said}"
    );
    assert_eq!(said.matches('\n').count(), 1, "{said}");
}

/// REQ-DAEMON-002: every parameter a method does not take is named, in the order sent; and
/// neither a float that is whole nor a truth is a whole number.
#[test]
fn req_daemon_002_parameters_too_many_and_of_another_type() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let said = client.call("hosts.list", json!({"zeta": 1, "alpha": 2, "mid": 3}));
    let why = "hosts.list takes no zeta, alpha, mid.";
    assert_eq!(said["error"], json!({"code": -32602, "message": why}));
    for offset in [json!(0.0), json!(1.0), json!(true), json!(false)] {
        let given = json!({"handle": "none", "offset": offset, "length": 1});
        let said = client.call("files.read", given);
        let why = "files.read takes offset as integer.";
        assert_eq!(said["error"], json!({"code": -32602, "message": why}));
    }
    let given = json!({"handle": "none", "offset": 0, "length": 1});
    assert_eq!(client.call("files.read", given)["error"]["code"], 404);
}

/// REQ-DAEMON-001: `rpc.discover` answers the document published, whole.
#[test]
fn req_daemon_001_the_document_answered_is_the_one_published() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let published = include_str!("../../../protocol/daemon/openrpc.json");
    let published: Value = serde_json::from_str(published).unwrap();
    let said = local(&env).does("rpc.discover", json!({}));
    assert!(said == published, "it is another document");
}

/// openrpc.json, `session.hello`, `daemon`: the same of one store and one machine directory each
/// time it is started, and another of another of either.
#[test]
fn a_daemon_is_named_by_its_store_and_its_machine_directory() {
    let env = IsolatedEnv::new();
    let named = |change: &dyn Fn(&mut Command)| {
        let mut command = env.cmd();
        change(&mut command);
        let _daemon = env.spawns(command);
        let hello = RpcClient::connect(&env.sock()).hello();
        hello["result"]["daemon"].as_str().unwrap().to_owned()
    };
    let one = named(&|_| ());
    assert_eq!(named(&|_| ()), one);
    let store = env.tmp.path().join("store");
    let other = named(&|command| {
        command.env("XDG_DATA_HOME", &store);
    });
    assert_ne!(other, one);
    // The same place, but not the directory that was there.
    std::fs::remove_dir_all(env.runtime().join("hmz")).unwrap();
    assert_ne!(named(&|_| ()), one);
    std::fs::remove_dir_all(env.runtime().join("hmz")).unwrap();
}

/// The directory of a daemon's state it makes, the machine's and the one of its hosts are for its
/// user alone however few modes are masked, and so is the name of the machine directory, which is
/// left with nothing beside it.
#[test]
fn every_directory_a_daemon_starts_with_is_private() {
    use std::os::unix::process::CommandExt;
    let env = IsolatedEnv::new();
    let user = nix::unistd::getuid();
    let runtime = env.runtime().join("hmz");
    let temporary = env.tmp.path().join(format!("hmz-{user}"));
    for (machine, runs) in [(runtime, true), (temporary, false)] {
        let mut command = env.cmd();
        command
            .arg("run")
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if !runs {
            command.env_remove("XDG_RUNTIME_DIR");
        }
        // SAFETY: one async-signal-safe call between the fork and the exec.
        unsafe {
            command.pre_exec(|| {
                libc::umask(0);
                Ok(())
            });
        }
        let mut daemon = DaemonGuard(command.spawn().unwrap());
        let at = machine.join("daemon.sock");
        daemon.comes_up(&at);
        assert!(RpcClient::connect(&at).hello().get("result").is_some());
        let mode = |at: &Path| std::fs::metadata(at).unwrap().permissions().mode() & 0o777;
        for one in [&env.state.join("hmz"), &machine, &machine.join("hosts")] {
            assert_eq!(mode(one), 0o700, "{}", one.display());
        }
        let name = machine.join("name");
        assert_eq!(mode(&name), 0o600);
        let named = std::fs::read_dir(&machine).unwrap();
        let named = named
            .map(|one| one.unwrap().file_name().into_string().unwrap())
            .filter(|one| one.contains("name"));
        assert_eq!(named.collect::<Vec<_>>(), ["name"]);
    }
}
