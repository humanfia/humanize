//! Prices, models and releases, held to what the Python daemon's own functions said
//! (`tests/catalogue/oracle.py`), and served by a daemon in a home of its own.

mod common;

use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Read as _};
use std::net::TcpListener;
use std::path::Path;
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant};

use common::{DaemonGuard, IsolatedEnv, RpcClient, double};
use flate2::read::GzDecoder;
use hmz_daemon::catalogue::listing::Spending;
use hmz_daemon::catalogue::{Listing, figures, loose, published, spelling};
use hmz_daemon::lifecycle::telemetry;
use hmz_daemon::seam::money::Counting;
use hmz_daemon::seam::reach::Prices;
use hmz_daemon::wire::harness::Usage;
use hmz_daemon::wire::pyjson;
use proptest::prelude::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

/// Every line of one kind the oracle wrote, with the price list written last before it.
fn told(kind: &str, mut each: impl FnMut(&Value, &Listing)) {
    let at = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/catalogue/golden.jsonl.gz");
    let lines = BufReader::new(GzDecoder::new(std::fs::File::open(at).unwrap())).lines();
    let (mut listing, mut seen) = (Listing::default(), 0);
    for line in lines {
        let said: Value = serde_json::from_str(&line.unwrap()).unwrap();
        if said["is_"] == "list" {
            let kept = serde_json::from_str(text(&said["kept"])).unwrap();
            listing = published::kept(&kept, Path::new("/run/prices.json")).unwrap();
        }
        if said["is_"] == kind {
            seen += 1;
            each(&said, &listing);
        }
    }
    assert!(seen >= 20, "{seen} of {kind}");
}

fn text(said: &Value) -> &str {
    said.as_str().unwrap()
}

fn pairs(said: &Value) -> Vec<(&str, f64)> {
    let each = said.as_array().unwrap().iter();
    each.map(|one| (text(&one[0]), one[1].as_f64().unwrap()))
        .collect()
}

#[test]
fn a_model_is_looked_up_as_python_did() {
    told("keys", |said, _| {
        assert_eq!(
            json!(spelling::keys(text(&said["model"]))),
            said["keys"],
            "{said}"
        );
    });
}

/// `prices.json` as Python wrote it, to the byte, or the same refusal.
#[test]
fn a_published_list_is_kept_as_python_kept_it() {
    told("list", |said, _| {
        let list = loose::read(text(&said["said"]).as_bytes()).unwrap();
        let kept = published::trimmed(&list, "https://a/é", "\"tag\"", 1790000000.25);
        match kept {
            Ok(kept) => {
                assert_eq!(said["error"], "");
                let kept = kept.unwrap_or(Value::Null);
                assert_eq!(
                    pyjson::dumps(&kept, pyjson::Style::DEFAULT),
                    text(&said["kept"])
                );
            }
            Err(why) => assert_eq!(why.0, text(&said["error"])),
        }
    });
}

/// To the last bit, but for the sign of a NaN, which no arithmetic promises.
fn is_same(one: f64, other: f64) -> bool {
    one.to_bits() == other.to_bits() || one.is_nan() && other.is_nan()
}

/// REQ-DAEMON-044: what tokens cost, to the last bit, what of them has no price, and whether that
/// is all they cost.
#[test]
fn tokens_cost_what_python_said_they_do() {
    let mut complete = 0;
    told("quote", |said, listing| {
        let model = text(&said["model"]);
        assert_eq!(
            json!(listing.price(model).map(|one| &one.model)),
            said["found"]
        );
        let spending = Spending {
            usage: pairs(&said["usage"]),
            hour: said["hour"].as_f64().unwrap(),
            tiered: pairs(&said["tiered"]),
        };
        let dollars: f64 = text(&said["dollars"]).parse().unwrap();
        let found = listing.reckon(model, &spending);
        assert!(
            is_same(found.dollars, dollars),
            "{} of {said}",
            found.dollars
        );
        assert_eq!(json!(found.missing), said["missing"], "{said}");
        assert_eq!(json!(found.complete), said["complete"], "{said}");
        assert_eq!(json!(found.priced), said["priced"], "{said}");
        complete += i32::from(found.complete);

        // As a harness driver's `turn.usage` is priced, whose kinds come by name.
        let by_name = |all: &[(&str, f64)]| -> BTreeMap<String, f64> {
            all.iter().map(|one| (one.0.to_owned(), one.1)).collect()
        };
        let (kinds, tiered) = (by_name(&spending.usage), by_name(&spending.tiered));
        if spending.usage.is_sorted() && spending.tiered.is_sorted() {
            let usage = Usage {
                kinds,
                hour: Some(spending.hour),
                tiered: Some(tiered),
            };
            let quote = listing.quote(model, &usage).unwrap();
            assert!(is_same(quote.dollars, dollars));
            assert_eq!(json!(quote.complete), said["complete"]);
            assert_eq!(quote.counting == Counting::Exact, quote.complete);
        }
    });
    assert!(complete >= 50, "{complete} quotes in full");
}

