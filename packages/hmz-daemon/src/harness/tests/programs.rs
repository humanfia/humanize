//! What a driver has its owner start, over a driver of the test's own and a double of the
//! controller.

use std::sync::atomic::{AtomicUsize, Ordering};

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use proptest::prelude::*;
use serde_json::Value;

use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::harness::Owning;
use crate::wire::harness::{DriverHelloResult, OUTPUT};
use crate::wire::peer::CallError;
use crate::wire::{Call, Fault, Peer, PeerConfig, Serve};

/// The most that may be sent and not acknowledged.
const MOST: usize = 1_048_576;

/// How a driver acknowledges what it is sent.
#[derive(Debug, Clone, Copy)]
pub(in crate::harness) enum Takes {
    AtOnce,
    /// Each after so many milliseconds of its own.
    Late(u64),
    /// Only once nothing more comes, the last first.
    Together,
    /// With an error, at once.
    Refusing,
}

#[derive(Default)]
pub(in crate::harness) struct Got {
    pub out: [Vec<u8>; 2],
    /// What was sent and not acknowledged, now and at the most.
    open: usize,
    most: usize,
    longest: usize,
    /// How it was told to have ended, each time.
    pub exited: Vec<Value>,
    /// What was not acknowledged as it was.
    early: usize,
    waiting: Vec<(Call, usize)>,
}

struct Driver {
    /// What its profile says beside.
    also: Value,
    takes: Takes,
    got: Arc<Mutex<Got>>,
    count: AtomicUsize,
}

impl Serve for Driver {
    fn serve(&self, call: Call) {
        let mut got = lock(&self.got);
        match call.method.as_str() {
            "process.output" => {
                let data = STANDARD.decode(call.params["data"].as_str().unwrap());
                let data = data.unwrap();
                let size = data.len();
                got.out[usize::from(call.params["stream"] == "stderr")].extend(data);
                got.open += size;
                got.most = got.most.max(got.open);
                got.longest = got.longest.max(size);
                let count = self.count.fetch_add(1, Ordering::SeqCst) as u64;
                let shared = self.got.clone();
                match self.takes {
                    Takes::AtOnce => {
                        got.open -= size;
                        call.answer(json!({}));
                    }
                    Takes::Refusing => {
                        got.open -= size;
                        call.fail(Fault::of(404, "NotFound", "What is that?"));
                    }
                    Takes::Late(most) => {
                        tokio::spawn(async move {
                            let late = Duration::from_millis(count * 7 % (most + 1));
                            tokio::time::sleep(late).await;
                            lock(&shared).open -= size;
                            call.answer(json!({}));
                        });
                    }
                    Takes::Together => {
                        got.waiting.push((call, size));
                        tokio::spawn(async move {
                            tokio::time::sleep(Duration::from_millis(3)).await;
                            let mut got = lock(&shared);
                            if count + 1 < got.waiting.len() as u64 {
                                return;
                            }
                            while let Some((call, size)) = got.waiting.pop() {
                                got.open -= size;
                                call.answer(json!({}));
                            }
                        });
                    }
                }
            }
            "process.exited" => {
                got.early = got.open;
                got.exited.push(Value::Object(call.params.clone()));
                call.answer(json!({}));
            }
            "driver.info" => call.answer(info(&self.also)),
            // By what was found of the CLI, as its driver was recorded to say.
            "mirror.programs" => {
                let mut beside = self.also["beside"].as_array().into_iter().flatten();
                let of = beside.find(|one| {
                    ["program", "shebang"]
                        .iter()
                        .all(|name| one[name] == call.params[*name])
                });
                match of {
                    Some(of) => call.answer(json!({"programs": of["programs"]})),
                    None => call.fail(Fault::of(404, "NotFound", "Which program is that?")),
                }
            }
            method => panic!("nobody asks a driver {method} here"),
        }
    }
}

fn info(also: &Value) -> Value {
    let mut info = json!({
        "profile": {
            "name": "acme", "aliases": ["acme"], "home_var": "ACME_HOME", "home_dir": ".acme",
            "logs": [], "efforts": [], "rewrites": ["config.toml"], "sessions": ["sessions/*"],
        },
        "models": null, "accounts": null, "mirror": null, "adoption": null, "tally": null,
        "install": null, "traces": false, "skills": false,
    });
    for (name, one) in also.as_object().unwrap() {
        match name.as_str() {
            "beside" => {}
            "mirror" => info["mirror"] = one.clone(),
            name => info["profile"][name] = one.clone(),
        }
    }
    info
}

