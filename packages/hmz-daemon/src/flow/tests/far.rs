//! A worker on another machine, started through a controller that is a double of its contract:
//! it holds the worker's socket, greets it, and hands on every line after.

use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, Wire, env};
use crate::flow::remote::Far;
use crate::seam::Failure;
use crate::seam::reach::{Answers, Asked, Controller, ControllerSession, Envs as _};
use crate::seam::record::Ending;
use crate::session::lock;

/// The controller, whose workers are the test's.
struct Reaches {
    /// Where the flow's directory is here, which the worker is spoken of in.
    flow: PathBuf,
    socket: PathBuf,
    called: Mutex<Vec<(String, Value)>>,
    answers: Mutex<Option<Arc<dyn Answers>>>,
    follows: Mutex<Option<mpsc::UnboundedSender<(String, Value)>>>,
    heard: Mutex<Option<mpsc::UnboundedReceiver<(String, Value)>>>,
    refuses: Option<&'static str>,
    /// Whether it answers nothing once a worker is started, its machine being out of reach.
    hangs: std::sync::atomic::AtomicBool,
    closed: CancellationToken,
}

struct Session(Arc<Reaches>);

impl Reaches {
    fn of(bench: &Bench, refuses: Option<&'static str>) -> Arc<Self> {
        let (follows, heard) = mpsc::unbounded_channel();
        Arc::new(Self {
            flow: bench.launch.flow.at.clone(),
            socket: bench.home.path().join("far.sock"),
            called: Mutex::default(),
            answers: Mutex::default(),
            follows: Mutex::new(Some(follows)),
            heard: Mutex::new(Some(heard)),
            refuses,
            hangs: Default::default(),
            closed: CancellationToken::new(),
        })
    }

    fn called(&self, method: &str) -> Vec<Value> {
        let called = lock(&self.called);
        let called = called.iter().filter(|one| one.0 == method);
        called.map(|one| one.1.clone()).collect()
    }

    fn says(&self, method: &str, said: Value) {
        if let Some(follows) = &*lock(&self.follows) {
            let _ = follows.send((method.to_owned(), said));
        }
    }

    async fn serves(self: Arc<Self>, stream: UnixStream) {
        let (from, mut to) = stream.into_split();
        let mut lines = BufReader::new(from).lines();
        let hello = lines.next_line().await.unwrap().unwrap_or_default();
        assert!(hello.contains("callback.hello") && hello.contains("far-token"));
        loop {
            let line = tokio::select! {
                () = self.closed.cancelled() => return,
                line = lines.next_line() => line,
            };
            let Ok(Some(line)) = line else { return };
            let cancelled = CancellationToken::new();
            let _gone = cancelled.clone().drop_guard();
            let Some(answers) = lock(&self.answers).clone() else {
                return;
            };
            let asked = Asked {
                of: "f1".into(),
                kind: "flow".into(),
                line,
                cancelled,
            };
            let answered = tokio::select! {
                () = self.closed.cancelled() => return,
                said = answers.answer(asked) => said.unwrap(),
            };
            if let Some(said) = answered
                && to.write_all(format!("{said}\n").as_bytes()).await.is_err()
            {
                return;
            }
        }
    }

    fn starts(self: &Arc<Self>) {
        let _ = std::fs::remove_file(&self.socket);
        let listener = UnixListener::bind(&self.socket).unwrap();
        let me = self.clone();
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    () = me.closed.cancelled() => return,
                    taken = listener.accept() => {
                        tokio::spawn(me.clone().serves(taken.unwrap().0));
                    }
                }
            }
        });
        let me = self.clone();
        tokio::spawn(async move {
            let gone = me.flow.join("gone");
            while !me.closed.is_cancelled() {
                if let Ok(status) = std::fs::read_to_string(&gone) {
                    let _ = std::fs::remove_file(&gone);
                    let status: i64 = status.parse().unwrap();
                    me.says("flows.exited", json!({"sub": "s1", "exit_code": status}));
                    return;
                }
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        });
        let data = STANDARD.encode("far up\nand");
        self.says(
            "flows.output",
            json!({"sub": "s1", "stream": 1, "data": data}),
        );
        let cb = format!("far-token:{}", self.socket.display());
        std::fs::write(self.flow.join("said"), cb).unwrap();
        std::fs::rename(self.flow.join("said"), self.flow.join("cb")).unwrap();
    }
}

struct Opens(Arc<Reaches>);