#[test]
fn a_request_is_marked_as_python_marked_it() {
    told("marks", |said, listing| {
        let marks = listing.tiered(
            &pairs(&said["request"]),
            text(&said["model"]),
            said["hour"].as_f64().unwrap(),
            text(&said["tier"]),
            text(&said["place"]),
        );
        let marks: Vec<_> = marks.iter().map(|one| (one.0.as_str(), one.1)).collect();
        assert_eq!(marks, pairs(&said["marks"]), "{said}");
    });
}

/// What a harness driver is handed is the list in its published form: read again, it prices all
/// as the reading it was made of.
#[test]
fn a_sheet_read_again_is_the_same_list() {
    told("list", |_, listing| {
        let sheet = listing.sheet();
        let again = published::trimmed(&sheet, "", "", 0.0).unwrap();
        let again = published::kept(&again.unwrap_or_default(), Path::new("/")).unwrap();
        let empty = listing.is_empty();
        assert!(again == *listing || empty && again.is_empty(), "{sheet}");
    });
}

#[test]
fn figures_are_said_as_python_said_them() {
    told("figure", |said, _| {
        let of = said["of"].as_f64().unwrap();
        assert_eq!(figures::thousands(of), text(&said["thousands"]), "{of}");
        assert_eq!(figures::lasting(of), text(&said["lasting"]), "{of}");
        assert_eq!(figures::money(of, true), text(&said["money"]), "{of}");
        assert_eq!(figures::money(of, false), text(&said["more"]), "{of}");
        assert_eq!(
            figures::sized(of.max(0.0) as u64),
            text(&said["sized"]),
            "{of}"
        );
    });
    for odd in [f64::NAN, f64::INFINITY] {
        assert_eq!(figures::money(odd, true), "$?");
        assert_eq!(figures::money(odd, false), "$?");
    }
    let agents = [
        ("ClaudeCodeAgent#abcdef", "claude#abcd"),
        ("CodexCLI#12", "codex#12"),
        ("KimiAgent#xyz9", "kimi#xyz9"),
        ("builder", "builder"),
        ("a-very-long-agent-name-indeed", "a-very-long-agen"),
    ];
    for (agent, said) in agents {
        assert_eq!(figures::short(agent), said);
    }
    let kinds = ["input", "output", "cache_read", "cache_write", "reasoning"];
    assert_eq!(figures::KINDS, kinds);
}

/// What a report and an exported bundle strike out of a text.
#[test]
fn credentials_are_struck_out_as_python_struck_them() {
    told("text", |said, _| {
        let struck = telemetry::scrubbed(text(&said["said"]), "[gone]");
        assert_eq!(struck, text(&said["scrubbed"]), "{said}");
    });
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(400))]

    /// A sum of money is never less than any part of it, nor told for complete where a kind has
    /// no price; and reading a price never goes by a neighbor's.
    #[test]
    fn more_tokens_never_cost_less(
        rates in proptest::collection::btree_map("input|output|cache_read|cache_write", 0.0..100.0f64, 1..4),
        spent in proptest::collection::btree_map("input|output|cache_read|cache_write|reasoning", 0.0..1e7f64, 0..5),
        more in 0.0..1e7f64,
    ) {
        let item = |(kind, rate): (&String, &f64)| json!({"category": format!("{kind}_tokens"), "price": rate});
        let list = json!({
            "currency": "USD", "unit": "per 1M tokens",
            "versions": [{"date": "2026-01-01", "models": [
                {"id": "gpt-5.6-sol", "pricingItems": rates.iter().map(item).collect::<Vec<_>>()},
            ]}],
        });
        let kept = published::trimmed(&list, "", "", 0.0).unwrap().unwrap();
        let listing = published::kept(&kept, Path::new("/")).unwrap();
        let usage = |kinds: &BTreeMap<String, f64>| Usage { kinds: kinds.clone(), ..Usage::default() };
        let quote = listing.quote("openai/gpt-5.6-sol", &usage(&spent)).unwrap();
        let mut larger = spent.clone();
        *larger.entry("input".to_owned()).or_insert(0.0) += more;
        prop_assert!(listing.quote("gpt-5.6-sol", &usage(&larger)).unwrap().dollars >= quote.dollars);
        let billed = |kind: &str| if kind == "reasoning" { "output".to_owned() } else { kind.to_owned() };
        let all = spent.iter().all(|one| *one.1 <= 0.0 || rates.contains_key(&billed(one.0)));
        prop_assert_eq!(quote.complete, all);
        let neighbor = listing.quote("gpt-5.6", &usage(&spent)).unwrap();
        prop_assert_eq!(neighbor.dollars, 0.0);
        prop_assert_eq!(neighbor.complete, spent.values().all(|one| *one <= 0.0));
    }
}

