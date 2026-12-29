//! Black-box tests of the secrets other machines come in under, and of what `ingress.sock` lets
//! in. Derived from `protocol/daemon/{behavior.md,asyncapi.yaml,openrpc.json,schemas}`.

mod common;

use std::io::{BufRead, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use proptest::prelude::*;
use proptest::test_runner::TestRunner;
use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient, limits};

fn local(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn file(env: &IsolatedEnv) -> PathBuf {
    env.data.join("hmz").join("secrets.json")
}

fn put(env: &IsolatedEnv, text: &str) {
    std::fs::create_dir_all(file(env).parent().unwrap()).unwrap();
    std::fs::write(file(env), text).unwrap();
}

/// A connection to `ingress.sock` that began with `line`, whatever it is.
fn preamble(env: &IsolatedEnv, line: &str) -> RpcClient {
    let mut client = RpcClient::connect(&env.ingress_sock());
    client.send_unless_closed(line);
    client
}

fn device(env: &IsolatedEnv, name: &str) -> RpcClient {
    preamble(env, &json!({"trusted": false, "device": name}).to_string())
}

fn device_says_hello(env: &IsolatedEnv, name: &str) -> bool {
    device(env, name).hello().get("result").is_some()
}

fn closed(client: &mut RpcClient) -> bool {
    client.is_closed_unanswered()
}

/// A daemon in the foreground, and all it has logged.
fn logging(env: &IsolatedEnv) -> (DaemonGuard, Arc<Mutex<String>>) {
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.stderr(Stdio::piped()).spawn().unwrap());
    let log = Arc::new(Mutex::new(String::new()));
    let (mut from, to) = (daemon.0.stderr.take().unwrap(), log.clone());
    std::thread::spawn(move || {
        let mut some = [0; 4096];
        while let Ok(read @ 1..) = from.read(&mut some) {
            to.lock()
                .unwrap()
                .push_str(&String::from_utf8_lossy(&some[..read]));
        }
    });
    let until = Instant::now() + Duration::from_secs(10);
    while !daemon.listens(&env.sock()) {
        assert!(Instant::now() < until, "{}", log.lock().unwrap());
        std::thread::sleep(Duration::from_millis(20));
    }
    (daemon, log)
}

/// Ends a daemon as the system would have it end.
fn stops(daemon: &DaemonGuard) {
    let pid = nix::unistd::Pid::from_raw(daemon.0.id().try_into().unwrap());
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
}

/// Has whoever reads the secrets next wait for what [`reading`] writes them.
fn held_up(env: &IsolatedEnv) {
    let beside = file(env).with_extension("pipe");
    nix::unistd::mkfifo(&beside, nix::sys::stat::Mode::S_IRWXU).unwrap();
    std::fs::rename(beside, file(env)).unwrap();
}

/// The other end of what the daemon reads its secrets from, once it is reading them.
fn reading(env: &IsolatedEnv) -> std::fs::File {
    let mut opens = std::fs::OpenOptions::new();
    let opens = opens.write(true).custom_flags(libc::O_NONBLOCK);
    let mut held = None;
    eventually("the daemon reads its secrets", || {
        held = opens.open(file(env)).ok();
        held.is_some()
    });
    held.unwrap()
}

/// A daemon whose log nobody takes any more: what it writes to, and what may read it.
fn stuck(env: &IsolatedEnv) -> (DaemonGuard, std::fs::File, std::io::PipeReader) {
    let (takes, log) = std::io::pipe().unwrap();
    let mut filled = std::fs::File::from(std::os::fd::OwnedFd::from(log.try_clone().unwrap()));
    let daemon = env.spawn_logging(env.cmd(), Stdio::from(log));
    let waits = |waits: bool| {
        let flag = if waits { 0 } else { libc::O_NONBLOCK };
        // SAFETY: sets a flag of a pipe held here.
        let set = unsafe { libc::fcntl(filled.as_raw_fd(), libc::F_SETFL, flag) };
        assert_eq!(set, 0);
    };
    waits(false);
    while (&filled).write(b".").is_ok() {}
    waits(true);
    filled.flush().unwrap();
    (daemon, filled, takes)
}