/// A driver, and its owner, which starts programs by the double where it said that it does.
pub(in crate::harness) struct Pair {
    driver: Peer,
    owner: Peer,
    pub owning: Arc<Owning>,
    pub got: Arc<Mutex<Got>>,
    pub far: Arc<FakeController>,
}

impl Pair {
    fn new(
        starts: Option<bool>,
        takes: Takes,
        script: impl Fn(&Asks) -> Does + Send + Sync + 'static,
    ) -> Self {
        Self::of(json!({}), starts, takes, script)
    }

    /// One whose profile says this besides.
    pub fn of(
        also: Value,
        starts: Option<bool>,
        takes: Takes,
        script: impl Fn(&Asks) -> Does + Send + Sync + 'static,
    ) -> Self {
        let far = FakeController::new(script);
        let owning = Arc::new(Owning::elsewhere(far.clone()));
        let got = Arc::<Mutex<Got>>::default();
        let driver = Driver {
            also,
            takes,
            got: got.clone(),
            count: AtomicUsize::new(0),
        };
        let (here, there) = tokio::io::duplex(1 << 16);
        let (from, to) = tokio::io::split(here);
        let owner = Peer::new(from, to, PeerConfig::DRIVER, owning.clone());
        let (from, to) = tokio::io::split(there);
        let driver = Peer::new(from, to, PeerConfig::DRIVER, Arc::new(driver));
        let pair = Self {
            driver,
            owner,
            owning,
            got,
            far,
        };
        if let Some(starts) = starts {
            pair.greets(starts);
        }
        pair
    }

    /// Is over as its driver's process is gone, all that was of it ended.
    pub async fn goes(&self) {
        self.owner.close();
        let mut over = self.owning.over();
        let over = over.wait_for(|over| *over);
        let over = tokio::time::timeout(Duration::from_secs(20), over).await;
        over.unwrap().unwrap();
    }

    fn greets(&self, starts: bool) {
        let mut hello = json!({"protocol": "1"});
        if starts {
            hello["starts"] = "owner".into();
        }
        let hello: DriverHelloResult = serde_json::from_value(hello).unwrap();
        self.owning.greeted(&hello);
    }

    pub async fn asks(&self, method: &str, params: Value) -> Result<Value, String> {
        let said = self.driver.call(method, params);
        let said = tokio::time::timeout(Duration::from_secs(60), said).await;
        said.expect("no answer").map_err(|why| match why {
            CallError::Refused(fault) => fault.kind().to_owned(),
            why => why.to_string(),
        })
    }

    /// The kind of a refusal, and why.
    pub async fn refuses(&self, method: &str, params: Value) -> (String, String) {
        match self.driver.call(method, params).await.unwrap_err() {
            CallError::Refused(fault) => (fault.kind().to_owned(), fault.message),
            why => panic!("{why}"),
        }
    }

    async fn starts(&self) -> String {
        let said = self.asks("process.start", program()).await.unwrap();
        said["process"].as_str().unwrap().to_owned()
    }

    async fn exits(&self) {
        waited("process.exited", || !lock(&self.got).exited.is_empty()).await;
    }
}

fn program() -> Value {
    json!({"account": null, "argv": ["sh"]})
}

/// Pieces of what a program writes, no two bytes near each other alike.
fn pieces() -> impl Strategy<Value = Vec<(u8, Vec<u8>)>> {
    let small = 1_usize..5_000;
    let large = 5_000_usize..700_000;
    let size = prop_oneof![4 => small, 1 => large];
    let piece = (1_u8..=2, size, any::<u8>());
    let written = |(stream, size, from): (u8, usize, u8)| {
        let data = (0..size).map(|at| (at % 251) as u8 ^ from);
        (stream, data.collect())
    };
    proptest::collection::vec(piece.prop_map(written), 0..24)
}

fn takes() -> impl Strategy<Value = Takes> {
    prop_oneof![
        Just(Takes::AtOnce),
        (1_u64..6).prop_map(Takes::Late),
        Just(Takes::Together),
        Just(Takes::Refusing),
    ]
}

fn runs(does: impl Future<Output = Result<(), TestCaseError>>) -> Result<(), TestCaseError> {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build();
    runtime.unwrap().block_on(does)
}