/// The newest release is read from the source the settings name as a hello asks for it to be
/// learned, and kept.
#[test]
fn the_newest_release_is_learned_from_the_source_the_settings_name() {
    let env = IsolatedEnv::new();
    let kept = env.runtime().join("hmz/releases.json");
    let source = env.tmp.path().join("pypi.json");
    std::fs::write(&source, r#"{"info": {"version": "99.1.0"}}"#).unwrap();
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    let settings = format!("releases = {:?}\n", source.to_str().unwrap());
    std::fs::write(env.settings_toml(), settings).unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    let client_is = json!({"name": "t", "kind": "cli"});
    let said = json!({"protocol": "4.16.0", "client": client_is, "newest": true});
    let answer = client.call("session.hello", said);
    // This build is of a source tree, which is behind no release.
    assert_eq!(answer["result"]["newer"], "", "{answer}");
    assert_eq!(
        std::fs::read_to_string(&kept).unwrap(),
        r#"{"latest": "99.1.0"}"#
    );
}

/// Every variable a proxy is named by.
const PROXIES: [&str; 8] = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
];

/// Listens on this machine, hanging up on whoever comes, and says what each said first.
fn overhears() -> (String, Receiver<Vec<u8>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let at = listener.local_addr().unwrap().to_string();
    let (says, heard) = channel();
    std::thread::spawn(move || {
        for one in listener.incoming() {
            let mut one = one.unwrap();
            one.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let mut first = [0; 512];
            let read = one.read(&mut first).unwrap_or(0);
            if says.send(first[..read].to_vec()).is_err() {
                return;
            }
        }
    });
    (at, heard)
}

/// A daemon that asks `releases` which is the newest, with these proxies in its environment.
fn behind(env: &IsolatedEnv, releases: &str, proxies: &[(&str, String)]) -> DaemonGuard {
    std::fs::write(
        env.settings_toml(),
        format!("prices = false\nreleases = {releases:?}\n"),
    )
    .unwrap();
    let mut command = env.cmd();
    for one in PROXIES {
        command.env_remove(one);
    }
    command.envs(proxies.iter().map(|one| (one.0, &one.1)));
    env.spawns(command)
}

/// `effects.yaml`, `env.read`: a list is read through the proxy the environment names, but for
/// what that has reached without one.
#[test]
fn a_list_is_read_through_the_proxy_the_environment_names() {
    let first = |releases: &str, proxies: &[(&str, String)], heard: &Receiver<Vec<u8>>| {
        let env = IsolatedEnv::new();
        let _daemon = behind(&env, releases, proxies);
        heard.recv_timeout(Duration::from_secs(20)).unwrap()
    };
    let (at, heard) = overhears();
    let away = "https://releases.invalid/newest";
    let http = format!("http://{at}");
    for named in ["HTTPS_PROXY", "https_proxy", "ALL_PROXY"] {
        let said = first(away, &[(named, http.clone())], &heard);
        let said = String::from_utf8_lossy(&said).into_owned();
        assert!(
            said.starts_with("CONNECT releases.invalid:443 "),
            "{named}: {said}"
        );
    }
    // The greeting of SOCKS 5.
    let socks = [("ALL_PROXY", format!("socks5h://{at}"))];
    assert_eq!(first(away, &socks, &heard)[0], 5);
    // The handshake of TLS, with nothing before it.
    let (own, direct) = overhears();
    let but = [("HTTPS_PROXY", http), ("NO_PROXY", "127.0.0.1".to_owned())];
    let said = first(&format!("https://{own}/newest"), &but, &direct);
    assert_eq!(said[0], 0x16);
    assert!(heard.try_recv().is_err(), "the proxy was asked too");
}

/// `effects.yaml`, `network.outbound`: an archive is downloaded through no proxy.
#[test]
fn an_archive_is_downloaded_through_no_proxy() {
    let env = IsolatedEnv::new();
    let ((proxy, asked), (own, direct)) = (overhears(), overhears());
    let named = ["HTTPS_PROXY", "ALL_PROXY"].map(|one| (one, format!("http://{proxy}")));
    let _daemon = behind(&env, "", &named);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let url = format!("https://{own}/theirs.tar.gz");
    client.call("flowverses.add", json!({"url": url, "name": "theirs"}));
    client.call("flowverses.fetch", json!({"name": "theirs"}));
    let said = direct.recv_timeout(Duration::from_secs(20)).unwrap();
    assert_eq!(said[0], 0x16);
    assert!(asked.try_recv().is_err(), "the proxy was asked");
}