/// Waits for long, as the machine may be busy with everything that is tested beside this.
fn eventually(what: &str, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(60);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// openrpc.json `secrets.*`: what each answers and how each refuses, and the file each leaves,
/// as secrets.schema.json has it (INV-DAEMON-002).
#[test]
fn inv_daemon_002_secrets_are_made_replaced_and_removed() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let refused = |code: i64, message: &str| json!({"code": code, "message": message});
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
    let long = "x".repeat(33);
    for bad in [
        "", "local", "Bad Name", "-x", "é", "a_b", "a.b", "a\n", &long,
    ] {
        for method in ["secrets.generate", "secrets.rotate", "secrets.revoke"] {
            let said = client.call(method, json!({"name": bad}));
            let why = format!("{bad} is not a secret name.");
            assert_eq!(said["error"], refused(400, &why), "{method}");
        }
    }
    let first = client.does("secrets.generate", json!({"name": "phone"}));
    let value = first["secret"].as_str().unwrap().to_owned();
    assert_eq!(first, json!({"name": "phone", "secret": value}));
    let shape = regex::Regex::new("^[a-z2-7]{4}(-[a-z2-7]{4}){7}$").unwrap();
    assert!(shape.is_match(&value), "{value}");

    for edge in ["2nd", &long[1..]] {
        client.does("secrets.generate", json!({"name": edge}));
        client.does("secrets.revoke", json!({"name": edge}));
    }

    let taken = client.call("secrets.generate", json!({"name": "phone"}));
    let why = "There is already a secret phone; rotate it instead.";
    assert_eq!(taken["error"], refused(409, why));
    for method in ["secrets.rotate", "secrets.revoke"] {
        let said = client.call(method, json!({"name": "other"}));
        assert_eq!(
            said["error"],
            refused(404, "There is no secret other."),
            "{method}"
        );
    }

    client.does("secrets.generate", json!({"name": "a-tablet"}));
    // As though it were made long ago: a rotated one is as old as its rotation.
    let text = std::fs::read_to_string(file(&env)).unwrap();
    let mut held: Value = serde_json::from_str(&text).unwrap();
    let made = std::mem::replace(&mut held["phone"]["created"], json!("2020-01-02T03:04:05Z"));
    put(&env, &held.to_string());
    let second = client.does("secrets.rotate", json!({"name": "phone"}));
    assert_ne!(second["secret"], first["secret"]);
    let now = client.does("secrets.list", json!({}))[1]["created"].clone();
    assert!(now.as_str() >= made.as_str(), "{now} is before {made}");
    let listed = client.does("secrets.list", json!({}));
    let names: Vec<_> = listed
        .as_array()
        .unwrap()
        .iter()
        .map(|one| &one["name"])
        .collect();
    assert_eq!(names, ["a-tablet", "phone"]);
    assert!(
        !listed
            .to_string()
            .contains(second["secret"].as_str().unwrap())
    );

    let text = std::fs::read_to_string(file(&env)).unwrap();
    let held: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(held["phone"]["secret"], second["secret"]);
    let schema = include_str!("../../../protocol/daemon/schemas/secrets.schema.json");
    let schema: Value = serde_json::from_str(schema).unwrap();
    assert!(
        jsonschema::validator_for(&schema).unwrap().is_valid(&held),
        "{text}"
    );
    assert_eq!(text, serde_json::to_string_pretty(&held).unwrap() + "\n");
    let mode = std::fs::metadata(file(&env)).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o600);

    assert_eq!(
        client.does("secrets.revoke", json!({"name": "phone"})),
        json!({})
    );
    client.does("secrets.revoke", json!({"name": "a-tablet"}));
    assert_eq!(std::fs::read_to_string(file(&env)).unwrap(), "{}\n");
}