fn whole(all: &[(u8, Vec<u8>)]) -> [Vec<u8>; 2] {
    [1, 2].map(|stream| {
        let of = all.iter().filter(|one| one.0 == stream);
        of.flat_map(|one| one.1.clone()).collect()
    })
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// INV-HRNDRV-007, INV-HRNDRV-008, REQ-HRNDRV-057: all a program writes reaches its driver once
    /// and in order, a mebibyte at most of it unacknowledged, and then how it ended.
    #[test]
    fn inv_hrndrv_007_008_output_is_whole_in_order_and_held(
        all in pieces(), takes in takes(), code in 0_i32..256,
    ) {
        runs(async move {
            let want = whole(&all);
            let pair = Pair::new(Some(true), takes, move |_| Does::Writes(all.clone(), code));
            let id = pair.starts().await;
            pair.exits().await;
            let got = lock(&pair.got);
            prop_assert!(got.out == want, "{takes:?}: {:?}", got.out.each_ref().map(Vec::len));
            prop_assert!(got.most <= MOST, "{} at once", got.most);
            prop_assert!(got.longest <= OUTPUT);
            prop_assert_eq!(got.early, 0);
            let exited = json!({"process": id, "code": code, "signal": null});
            prop_assert_eq!(&got.exited, &[exited]);
            Ok(())
        })?;
    }

    /// INV-HRNDRV-007, INV-HRNDRV-008: one stopped amid what it writes is told of in order up to
    /// there, with no gap, and its end last.
    #[test]
    fn inv_hrndrv_007_008_output_cut_short_has_no_gap(
        all in pieces(), takes in takes(), after in 0_usize..400_000,
    ) {
        runs(async move {
            let want = whole(&all);
            let most = want.iter().map(Vec::len).sum::<usize>();
            let pair = Pair::new(Some(true), takes, move |_| Does::Writes(all.clone(), 0));
            let id = pair.starts().await;
            waited("some output", || {
                let got = lock(&pair.got);
                let so_far = got.out.iter().map(Vec::len).sum::<usize>();
                so_far >= after.min(most) || !got.exited.is_empty()
            })
            .await;
            let stops = json!({"process": id, "grace_ms": 0});
            let how = pair.asks("process.stop", stops).await.unwrap();
            pair.exits().await;
            let got = lock(&pair.got);
            for (got, want) in got.out.iter().zip(&want) {
                prop_assert!(want.starts_with(got), "{} of {}", got.len(), want.len());
            }
            if how["code"] == 0 {
                prop_assert!(got.out == want);
            }
            prop_assert!(got.most <= MOST, "{} at once", got.most);
            prop_assert_eq!(got.early, 0);
            let exited = json!({"process": id, "code": how["code"], "signal": how["signal"]});
            prop_assert_eq!(&got.exited, &[exited]);
            Ok(())
        })?;
    }

    /// INV-HRNDRV-007: one run to its end is answered with all it wrote.
    #[test]
    fn inv_hrndrv_007_one_run_to_its_end_is_answered_whole(all in pieces()) {
        runs(async move {
            let want = whole(&all).map(|one| STANDARD.encode(one));
            let pair = Pair::new(Some(true), Takes::AtOnce, move |_| Does::Writes(all.clone(), 5));
            let said = pair.asks("process.run", program()).await.unwrap();
            prop_assert!(said["out"] == want[0] && said["err"] == want[1]);
            prop_assert_eq!(&said["code"], 5);
            prop_assert_eq!(&said["timed_out"], false);
            Ok(())
        })?;
    }
}

fn echoes(_: &Asks) -> Does {
    Does::Echoes
}