#[async_trait]
impl Controller for Opens {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        Ok(Arc::new(Session(self.0.clone())))
    }
}

#[async_trait]
impl ControllerSession for Session {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        lock(&self.0.called).push((method.to_owned(), params));
        if method != "flows.start" && self.0.hangs.load(Ordering::Relaxed) {
            std::future::pending::<()>().await;
        }
        match method {
            "flows.start" => {
                if let Some(why) = self.0.refuses {
                    return Err(Failure::refused(502, why));
                }
                self.0.starts();
                Ok(json!({"flow": "f1", "sub": "s1"}))
            }
            "flows.stop" => {
                self.0
                    .says("flows.exited", json!({"sub": "s1", "signal": 9}));
                Ok(json!({}))
            }
            _ => Ok(json!({})),
        }
    }
    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<(String, Value)> {
        assert_eq!(id, "s1");
        lock(&self.0.heard).take().expect("followed once")
    }
    async fn answers(&self, answering: Arc<dyn Answers>) -> Result<String, Failure> {
        *lock(&self.0.answers) = Some(answering);
        Ok("b1".into())
    }
    fn close(&self) {
        lock(&self.0.called).push(("closed".into(), Value::Null));
        self.0.closed.cancel();
        lock(&self.0.answers).take();
    }
}

/// Stands for uv on the other machine: a Python that is this one's, and a line for each thing
/// it is asked.
const UV: &str = r#"#!/bin/sh
echo "$*" >> "$HOME/uv.log"
if test -e "$HOME/slow"; then exec sleep 60; fi
if test -e "$HOME/broken"; then echo "no such package" >&2; exit 1; fi
if test "$1" = venv; then
  mkdir -p "$4/bin"
  printf '#!/bin/sh\nexec python3 "$@"\n' > "$4/bin/python"
  chmod +x "$4/bin/python"
fi
"#;

fn afar(bench: &mut Bench) -> PathBuf {
    let there = bench.home.path().join("there");
    std::fs::create_dir(there.join("bin")).unwrap();
    let uv = there.join("bin/uv");
    std::fs::write(&uv, UV).unwrap();
    std::fs::set_permissions(&uv, std::fs::Permissions::from_mode(0o755)).unwrap();
    // What a login shell there greets with is no part of any answer.
    let profile = "PATH=\"$HOME/bin:$PATH\"\necho Welcome\n";
    std::fs::write(there.join(".profile"), profile).unwrap();
    *lock(&bench.envs.target) = Some("ssh://far".into());
    bench.launch.flow_env = Some("base".into());
    there
}