/// REQ-DAEMON-024, REQ-DAEMON-076: a secrets file that cannot be parsed is left byte for byte as it
/// is by every call that would write it, admits no device, and is said to be so where it is listed.
#[test]
fn req_daemon_024_a_broken_secrets_file_is_kept_and_admits_nobody() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    client.does("secrets.generate", json!({"name": "phone"}));
    let good = std::fs::read_to_string(file(&env)).unwrap();
    let entry = good.trim().trim_start_matches('{').trim_end_matches('}');
    let deep = format!("{{\"x\": {}{}}}", "[".repeat(100_000), "]".repeat(100_000));
    for broken in [
        good.trim_end().trim_end_matches('}').to_owned(),
        format!("{{{entry},{entry}}}"),
        format!("{{{entry}, \"x\": NaN}}"),
        format!("{{{entry}, \"x\": 1e999}}"),
        format!("[{good}]"),
        deep,
        String::new(),
    ]
    .map(String::into_bytes)
    .into_iter()
    // One that cannot even be read as text.
    .chain([[good.as_bytes(), b"\xff"].concat()])
    {
        std::fs::write(file(&env), &broken).unwrap();
        let shown: String = String::from_utf8_lossy(&broken).chars().take(80).collect();
        for (method, name) in [
            ("secrets.generate", "tablet"),
            ("secrets.rotate", "phone"),
            ("secrets.revoke", "phone"),
        ] {
            let said = client.call(method, json!({"name": name}));
            let why = said["error"]["message"].as_str().unwrap_or_default();
            assert!(why.contains("could not be written"), "{method}: {said}");
            assert!(why.contains("secrets.json"), "{method}: {said}");
            assert!(std::fs::read(file(&env)).unwrap() == broken, "{shown}");
        }
        let said = client.call("secrets.list", json!({}));
        assert_eq!(said["error"]["code"], -32603, "{shown}: {said}");
        let why = said["error"]["message"].as_str().unwrap_or_default();
        assert!(why.contains("secrets.json"), "{shown}: {said}");
        assert!(closed(&mut device(&env, "phone")), "admitted by {shown}");
    }

    // Nor is one that may not be read taken for one that is not there.
    std::fs::write(file(&env), &good).unwrap();
    let may = |mode| {
        std::fs::set_permissions(file(&env), std::fs::Permissions::from_mode(mode)).unwrap();
    };
    may(0o000);
    if std::fs::read(file(&env)).is_ok() {
        eprintln!("not asked: whoever runs this may read anything");
        return;
    }
    let said = client.call("secrets.generate", json!({"name": "tablet"}));
    let listed = client.call("secrets.list", json!({}));
    let admitted = !closed(&mut device(&env, "phone"));
    may(0o600);
    assert!(said.get("error").is_some(), "{said}");
    assert_eq!(listed["error"]["code"], -32603, "{listed}");
    assert!(!admitted);
    assert_eq!(std::fs::read_to_string(file(&env)).unwrap(), good);
}