/// Each of the methods of 1.2.0 a driver calls, with parameters it takes.
fn calls() -> [(&'static str, Value); 10] {
    [
        ("process.start", program()),
        ("process.run", program()),
        ("process.write", json!({"process": "p"})),
        ("process.signal", json!({"process": "p", "signal": 15})),
        ("process.stop", json!({"process": "p"})),
        ("process.look", json!({"process": "p"})),
        ("home.open", json!({"account": null})),
        ("home.write", json!({"home": "h"})),
        ("home.close", json!({"home": "h"})),
        ("work.read", json!({"session_id": "s", "path": "a"})),
    ]
}

/// REQ-HRNDRV-048: a driver that does not say `starts` has nothing started for it.
#[tokio::test]
async fn req_hrndrv_048_a_driver_of_before_is_refused_what_is_new() {
    let pair = Pair::new(Some(false), Takes::AtOnce, echoes);
    for (method, params) in calls() {
        let refused = pair.asks(method, params).await;
        assert_eq!(refused.unwrap_err(), "UnsupportedOperation", "{method}");
    }
    assert_eq!(pair.far.calls(), []);
}

/// REQ-HRNDRV-048: what is asked ahead of the answer to a hello waits for what that says.
#[tokio::test]
async fn req_hrndrv_048_what_is_asked_ahead_of_hello_waits_for_it() {
    for says in [true, false] {
        let pair = Pair::new(None, Takes::AtOnce, echoes);
        let asked = pair.asks("process.start", program());
        tokio::pin!(asked);
        let early = tokio::time::timeout(Duration::from_millis(100), &mut asked).await;
        assert!(early.is_err(), "{early:?}");
        assert_eq!(pair.far.called("turns.start"), 0);
        pair.greets(says);
        assert_eq!(asked.await.is_ok(), says);
    }
}

/// Nothing says what a program of a session nobody has is held to: none is started, and no home
/// is opened, for one.
#[tokio::test]
async fn what_names_a_session_there_is_not_is_refused() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    for (method, mut params) in calls() {
        let takes = ["process.start", "process.run", "home.open", "work.read"];
        if !takes.contains(&method) {
            continue;
        }
        params["session_id"] = "s".into();
        params.as_object_mut().unwrap().remove("account");
        let refused = pair.asks(method, params).await;
        assert_eq!(refused.unwrap_err(), "NotFound", "{method}");
    }
    assert_eq!(pair.far.calls(), []);
}

#[tokio::test]
async fn what_the_contract_does_not_allow_is_refused() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    let id = pair.starts().await;
    let long = STANDARD.encode(vec![0; 8_388_609]);
    for (method, params, kind) in [
        ("process.start", json!({"argv": ["sh"]}), "InvalidParams"),
        (
            "process.start",
            json!({"account": null, "argv": [""]}),
            "InvalidParams",
        ),
        (
            "process.start",
            json!({"account": null, "argv": ["sh"], "callbacks": true}),
            "InvalidParams",
        ),
        (
            "process.start",
            json!({"account": null, "argv": ["sh"], "env": {"A=B": ""}}),
            "InvalidParams",
        ),
        (
            "process.start",
            json!({"account": null, "argv": ["sh"], "answered": [["a", "/b"]]}),
            "InvalidParams",
        ),
        (
            "process.start",
            json!({"account": null, "argv": ["no-such-program-anywhere"]}),
            "HarnessNotInstalled",
        ),
        (
            "process.start",
            json!({"account": null, "argv": ["sh"], "home": "h"}),
            "NotFound",
        ),
        (
            "process.write",
            json!({"process": id, "data": "?"}),
            "InvalidParams",
        ),
        (
            "process.write",
            json!({"process": id, "data": long}),
            "InvalidParams",
        ),
        ("process.write", json!({"process": "p"}), "NotFound"),
        (
            "process.signal",
            json!({"process": "p", "signal": 1}),
            "NotFound",
        ),
        (
            "process.signal",
            json!({"process": id, "signal": 65}),
            "InvalidParams",
        ),
        (
            "process.signal",
            json!({"process": id, "signal": 2, "pids": [1]}),
            "UnsupportedOperation",
        ),
        ("process.stop", json!({"process": "p"}), "NotFound"),
        (
            "process.stop",
            json!({"process": id, "grace_ms": 15_001}),
            "InvalidParams",
        ),
        ("process.look", json!({"process": "p"}), "NotFound"),
        ("home.open", json!({}), "InvalidParams"),
        (
            "home.open",
            json!({"account": null, "reads": ["../a"]}),
            "InvalidParams",
        ),
        (
            "home.open",
            json!({"account": null, "scoped": [["a", "b"]]}),
            "InvalidParams",
        ),
        ("home.write", json!({"home": "h"}), "NotFound"),
    ] {
        let refused = pair.asks(method, params.clone()).await;
        let shown: String = params.to_string().chars().take(100).collect();
        assert_eq!(refused.unwrap_err(), kind, "{method} {shown}");
    }
}