/// REQ-DAEMON-017, INV-DAEMON-006.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_on_another_machine_runs_as_one_here_does() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    bench.launch.flow.format = "0".into();
    bench.launch.flow.exec = None;
    let at = bench.launch.flow.at.clone();
    std::fs::create_dir_all(at.join("pkg/.git")).unwrap();
    std::fs::write(at.join("hmz.toml"), "[flows]\n").unwrap();
    std::fs::write(at.join("pkg/it's a file.py"), "x".repeat(200_000)).unwrap();
    std::os::unix::fs::symlink("hmz.toml", at.join("link")).unwrap();
    let other = bench.home.path().join("other");
    std::fs::create_dir(&other).unwrap();
    std::fs::write(other.join("run"), "#!/bin/sh\n").unwrap();
    std::fs::set_permissions(other.join("run"), std::fs::Permissions::from_mode(0o755)).unwrap();
    lock(&bench.installed.0).insert("local/other:SUB".into(), other.clone());
    let spec = bench.launch.spec.clone();
    for _ in 0..2 {
        let reaches = Reaches::of(&bench, None);
        bench.controller = Some(Arc::new(Opens(reaches.clone())));
        let (spec, from) = (spec.clone(), there.clone());
        let ran = bench.runs(|wire: Wire| async move {
            let run = wire.run();
            let at = PathBuf::from(run["at"].as_str().unwrap());
            assert!(
                at.starts_with(from.join(".cache/hmz/flow-workers/flows")),
                "{at:?}"
            );
            assert_eq!(
                std::fs::read(at.join("pkg/it's a file.py")).unwrap().len(),
                200_000
            );
            assert!(at.join("link").is_symlink() && !at.join("pkg/.git").exists());
            let resolve = json!({"ref": "local/other:SUB", "from": run["at"]});
            let found = wire.call("flow.resolve", resolve).await?;
            let put = PathBuf::from(found["at"].as_str().unwrap());
            assert!(put.starts_with(&from), "{put:?}");
            let mode = std::fs::metadata(put.join("run"))
                .unwrap()
                .permissions()
                .mode();
            assert_eq!(mode & 0o111, 0o111);
            let call = wire.begins(&spec).await?;
            assert!(
                call["default_env"]["workdir"]
                    .as_str()
                    .unwrap()
                    .contains("/there/base-")
            );
            Ok(json!({"value": 7}))
        });
        ran.await.unwrap();
        // It was asked of the flow here, whichever machine named it.
        assert_eq!(lock(&bench.installed.1).last().unwrap().1, Some(at.clone()));
        let started = &reaches.called("flows.start")[0];
        assert_eq!(
            (&started["target"], &started["fence"]),
            (&json!("ssh://far"), &json!({}))
        );
        assert_eq!(started["callbacks"], "b1");
        let argv = started["argv"].as_array().unwrap();
        assert!(argv[0].as_str().unwrap().ends_with("/bin/python"));
        assert_eq!(argv[1..], [json!("-Pm"), json!("hmz.flows.worker")]);
        assert!(started["cwd"].as_str().unwrap().contains("/there/base-"));
        assert_eq!(
            reaches.called("callbacks.close"),
            [json!({"callbacks": "b1"})]
        );
        assert_eq!(reaches.called("closed").len(), 1);
        assert!(reaches.called("flows.stop").is_empty());
        let mut sockets = std::fs::read_dir(bench.home.path().join("m"))
            .into_iter()
            .flatten();
        assert!(
            sockets.next().is_none(),
            "it calls back through the controller alone"
        );
    }
    let printed: Vec<_> = bench
        .told
        .all()
        .into_iter()
        .filter(|one| one.0 == "printed")
        .collect();
    assert_eq!(printed.iter().filter(|one| one.1 == "far up").count(), 2);
    assert_eq!(printed.iter().filter(|one| one.1 == "and").count(), 2);
    // Made once, for every worker there after it.
    let asked = std::fs::read_to_string(there.join("uv.log")).unwrap();
    assert_eq!(asked.lines().count(), 2, "{asked}");
    let package = format!("hmz-flowrt=={}", env!("CARGO_PKG_VERSION"));
    assert!(asked.lines().nth(1).unwrap().ends_with(&package));
}

/// REQ-DAEMON-017: two flows whose files are the same are two directories there.
#[tokio::test(flavor = "multi_thread")]
async fn flows_of_the_same_files_are_told_apart_by_name() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let far = Far::new(
        bench.envs.open("base").await.unwrap(),
        CancellationToken::new(),
    );
    let mut put = Vec::new();
    for name in ["here/one", "here/two", "there-too/one"] {
        let at = bench.home.path().join(name);
        std::fs::create_dir_all(&at).unwrap();
        std::fs::write(at.join("hmz.toml"), "[flows]\n").unwrap();
        let there = far.puts(&at).await.unwrap();
        assert!(
            std::path::Path::new(&there).join("hmz.toml").is_file(),
            "{there}"
        );
        put.push(there);
    }
    assert_ne!(put[0], put[1]);
    assert_eq!(put[0], put[2]);
}

/// REQ-DAEMON-014, REQ-DAEMON-017: a stop does not wait for what takes minutes there.
#[tokio::test(flavor = "multi_thread")]
async fn a_stop_cuts_short_what_is_put_there() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    std::fs::write(there.join("slow"), "").unwrap();
    bench.launch.flow.format = "0".into();
    bench.launch.flow.exec = None;
    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    let stopped = async {
        while !there.join("uv.log").exists() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        running.stop();
        ran.await.unwrap().unwrap()
    };
    let how = tokio::time::timeout(Duration::from_secs(20), stopped).await;
    assert_eq!(how.unwrap(), crate::seam::run::Outcome::Stopped);
    assert!(reaches.called("flows.start").is_empty());
}

/// REQ-DAEMON-014: a machine that answers nothing any more holds no epic up.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_whose_machine_hangs_is_given_up() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let reaches = Reaches::of(&bench, None);
    reaches.hangs.store(true, Ordering::Relaxed);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    while !bench.launch.flow.at.join("cb").exists() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    running.stop();
    for seconds in [21, 31, 31] {
        assert!(!ran.is_finished());
        bench.passes(seconds).await;
    }
    let how = tokio::time::timeout(Duration::from_secs(20), ran).await;
    let how = how.unwrap().unwrap().unwrap();
    assert_eq!(how, crate::seam::run::Outcome::Stopped);
    assert_eq!(reaches.called("closed").len(), 1);
}