/// INV-DAEMON-002, REQ-DAEMON-023: an entry that is no secret admits nobody and is listed
/// nowhere, and a write of another keeps it as it was and where it was.
#[test]
fn req_daemon_023_an_odd_entry_is_kept_and_admits_nobody() {
    let text = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567";
    let twice = "bbbb-efgh-ijkl-mnop-qrst-uvwx-yz23-4567";
    let env = IsolatedEnv::new();
    let good = json!({"secret": text, "created": "2026-01-02T03:04:05Z", "used": null});
    let said = |change: fn(&mut Value)| {
        let mut one = good.clone();
        change(&mut one);
        one
    };
    let held = json!({
        "zebra": said(|one| one["created"] = json!("2026-02-30T03:04:05Z")),
        "extra": said(|one| one["more"] = json!(1.0)),
        "Upper": said(|_| ()),
        "one": said(|one| one["secret"] = json!("bbbb-efgh-ijkl-mnop-qrst-uvwx-yz23-4567")),
        "two": said(|one| one["secret"] = json!("BBBB efgh ijkl mnop qrst uvwx yz23 4567")),
        "text": twice,
        "null": null,
        "local": said(|one| one["secret"] = json!("cccc-efgh-ijkl-mnop-qrst-uvwx-yz23-4567")),
        "two-lines\n": said(|one| one["secret"] = json!("dddd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567")),
        "undashed": said(|one| one["secret"] = json!("eeeeefghijklmnopqrstuvwxyz234567")),
        "capitals": said(|one| one["secret"] = json!("FFFF-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567")),
        "two-moments": said(|one| {
            one["secret"] = json!("gggg-efgh-ijkl-mnop-qrst-uvwx-yz23-4567");
            one["created"] = json!("2026-01-02T03:04:05Z\n");
        }),
        "never-said": said(|one| {
            one["secret"] = json!("hhhh-efgh-ijkl-mnop-qrst-uvwx-yz23-4567");
            one.as_object_mut().unwrap().remove("used");
        }),
        "soon": said(|one| {
            one["secret"] = json!("iiii-efgh-ijkl-mnop-qrst-uvwx-yz23-4567");
            one["used"] = json!("soon");
        }),
        "before-years": said(|one| {
            one["secret"] = json!("jjjj-efgh-ijkl-mnop-qrst-uvwx-yz23-4567");
            one["created"] = json!("-2026-01-02T03:04:05Z");
        }),
    });
    put(&env, &held.to_string());
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
    for name in held.as_object().unwrap().keys() {
        assert!(closed(&mut device(&env, name)), "{name:?} was admitted");
    }
    let made = client.does("secrets.generate", json!({"name": "fresh"}));
    let mut then: Value =
        serde_json::from_str(&std::fs::read_to_string(file(&env)).unwrap()).unwrap();
    let mut kept = held.clone();
    assert_eq!(then["fresh"]["secret"], made["secret"]);
    kept["fresh"] = then["fresh"].take();
    then["fresh"] = kept["fresh"].clone();
    assert_eq!(then.to_string(), kept.to_string());
    // Taken all the same: the name is somebody's entry.
    let taken = client.call("secrets.generate", json!({"name": "zebra"}));
    assert_eq!(taken["error"]["code"], 409, "{taken}");
    client.does("secrets.rotate", json!({"name": "zebra"}));
    assert!(device(&env, "zebra").hello().get("result").is_some());
}

/// REQ-DAEMON-023: a file deleted under the daemon admits nobody, and lists none.
#[test]
fn req_daemon_023_a_secrets_file_deleted_admits_nobody() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    client.does("secrets.generate", json!({"name": "phone"}));
    assert!(device_says_hello(&env, "phone"));
    // Which the daemon writes down, and the file with it.
    eventually("its use is written down", || {
        !client.does("secrets.list", json!({}))[0]["used"].is_null()
    });
    std::fs::remove_file(file(&env)).unwrap();
    assert!(closed(&mut device(&env, "phone")));
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
}