/// What is typed reaches a program in the order it was asked in, and its end closes it.
#[tokio::test]
async fn what_is_typed_is_typed_in_order() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    let id = pair.starts().await;
    let mut writes = Vec::new();
    for one in 0..50_u8 {
        let params = json!({"process": id, "data": STANDARD.encode([one; 100])});
        writes.push(pair.asks("process.write", params));
    }
    writes.push(pair.asks("process.write", json!({"process": id, "eof": true})));
    let all = futures_util::future::join_all(writes).await;
    assert!(
        all[..50]
            .iter()
            .all(|one| one.as_ref().unwrap()["open"] == true)
    );
    pair.exits().await;
    let want: Vec<u8> = (0..50_u8).flat_map(|one| [one; 100]).collect();
    assert_eq!(lock(&pair.got).out[0], want);
    // Its end was told, and only what became of it is asked from then on.
    let of = json!({"process": id});
    waited("the end be known", || pair.far.called("turns.stdin") == 51).await;
    let gone = async || pair.asks("process.write", of.clone()).await.is_err();
    while !gone().await {}
    assert_eq!(
        pair.asks("process.look", of.clone()).await.unwrap()["running"],
        false
    );
    let ended = json!({"code": 0, "signal": null});
    assert_eq!(pair.asks("process.stop", of.clone()).await, Ok(ended));
}

/// A program whose processes are not to be seen here is asked to end, and killed where it does not.
#[tokio::test]
async fn one_that_does_not_end_is_killed_by_whoever_started_it() {
    let pair = Pair::new(Some(true), Takes::AtOnce, |_| Does::Outlives);
    let id = pair.starts().await;
    let stop = json!({"process": id, "grace_ms": 50});
    let how = pair.asks("process.stop", stop).await.unwrap();
    assert_eq!(how, json!({"code": null, "signal": 9}));
    let signals = pair.far.calls().into_iter();
    let signals = signals
        .filter(|one| one.0 == "turns.signal")
        .map(|one| one.1);
    let signals: Vec<_> = signals
        .map(|one| (one["sig"].clone(), one["tree"].clone()))
        .collect();
    assert_eq!(signals, [(json!(15), json!(true)), (json!(9), json!(true))]);
}

/// A run that takes too long, or is given up, is ended.
#[tokio::test]
async fn a_run_is_stopped_as_its_time_is_over_or_it_is_given_up() {
    let pair = Pair::new(Some(true), Takes::AtOnce, |_| Does::Echoes);
    // Echoes until its input ends: this one's does at once.
    let said = pair.asks("process.run", program()).await.unwrap();
    assert_eq!(
        (&said["code"], &said["timed_out"]),
        (&json!(0), &json!(false))
    );

    let endless = |_: &Asks| Does::Writes(vec![(1, vec![7; 10]); 1_000_000], 0);
    let pair = Pair::new(Some(true), Takes::AtOnce, endless);
    let mut asked = program();
    asked["timeout_ms"] = 30.into();
    let said = pair.asks("process.run", asked).await.unwrap();
    assert_eq!(
        (&said["signal"], &said["timed_out"]),
        (&json!(15), &json!(true))
    );

    let mut asked = pair.driver.request("process.run", program()).unwrap();
    waited("a second program", || pair.far.called("turns.start") == 2).await;
    asked.cancel();
    let Err(CallError::Refused(why)) = asked.wait().await else {
        panic!("it goes on");
    };
    assert_eq!(why.kind(), "Cancelled");
    assert_eq!(pair.far.called("turns.signal"), 2);
}

/// All a driver had started ends with it, and what it opened is closed.
#[tokio::test]
async fn nothing_is_left_of_a_driver_that_is_gone() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    pair.starts().await;
    let opened = pair
        .asks("home.open", json!({"account": null}))
        .await
        .unwrap();
    let mut second = program();
    second["home"] = opened["home"].clone();
    pair.asks("process.start", second).await.unwrap();
    pair.goes().await;
    assert_eq!(pair.far.called("turns.signal"), 2);
    assert_eq!(pair.far.called("homes.close"), 1);
}