#[tokio::test(flavor = "multi_thread")]
async fn two_workers_at_once_make_one_python_there() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let env = bench.envs.open("base").await.unwrap();
    let fars: Vec<_> = (0..4)
        .map(|_| Far::new(env.clone(), CancellationToken::new()))
        .collect();
    let made = futures_util::future::join_all(fars.iter().map(|one| one.python())).await;
    let made: Vec<String> = made.into_iter().map(Result::unwrap).collect();
    assert!(made.iter().all(|one| *one == made[0]));
    assert!(std::path::Path::new(&made[0]).is_file());
    let under = std::fs::read_dir(there.join(".cache/hmz/flow-workers")).unwrap();
    assert_eq!(under.count(), 1);
}

/// REQ-DAEMON-017: what keeps a worker from starting there, said as it is.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_no_worker_starts_on_refuses_the_epic() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let ran = bench.loads().await.unwrap().run(bench.told.clone());
    let why = ran.await.unwrap_err();
    assert_eq!(why.code, Some(502));
    assert!(why.message.contains("no coganchor controller"), "{why}");

    let refuses = Some("ssh: no route to host");
    bench.controller = Some(Arc::new(Opens(Reaches::of(&bench, refuses))));
    let why = bench
        .loads()
        .await
        .unwrap()
        .run(bench.told.clone())
        .await
        .unwrap_err();
    assert_eq!(why.code, Some(502));
    assert!(
        why.message
            .starts_with("remote flow_env worker launch failed: ssh: no route"),
        "{why}"
    );

    std::fs::write(there.join("broken"), "").unwrap();
    bench.launch.flow.format = "0".into();
    bench.launch.flow.exec = None;
    let why = bench
        .loads()
        .await
        .unwrap()
        .run(bench.told.clone())
        .await
        .unwrap_err();
    assert_eq!(why.code, Some(502));
    assert_eq!(
        why.message,
        "remote flow_env bootstrap failed: no such package"
    );
    let left = std::fs::read_dir(there.join(".cache/hmz/flow-workers")).unwrap();
    let left: Vec<_> = left.map(|one| one.unwrap().file_name()).collect();
    assert_eq!(left, ["flows"]);
    assert!(lock(&bench.kept.made).is_empty());
}

/// REQ-DAEMON-014: one that does not go is stopped there 20 s after, and one whose machine is
/// lost fails its epic.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_there_is_stopped_or_lost() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    let there = afar(&mut bench);
    std::fs::write(bench.launch.flow.at.join("run"), "").unwrap();
    bench.launch.flow.exec = Some(vec!["run".into(), "-x".into()]);
    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let ran = tokio::spawn(bench.loads().await.unwrap().run(bench.told.clone()));
    let cb = bench.launch.flow.at.join("cb");
    while !cb.exists() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    let started = &reaches.called("flows.start")[0];
    let at = started["cwd"].as_str().unwrap().to_owned();
    assert!(at.starts_with(there.to_str().unwrap()));
    assert_eq!(started["argv"], json!([format!("{at}/run"), "-x"]));
    ran.abort();
    let _ = ran.await;
    bench.passes(19).await;
    assert!(reaches.called("flows.stop").is_empty());
    bench.passes(2).await;
    let stopped = tokio::time::timeout(Duration::from_secs(20), reaches.closed.cancelled());
    stopped.await.unwrap();
    assert_eq!(reaches.called("flows.stop"), [json!({"flow": "f1"})]);
    std::fs::remove_file(cb).unwrap();

    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let ran = bench.runs(|wire: Wire| async move {
        wire.call("flow.resolve", json!({"ref": "none"}))
            .await
            .unwrap_err();
        reaches.says("closed", Value::Null);
        reaches.closed.cancelled().await;
        Ok(json!({"value": null}))
    });
    let why = ran.await.unwrap_err();
    assert_eq!(why.kind, "FlowRuntimeError");
    assert!(why.message.contains("as its machine was lost"), "{why}");
    assert_eq!(
        bench.record().ended(),
        Some(Ending::Failed("FlowRuntimeError".into()))
    );
}