/// REQ-DAEMON-023, REQ-DAEMON-004: a held secret's device is served as that device and as no
/// trusted one, and when it was let in is written down.
#[test]
fn req_daemon_023_a_held_secret_is_served_as_its_device() {
    let env = IsolatedEnv::new();
    let (_daemon, log) = logging(&env);
    let mut client = local(&env);
    client.does("secrets.generate", json!({"name": "phone"}));
    client.does("secrets.generate", json!({"name": "tablet"}));
    let mut phone = device(&env, "phone");
    let hello = phone.hello();
    assert_eq!(hello["result"]["device"], "phone", "{hello}");
    for (method, params) in [
        ("secrets.list", json!({})),
        ("secrets.generate", json!({"name": "mine"})),
        ("secrets.rotate", json!({"name": "phone"})),
        ("secrets.revoke", json!({"name": "tablet"})),
    ] {
        let said = phone.call(method, params);
        let why = "Secrets are managed over a trusted route.";
        assert_eq!(said["error"], json!({"code": 403, "message": why}));
    }
    phone.does("hosts.list", json!({}));
    let used = || {
        let listed = local(&env).does("secrets.list", json!({}));
        (listed[0]["used"].clone(), listed[1]["used"].clone())
    };
    assert!(
        used().0.is_string(),
        "its use is written down once it is answered"
    );
    assert!(used().1.is_null(), "a secret nobody used is written used");
    eventually("the admission is logged", || {
        let log = log.lock().unwrap();
        log.contains("phone was admitted over ingress.sock")
    });
}

/// REQ-DAEMON-023: rotating or revoking a secret closes its sessions before it answers, and
/// leaves every other session open.
#[test]
fn req_daemon_023_a_secret_changed_closes_its_sessions() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    client.does("secrets.generate", json!({"name": "tablet"}));
    let mut tablet = device(&env, "tablet");
    tablet.hello();
    client.does("secrets.generate", json!({"name": "phone"}));
    for method in ["secrets.rotate", "secrets.revoke"] {
        let mut held: Vec<_> = (0..3).map(|_| device(&env, "phone")).collect();
        for one in &mut held {
            assert!(one.hello().get("result").is_some());
        }
        client.does(method, json!({"name": "phone"}));
        for one in &mut held {
            assert!(closed(one), "{method} left a session open");
        }
        tablet.does("hosts.list", json!({}));
    }
    assert!(closed(&mut device(&env, "phone")));
}

/// REQ-DAEMON-023: by the time a secret's revoking is answered, nothing its device asks is.
#[test]
fn req_daemon_023_a_device_revoked_is_served_no_more_once_that_is_answered() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let call = json!({"jsonrpc": "2.0", "id": 7, "method": "hosts.list"}).to_string();
    for round in 0..50 {
        client.does("secrets.generate", json!({"name": "phone"}));
        let mut phone = device(&env, "phone");
        phone.hello();
        client.does("secrets.revoke", json!({"name": "phone"}));
        phone.send_unless_closed(&call);
        assert!(closed(&mut phone), "it was answered in round {round}");
    }
}

/// How long a secret's revoking is answered in, whose device has had an answer begun that it
/// does not read. The device is closed, and served no more.
fn revoked_unread(env: &IsolatedEnv, client: &mut RpcClient) -> Duration {
    client.does("secrets.generate", json!({"name": "phone"}));
    let mut phone = device(env, "phone");
    phone.hello();
    for id in 0..20 {
        let call = json!({"jsonrpc": "2.0", "id": id, "method": "rpc.discover"});
        phone.send_raw(&call.to_string());
    }
    // An answer is longer than what a connection holds: one begun is one it waits in.
    eventually("it is being answered", || {
        let mut unread = 0;
        // SAFETY: the descriptor is this connection's, and `unread` is there for the call.
        let asked = unsafe {
            let of = phone.reader.get_ref().as_raw_fd();
            libc::ioctl(of, libc::FIONREAD, &raw mut unread)
        };
        assert_eq!(asked, 0);
        unread > 0
    });
    let began = Instant::now();
    client.does("secrets.revoke", json!({"name": "phone"}));
    let took = began.elapsed();
    let mut left = Vec::new();
    let _ = phone.reader.read_to_end(&mut left);
    let answers = left.iter().filter(|one| **one == b'\n').count();
    assert!(answers < 20, "it was served to its end");
    took
}