/// REQ-HRNDRV-053, REQ-HRNDRV-054: what a home is said to be is what the controller is to build.
#[tokio::test]
async fn req_hrndrv_053_a_home_is_built_of_what_was_said_of_it() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    let asked = json!({
        "account": null, "rewrites": ["mcp.json"], "without": ["*.db"],
        "scoped": [["given", "/run/given"]],
    });
    let home = pair.asks("home.open", asked).await.unwrap()["home"].clone();
    let writes = json!({
        "home": home,
        "own": [{"path": "v2/sessions", "back": true}],
        "copies": [{"path": "agents", "less": ["agents/a"]}],
        "files": [{"path": "mcp.json", "text": "{}"}],
    });
    pair.asks("home.write", writes.clone()).await.unwrap();
    for (key, path) in [
        ("own", "agents"),
        ("copies", "v2/sessions"),
        ("own", "given"),
    ] {
        let odd = json!({"home": home, key: [{"path": path}]});
        let refused = pair.asks("home.write", odd).await;
        assert_eq!(refused.unwrap_err(), "InvalidParams", "{key} {path}");
    }
    // Nothing of what is refused is taken.
    let odd = json!({"home": home, "own": [{"path": "plugins"}], "makes": ["../x"]});
    let refused = pair.asks("home.write", odd).await;
    assert_eq!(refused.unwrap_err(), "InvalidParams");
    let mut asked = program();
    asked["home"] = home.clone();
    let id = pair.asks("process.start", asked.clone()).await.unwrap();
    let calls = pair.far.calls();
    let started = calls.iter().find(|one| one.0 == "turns.start").unwrap();
    let said = &started.1["home"];
    for (key, value) in [
        ("variable", json!("ACME_HOME")),
        ("default", json!(".acme")),
        ("rewrites", json!(["config.toml", "mcp.json"])),
        ("private", json!(["*.db", "agents/a"])),
        ("made", json!(["sessions"])),
        ("own", json!([["v2", "back"], ["v2/sessions", "back"]])),
        ("copies", json!(["agents"])),
        ("scoped", json!([["given", "/run/given"]])),
        ("files", json!([["mcp.json", "e30="]])),
    ] {
        assert_eq!(said[key], value, "{key}");
    }
    assert_eq!(started.1["callbacks"], Value::Null);
    let refused = pair.asks("home.write", writes).await;
    assert_eq!(refused.unwrap_err(), "Conflict");
    let refused = pair.asks("process.start", asked.clone()).await;
    assert_eq!(refused.unwrap_err(), "Conflict");
    let closes = json!({"home": home});
    let refused = pair.asks("home.close", closes.clone()).await;
    assert_eq!(refused.unwrap_err(), "Conflict");
    let stops = json!({"process": id["process"]});
    pair.asks("process.stop", stops).await.unwrap();
    for _ in 0..2 {
        assert_eq!(pair.asks("home.close", closes.clone()).await, Ok(json!({})));
    }
    let refused = pair.asks("process.start", asked).await;
    assert_eq!(refused.unwrap_err(), "NotFound");
}

/// REQ-HRNDRV-056, REQ-DAEMON-102: for a home of no session, the sign-in of the account it was
/// asked for is read, and nothing that a link in the place of that, or in it, leads to.
#[tokio::test]
async fn req_hrndrv_056_a_home_of_no_session_shows_no_sign_in_of_another() {
    let at = tempfile::tempdir().unwrap();
    let root = at.path().canonicalize().unwrap();
    let also = json!({"creds": ["auth.json", "credentials"]});
    let pair = Pair::of(also, Some(true), Takes::AtOnce, echoes);
    let made = |name: &str| {
        let home = root.join(name).join("home");
        std::fs::create_dir_all(home.join("credentials")).unwrap();
        for one in ["auth.json", "credentials/a.json"] {
            std::fs::write(home.join(one), name).unwrap();
        }
        home
    };
    made("personal");
    let reads = async |name: &str| {
        let asked = json!({
            "account": {"name": name, "cli": "acme", "directory": root.join(name)},
            "reads": ["auth.json", "credentials/a.json", "credentials/none.json"],
        });
        pair.asks("home.open", asked).await
    };
    let files = json!({
        "auth.json": "work", "credentials/a.json": "work", "credentials/none.json": null,
    });
    made("work");
    assert_eq!(reads("work").await.unwrap()["files"], files);
    for (name, linked, to) in [
        ("file", "auth.json", "../../personal/home/auth.json"),
        (
            "directory",
            "credentials",
            "../../personal/home/credentials",
        ),
        (
            "within",
            "credentials/a.json",
            "../../../personal/home/credentials/a.json",
        ),
        ("all", "", "../personal/home"),
    ] {
        let home = made(name);
        let place = match linked {
            "" => home.clone(),
            linked => home.join(linked),
        };
        match place.is_dir() {
            true => std::fs::remove_dir_all(&place).unwrap(),
            false => std::fs::remove_file(&place).unwrap(),
        }
        std::os::unix::fs::symlink(to, &place).unwrap();
        assert_eq!(reads(name).await.unwrap_err(), "HarnessSandboxed", "{name}");
    }
}