#[test]
fn a_release_that_may_not_be_asked_for_is_not() {
    let env = IsolatedEnv::new();
    let kept = env.runtime().join("hmz/releases.json");
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(env.settings_toml(), "releases = false\n").unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    let client_is = json!({"name": "t", "kind": "cli"});
    let said = json!({"protocol": "4.16.0", "client": client_is, "newest": true});
    assert_eq!(client.call("session.hello", said)["result"]["newer"], "");
    assert!(!kept.exists());
}

/// The runners of a home, ended with the test: they outlive their daemon.
struct Runners<'a>(&'a IsolatedEnv);

impl Drop for Runners<'_> {
    fn drop(&mut self) {
        let hosts = std::fs::read_dir(self.0.runtime().join("hmz/hosts"));
        for one in hosts.into_iter().flatten().flatten() {
            let said = std::fs::read(one.path()).unwrap_or_default();
            let said: Value = serde_json::from_slice(&said).unwrap_or_default();
            if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
                let pid = nix::unistd::Pid::from_raw(pid as i32);
                let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
    }
}

/// Has a chat of one turn, and gives what its result says.
fn chats(env: &IsolatedEnv, client: &mut RpcClient) -> Value {
    let workspace = env.workspace.to_str().unwrap();
    let given = json!({"workspace": workspace, "agent": "double/m:high", "task": "echo hi"});
    let slot = client.does("chat.start", given)["slot"].clone();
    let given = json!({"workspace": workspace, "slot": slot});
    client.does("epic.attach", given.clone());
    let until = |client: &mut RpcClient, is: &dyn Fn(&Value) -> bool| loop {
        let said = client.next().expect("the chat goes on")["params"]["message"].take();
        if is(&said) {
            break said;
        }
    };
    let result = until(client, &|one| one["kind"] == "result");
    until(client, &|one| one["type"] == "asked");
    let mut said = given;
    said["text"] = json!("");
    client.does("chat.say", said);
    until(client, &|one| one["type"] == "ended");
    result
}

/// REQ-DAEMON-044: a turn is priced by the list its session was opened with, which the first chat
/// of a machine that has none has fetched for those after it.
#[test]
fn req_daemon_044_a_turn_is_priced_by_the_list_its_driver_was_handed() {
    let env = IsolatedEnv::new();
    let kept = env.runtime().join("hmz/prices.json");
    let source = env.tmp.path().join("published.json");
    let list = json!({"currency": "USD", "unit": "per 1M tokens", "versions": [
        {"date": "2026-09-01", "models": [{"id": "m", "pricingItems": [
            {"category": "input_tokens", "price": 100}, {"category": "output_tokens", "price": 1000},
        ]}]},
    ]});
    std::fs::write(&source, list.to_string()).unwrap();
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    let settings = format!("prices = {:?}\n", source.to_str().unwrap());
    std::fs::write(env.settings_toml(), settings).unwrap();
    let _runners = Runners(&env);
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    client.does(
        "harnessdrivers.install",
        json!({"source": double("harness")}),
    );

    chats(&env, &mut client);
    let until = Instant::now() + Duration::from_secs(10);
    while !kept.exists() && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(20));
    }
    let kept: Value = serde_json::from_slice(&std::fs::read(&kept).unwrap()).unwrap();
    assert_eq!(
        kept["models"]["m"]["per_million"],
        json!({"input": 100.0, "output": 1000.0})
    );
    let priced = chats(&env, &mut client);
    assert_eq!(
        priced["cost"],
        json!(10.0 * 100.0 / 1e6 + 3.0 * 1000.0 / 1e6),
        "{priced}"
    );

    let heard = env.data.join("hmz/harnessdrivers/double/heard.jsonl");
    let heard = std::fs::read_to_string(heard).unwrap();
    // What it hears now is written there meanwhile.
    let (whole, _) = heard.rsplit_once('\n').unwrap();
    let opened = whole
        .lines()
        .map(|one| serde_json::from_str::<Value>(one).unwrap())
        .rfind(|one| one["method"] == "session.open");
    let handed = &opened.unwrap()["params"]["prices"]["$blob"]["sha256"];
    let sheet = published::sheet(&published::kept(&kept, Path::new("/")).unwrap());
    assert_eq!(*handed, hex::encode(Sha256::digest(sheet.to_string())));
}