/// openrpc.json `secrets.revoke`: the answer waits for no connection to end, one whose client
/// reads nothing included.
#[test]
fn req_daemon_023_a_client_that_reads_nothing_is_closed_too() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    // Its answer waits for the disk, which now and then is busy for longer. A wait for the
    // connection would be there every time.
    let quick = (0..10).any(|_| revoked_unread(&env, &mut client) < Duration::from_secs(1));
    assert!(quick, "it waited for the connection to end");
}

/// REQ-DAEMON-023, INV-DAEMON-002: of many who make, replace and remove secrets at once, while
/// devices come in under them, none undoes what another did, and nothing removed comes back.
#[test]
fn req_daemon_023_many_changes_at_once_are_all_kept() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    local(&env).does("secrets.generate", json!({"name": "shared"}));
    let changes = |nth: usize| {
        let mut client = local(&env);
        let mut kept = Vec::new();
        for one in 0..12 {
            let name = json!({"name": format!("s{nth}-{one}")});
            let mut made = client.does("secrets.generate", name.clone());
            // Its being used is written down as well.
            let device = name["name"].as_str().unwrap();
            assert!(device_says_hello(&env, device), "{device}");
            if one % 2 == 0 {
                made = client.does("secrets.rotate", name.clone());
            }
            if one % 3 == 0 {
                client.does("secrets.revoke", name);
            } else {
                kept.push((device.to_owned(), made["secret"].clone()));
            }
            // Until it is removed, whoever does that.
            let shared = client.call("secrets.rotate", json!({"name": "shared"}));
            assert!(shared["error"].is_null() || shared["error"]["code"] == 404);
            if (nth, one) == (0, 6) {
                client.does("secrets.revoke", json!({"name": "shared"}));
            }
        }
        kept
    };
    let mut wanted: Vec<_> = std::thread::scope(|scope| {
        let changes = &changes;
        let all: Vec<_> = (0..8)
            .map(|nth| scope.spawn(move || changes(nth)))
            .collect();
        all.into_iter()
            .flat_map(|one| one.join().unwrap())
            .collect()
    });
    wanted.sort_by(|one, other| one.0.cmp(&other.0));
    let held = std::fs::read_to_string(file(&env)).unwrap();
    let held: Value = serde_json::from_str(&held).unwrap();
    let held = held.as_object().unwrap();
    let mut held: Vec<_> = held
        .iter()
        .map(|(name, one)| (name.clone(), one["secret"].clone()))
        .collect();
    held.sort_by(|one, other| one.0.cmp(&other.0));
    assert_eq!(held, wanted);
}