/// A home is used by a program whose start was given up until that is over, for it is started all
/// the same: until then it is no other's.
#[tokio::test]
async fn a_home_is_free_only_once_a_start_given_up_is_over() {
    for method in ["process.start", "process.run"] {
        let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
        let opened = pair.asks("home.open", json!({"account": null})).await;
        let home = opened.unwrap()["home"].clone();
        let mut asked = program();
        asked["home"] = home.clone();
        let kept = pair.far.keeps("turns.start");
        let mut given_up = pair.driver.request(method, asked.clone()).unwrap();
        waited("its start", || pair.far.called("turns.start") == 1).await;
        given_up.cancel();
        let Err(CallError::Refused(why)) = given_up.wait().await else {
            panic!("{method} goes on");
        };
        assert_eq!(why.kind(), "Cancelled");
        let refused = pair.asks("process.start", asked.clone()).await;
        assert_eq!(refused.unwrap_err(), "Conflict", "{method}");
        assert_eq!(pair.far.called("turns.start"), 1);
        kept.add_permits(2);
        waited("its end", || pair.far.called("turns.signal") > 0).await;
        while let Err(why) = pair.asks("process.start", asked.clone()).await {
            assert_eq!(why, "Conflict", "{method}");
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        assert_eq!(pair.far.called("turns.start"), 2);
        assert!(lock(&pair.got).exited.is_empty(), "nobody had asked of it");
    }
}

/// Nothing is started for one that was given up, or whose driver is gone, before the controller was
/// asked for it.
#[tokio::test]
async fn one_given_up_before_it_is_asked_for_is_not_started() {
    for method in ["process.start", "process.run"] {
        for gone in [false, true] {
            let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
            let kept = pair.far.keeps("session.hello");
            let mut given_up = pair.driver.request(method, program()).unwrap();
            waited("its session", || pair.far.called("session.hello") == 1).await;
            if gone {
                // Ahead of the calls it had made being given up.
                pair.owning.closed();
                kept.add_permits(2);
                let mut over = pair.owning.over();
                let over = over.wait_for(|over| *over);
                let over = tokio::time::timeout(Duration::from_secs(20), over).await;
                over.expect("it is waited for").unwrap();
            } else {
                given_up.cancel();
                let Err(CallError::Refused(why)) = given_up.wait().await else {
                    panic!("{method} goes on");
                };
                assert_eq!(why.kind(), "Cancelled");
                kept.add_permits(2);
                // One that is asked for after it is, and would come after it.
                pair.starts().await;
            }
            assert_eq!(
                pair.far.called("turns.start"),
                usize::from(!gone),
                "{method}, gone: {gone}"
            );
        }
    }
}

/// What the controller refuses as another turn is in the home is that home being in use.
#[tokio::test]
async fn a_home_the_controller_has_in_use_is_in_use() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    let opened = pair.asks("home.open", json!({"account": null})).await;
    let mut asked = program();
    asked["home"] = opened.unwrap()["home"].clone();
    let why = crate::seam::Failure {
        code: Some(409),
        ..crate::seam::Failure::new("EnvError", "The turn turn-1 still runs.")
    };
    pair.far.fails("turns.start", why);
    let refused = pair.asks("process.start", asked).await;
    assert_eq!(refused.unwrap_err(), "Conflict");
}

/// One that is started just as its driver is gone is ended at once, and not only once its home
/// cannot be closed for it.
#[tokio::test]
async fn one_started_as_its_driver_goes_is_ended() {
    let pair = Pair::new(Some(true), Takes::AtOnce, echoes);
    let opened = pair.asks("home.open", json!({"account": null})).await;
    let mut asked = program();
    asked["home"] = opened.unwrap()["home"].clone();
    let kept = pair.far.keeps("turns.start");
    let _started = pair.driver.request("process.start", asked).unwrap();
    waited("its start", || pair.far.called("turns.start") == 1).await;
    // Ahead of the calls it had made being given up.
    pair.owning.closed();
    kept.add_permits(1);
    let mut over = pair.owning.over();
    let over = over.wait_for(|over| *over);
    let over = tokio::time::timeout(Duration::from_secs(4), over).await;
    over.expect("it is kept by its home").unwrap();
    assert_eq!(pair.far.called("turns.signal"), 1);
}