/// REQ-DAEMON-004: a first line that is not the preamble as a line is closed with nothing
/// written, whatever it is; and why is logged.
#[test]
fn req_daemon_004_only_the_preamble_as_a_line_admits() {
    let env = IsolatedEnv::new();
    let (_daemon, log) = logging(&env);
    local(&env).does("secrets.generate", json!({"name": "phone"}));
    for line in [
        "",
        "null",
        r#"{"trusted": false, "device": "phone"}"#,
        r#"{"trusted":false,"device":"phone"} "#,
        r#"{"trusted":false,"device":"phone","device":"phone"}"#,
        r#"{"trusted":false,"device":"ph\u006fne"}"#,
        r#"{"trusted":0,"device":"phone"}"#,
        r#"{"trusted":false,"device":["phone"]}"#,
        r#"[false,"phone"]"#,
    ] {
        assert!(closed(&mut preamble(&env, line)), "admitted by {line}");
    }
    let said = |what: &str| log.lock().unwrap().contains(what);
    eventually("what is no preamble is logged", || {
        said("its first line is not a downgrade preamble (ingress.sock)")
    });
    let long = format!(r#"{{"trusted":false,"device":"{}"}}"#, "x".repeat(1024));
    let mut client = RpcClient::connect(&env.ingress_sock());
    client.send_unless_closed(&long);
    assert!(closed(&mut client));
    eventually("a line too long is logged", || {
        said("its first line is longer than a downgrade preamble (ingress.sock)")
    });
    drop(UnixStream::connect(env.ingress_sock()).unwrap());
    eventually("one that ends is logged", || {
        said("it ended before its downgrade preamble (ingress.sock)")
    });
    assert!(closed(&mut device(&env, "stranger")));
    eventually("a name nobody holds is logged", || {
        said("unknown or revoked secret stranger (ingress.sock)")
    });
    let order = r#"{"device":"phone","trusted":false}"#;
    assert!(preamble(&env, order).hello().get("result").is_some());
}

/// asyncapi.yaml, server `ingress`: with 64 awaiting admission another is closed at once, and
/// the refusals are logged at most one line a second, saying how many.
#[test]
fn req_daemon_004_a_crowd_awaiting_admission_is_turned_away() {
    let env = IsolatedEnv::new();
    let (_daemon, log) = logging(&env);
    local(&env).does("secrets.generate", json!({"name": "phone"}));
    let waiting: Vec<_> = (0..64)
        .map(|_| {
            let mut one = UnixStream::connect(env.ingress_sock()).unwrap();
            one.write_all(b"{").unwrap();
            one
        })
        .collect();
    let mut refused = 0;
    let since = Instant::now();
    eventually("one more is turned away", || {
        let mut one = UnixStream::connect(env.ingress_sock()).unwrap();
        let quick = Some(Duration::from_millis(300));
        limits(&one, quick);
        let gone = matches!(one.read(&mut [0; 8]), Ok(0));
        refused += u32::from(gone);
        refused == 40
    });
    // The daemon's own socket is nobody's to crowd.
    local(&env).does("hosts.list", json!({}));
    drop(waiting);
    eventually("a place is free again", || {
        let mut phone = device(&env, "phone");
        let hello = r#"{"jsonrpc":"2.0","id":1,"method":"hosts.list","params":{}}"#;
        phone.send_unless_closed(hello);
        !closed(&mut phone)
    });
    eventually("how many is logged", || {
        let log = log.lock().unwrap();
        log.contains("clients of untrusted carriers were refused, the last: ")
    });
    let log = log.lock().unwrap();
    let lines = log.lines().filter(|one| one.contains("refused")).count();
    assert!(lines as u64 <= since.elapsed().as_secs() + 2, "{log}");
    assert!(
        log.contains("64 clients are awaiting admission already") || log.contains("it ended"),
        "{log}"
    );
}

/// asyncapi.yaml, server `ingress`: nobody waits on the log. While nothing takes what the daemon
/// writes there, a device is let in, its own socket answers, and who says nothing is still closed
/// in time.
#[test]
fn req_daemon_004_a_log_that_is_stuck_holds_nobody_up() {
    let env = IsolatedEnv::new();
    let _held = stuck(&env);
    local(&env).does("secrets.generate", json!({"name": "phone"}));

    let mut silent = UnixStream::connect(env.ingress_sock()).unwrap();
    let since = Instant::now();
    for _ in 0..8 {
        assert!(closed(&mut preamble(&env, "no preamble")));
        assert!(device_says_hello(&env, "phone"));
    }
    local(&env).does("hosts.list", json!({}));
    assert!(since.elapsed() < Duration::from_secs(10));
    silent
        .set_read_timeout(Some(Duration::from_secs(60)))
        .unwrap();
    assert_eq!(silent.read(&mut [0; 8]).unwrap(), 0, "it was answered");
    assert!(since.elapsed() >= Duration::from_secs(25));
}

/// asyncapi.yaml, server `ingress`: an admission is logged. One yet to be written as the daemon is
/// told to stop is written before it goes, and where nobody takes it the daemon goes all the same.
#[test]
fn req_daemon_004_an_admission_yet_to_be_logged_is_as_the_daemon_stops() {
    for is_taken in [true, false] {
        let env = IsolatedEnv::new();
        let (mut daemon, filled, mut takes) = stuck(&env);
        drop(filled);
        local(&env).does("secrets.generate", json!({"name": "phone"}));
        let mut phone = device(&env, "phone");
        assert!(phone.hello().get("result").is_some());
        stops(&daemon);
        assert!(closed(&mut phone));
        if is_taken {
            // Not taken at once: a daemon that did not wait for it would be gone by then.
            std::thread::sleep(Duration::from_millis(300));
            let mut log = String::new();
            takes.read_to_string(&mut log).unwrap();
            assert!(
                log.contains("phone was admitted over ingress.sock"),
                "{log}"
            );
        }
        assert!(daemon.ends().success());

        let _daemon = env.spawn_foreground();
        let used = local(&env).does("secrets.list", json!({}))[0]["used"].clone();
        assert!(used.is_string(), "a session was admitted under it");
        assert!(device_says_hello(&env, "phone"));
    }
}

/// REQ-DAEMON-023: a daemon told to stop while it lets a client in goes, whichever of its looks at
/// the secrets it waits in. The client is closed unanswered, and is said to be neither admitted
/// nor refused; the next daemon finds the secret as it was, and admits it.
#[test]
fn req_daemon_023_a_daemon_stops_while_it_lets_a_client_in() {
    for looks in 0..3 {
        let env = IsolatedEnv::new();
        let (mut daemon, log) = logging(&env);
        local(&env).does("secrets.generate", json!({"name": "phone"}));
        let mut kept: Value = serde_json::from_slice(&std::fs::read(file(&env)).unwrap()).unwrap();
        if looks == 2 {
            // Used within the minute: that it is again is not written, and it is looked at once more.
            kept["phone"]["used"] = kept["phone"]["created"].clone();
        }
        let (used, kept) = (kept["phone"]["used"].clone(), kept.to_string());
        held_up(&env);
        let mut phone = device(&env, "phone");
        for _ in 0..looks {
            let mut one = reading(&env);
            // The next look is at another, so that none is told what was meant for the one before.
            held_up(&env);
            one.write_all(kept.as_bytes()).unwrap();
        }
        let _reads = reading(&env);
        let since = Instant::now();
        stops(&daemon);
        assert!(closed(&mut phone), "after {looks} looks");
        assert!(daemon.ends().success());
        assert!(since.elapsed() < Duration::from_secs(10));
        let said = log.lock().unwrap().clone();
        assert!(
            !said.contains("admitted") && !said.contains("refused"),
            "{said}"
        );

        std::fs::remove_file(file(&env)).unwrap();
        std::fs::write(file(&env), &kept).unwrap();
        let _daemon = env.spawn_foreground();
        let listed = local(&env).does("secrets.list", json!({}));
        assert_eq!(listed[0]["used"], used, "after {looks} looks: {listed}");
        assert!(device_says_hello(&env, "phone"));
        let listed = local(&env).does("secrets.list", json!({}));
        assert!(listed[0]["used"].is_string(), "{listed}");
    }
}

/// REQ-DAEMON-004: no first line but the preamble of a held secret is ever answered.
#[test]
fn req_daemon_004_no_other_line_admits() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    local(&env).does("secrets.generate", json!({"name": "a-long-name"}));
    let preamble = "\\{\"trusted\":(false|true|null),\"device\":\"[a-z-]{0,6}\"\\}";
    let lines = prop_oneof!["[^\n]{0,80}", preamble];
    let mut runner = TestRunner::new(ProptestConfig {
        cases: 128,
        failure_persistence: None,
        ..ProptestConfig::default()
    });
    let held = runner.run(&lines, |line| {
        let mut client = RpcClient::connect(&env.ingress_sock());
        client.send_raw(&line);
        let mut said = String::new();
        let read = client.reader.read_line(&mut said).unwrap_or(0);
        prop_assert_eq!(read, 0, "{} was answered {}", line, said);
        Ok(())
    });
    held.unwrap();
}
