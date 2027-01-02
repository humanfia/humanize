//! A worker on another machine, started through a controller.

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, Wire, env};
use super::controller::{Opens, Reaches};
use super::ending::until;
use crate::flow::remote::Far;
use crate::seam::reach::Envs as _;
use crate::seam::record::Ending;
use crate::session::lock;

/// Stands for uv on the other machine: a Python that is this one's, and a line for each thing
/// it is asked.
const UV: &str = r#"#!/bin/sh
echo "$*" >> "$HOME/uv.log"
if test -e "$HOME/slow"; then exec sleep 60; fi
if test -e "$HOME/broken"; then echo "no such package$(cat "$HOME/broken")" >&2; exit 1; fi
if test "$1" = pip; then env > "$HOME/uv.env"; ls -A > "$HOME/uv.ls"; fi
if test "$1" = venv; then
  mkdir -p "$4/bin"
  printf '#!/bin/sh\nexec python3 "$@"\n' > "$4/bin/python"
  chmod +x "$4/bin/python"
fi
"#;

pub fn afar(bench: &mut Bench) -> PathBuf {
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

#[tokio::test(flavor = "multi_thread")]
async fn a_worker_on_another_machine_runs_as_one_here_does() {
    let mine = env("mine", &["ShellEnvMixin"], json!({"local": true}));
    let mut bench = Bench::new(json!({"envs": [mine]}));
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
        let here = bench.home.path().join("m");
        let sockets = move || std::fs::read_dir(&here).into_iter().flatten();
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
            assert!(
                sockets().next().is_none(),
                "it calls back through the controller alone"
            );
            let call = wire.begins(&spec).await?;
            let works = &call["default_env"]["workdir"];
            assert!(works.as_str().unwrap().contains("/there/base-"), "{works}");
            // The machine of the flow is the one it runs on, wherever the daemon is.
            assert_eq!(&call["envs"]["mine"]["workdir"], works);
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
        let python = argv[0].as_str().unwrap();
        let venv = python.strip_suffix("/bin/python").unwrap();
        let named = venv.rsplit('/').next().unwrap();
        assert!(
            named.len() >= 16 && named.bytes().all(|one| one.is_ascii_hexdigit()),
            "{python}"
        );
        // Nothing it is started with says where a daemon answers.
        let told = started.to_string();
        for never in ["HMZ_DAEMON", "DAEMON_SOCK", "daemon.sock", "ingress.sock"] {
            assert!(!told.contains(never), "{never}: {told}");
        }
        assert_eq!(argv[1..], [json!("-Pm"), json!("hmz.flows.worker")]);
        assert!(started["cwd"].as_str().unwrap().contains("/there/base-"));
        assert_eq!(
            reaches.called("callbacks.close"),
            [json!({"callbacks": "b1"})]
        );
        assert_eq!(reaches.called("closed").len(), 1);
        assert!(reaches.called("flows.stop").is_empty());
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

/// Nor is what a worker there prints as it loads its flow told again, which may come
/// after the answer it gave then. Whatever the flow prints from its call on is told, though it be
/// what was printed as it was loaded here and was not there.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_worker_there_prints_as_it_loads_its_flow_is_not_told_again() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let told = ["no GPU here", "far up", "and", "late"];
    bench.launch.admitted.printed = Some(told.map(str::to_owned).into());
    let prints = |data: &str| {
        let said = json!({"sub": "s1", "stream": 1, "data": STANDARD.encode(data)});
        reaches.says("flows.output", said);
    };
    let (spec, is_called) = (bench.launch.spec.clone(), &AtomicBool::new(false));
    // Ends the line it has begun by then.
    let from = reaches.clone();
    let wire = Wire::default().answers("flow.params", move |_| {
        let said = json!({"sub": "s1", "stream": 1, "data": STANDARD.encode("\n")});
        from.says("flows.output", said);
        Ok(json!({"params": {}}))
    });
    let running = bench.flowing().await.unwrap();
    let ran = bench.drives(running.clone(), wire, |wire: Wire| async move {
        is_called.store(true, Ordering::Relaxed);
        let call = wire.begins(&spec).await?;
        prints("late\nno GPU here\nfar up\n");
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    let quiet = Duration::from_millis(200);
    let is_waited = || until("more is waited for", || bench.clock.is_waited(quiet));
    let heard = || running.reloads.get().map_or(0, |one| one.heard());
    let comes = async {
        is_waited().await;
        prints("late\nby this one\n");
        until("all is heard", || heard() == 4).await;
        // Heard before that is over, it is waited for once more.
        bench.clock.passes(quiet);
        is_waited().await;
        assert!(!is_called.load(Ordering::Relaxed));
        bench.clock.passes(quiet);
        std::future::pending::<()>().await;
    };
    tokio::select! {
        ran = ran => ran.unwrap(),
        () = comes => unreachable!(),
    };
    let printed = bench.told.all().into_iter();
    let printed = printed.filter(|one| one.0 == "printed").map(|one| one.1);
    assert_eq!(
        printed.collect::<Vec<_>>(),
        ["late", "no GPU here", "far up"]
    );
}

/// Two flows whose files are the same are two directories there.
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

/// A flow is put on a machine whichever option its `base64` decodes by: BusyBox's
/// knows `-d` alone, an older Mac's not that one, which may be another there.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_is_put_on_a_machine_however_it_decodes() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let at = bench.home.path().join("one");
    std::fs::create_dir(&at).unwrap();
    std::fs::write(at.join("hmz.toml"), "[flows]\n").unwrap();
    let base64 = there.join("bin/base64");
    for (nth, knows, else_) in [
        (0, "-d", "echo \"unrecognized option '$1'\" >&2; exit 1"),
        (1, "--decode", "echo \"invalid option $1\" >&2; exit 64"),
        (2, "--decode", "exec /usr/bin/base64"),
    ] {
        let decodes = format!(
            "#!/bin/sh\n[ \"$1\" = {knows} ] || {{ {else_}; }}\nexec /usr/bin/base64 --decode\n"
        );
        std::fs::write(&base64, decodes).unwrap();
        let runs = std::fs::Permissions::from_mode(0o755);
        std::fs::set_permissions(&base64, runs).unwrap();
        // Never what the one before it put there.
        std::fs::write(at.join("held"), nth.to_string().repeat(100_000)).unwrap();
        let env = bench.envs.open("base").await.unwrap();
        let put = Far::new(env, CancellationToken::new()).puts(&at).await;
        let put = PathBuf::from(put.unwrap_or_else(|why| panic!("{knows}: {why}")));
        for name in ["hmz.toml", "held"] {
            let [is, was] = [&put, &at].map(|one| std::fs::read(one.join(name)).unwrap());
            assert!(is == was, "{knows}: {name}");
        }
    }
}

/// A link of a flow leads there where it does here, though what it leads to reads
/// as an option of the program that makes it.
#[tokio::test(flavor = "multi_thread")]
async fn a_link_is_put_there_whatever_it_leads_to() {
    let mut bench = Bench::new(json!({}));
    afar(&mut bench);
    let at = bench.home.path().join("one");
    std::fs::create_dir_all(at.join("tt")).unwrap();
    // Made after the directory, which is there by then for one to go into.
    let links = [("x1", "-nfoo"), ("x2", "-ttt"), ("x3", "--help")];
    for (name, to) in links {
        std::os::unix::fs::symlink(to, at.join(name)).unwrap();
    }
    let env = bench.envs.open("base").await.unwrap();
    let put = Far::new(env, CancellationToken::new()).puts(&at).await;
    let put = PathBuf::from(put.unwrap());
    for (name, to) in links {
        assert_eq!(std::fs::read_link(put.join(name)).unwrap(), Path::new(to));
    }
    assert!(names(&put.join("tt")).is_empty());
}

/// A stop does not wait for what takes minutes there.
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
    assert_eq!(names(&there.join(".cache/hmz/flow-workers")), ["flows"]);
}

/// Nor for a machine that answers nothing any more to have what was half made there
/// taken away, which it is a day after.
#[tokio::test(flavor = "multi_thread")]
async fn a_stop_waits_for_no_machine_that_stalls() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    std::fs::write(there.join("slow"), "").unwrap();
    bench.launch.flow.format = "0".into();
    bench.launch.flow.exec = None;
    bench.controller = Some(Arc::new(Opens(Reaches::of(&bench, None))));
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    while !there.join("uv.log").exists() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    bench.envs.stalls();
    running.stop();
    // Well before its runner would be killed.
    let how = tokio::time::timeout(Duration::from_secs(12), ran).await;
    let how = how.expect("it is stopped").unwrap().unwrap();
    assert_eq!(how, crate::seam::run::Outcome::Stopped);
    assert_eq!(names(&there.join(".cache/hmz/flow-workers")).len(), 2);
}

/// What a directory holds, by name.
fn names(at: &Path) -> Vec<String> {
    let all = std::fs::read_dir(at).into_iter().flatten().flatten();
    let mut names: Vec<_> = all
        .map(|one| one.file_name().into_string().unwrap())
        .collect();
    names.sort_unstable();
    names
}

/// A copy nobody waits for any more leaves nothing there, as where a worker gives
/// up what it asked for; and what a copy left whose process was killed is gone a day after.
#[tokio::test(flavor = "multi_thread")]
async fn a_copy_given_up_leaves_nothing_there() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let decodes = "#!/bin/sh\nwhile test -e \"$HOME/slow\"; do sleep 0.01; done\n\
                   exec /usr/bin/base64 \"$@\"\n";
    std::fs::write(there.join("bin/base64"), decodes).unwrap();
    let runs = std::fs::Permissions::from_mode(0o755);
    std::fs::set_permissions(there.join("bin/base64"), runs).unwrap();
    std::fs::write(there.join("slow"), "").unwrap();
    let env = bench.envs.open("base").await.unwrap();
    let far = Far::new(env, CancellationToken::new());
    let at = bench.home.path().join("one");
    std::fs::create_dir(&at).unwrap();
    std::fs::write(at.join("hmz.toml"), "[flows]\n").unwrap();
    let flows = there.join(".cache/hmz/flow-workers/flows");
    let puts = tokio::spawn({
        let (far, at) = (far.clone(), at.clone());
        async move { far.puts(&at).await }
    });
    let until = async |is_so: &dyn Fn() -> bool| {
        let waits = async {
            while !is_so() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let waited = tokio::time::timeout(Duration::from_secs(20), waits).await;
        waited.unwrap_or_else(|_| panic!("{:?}", names(&flows)));
    };
    until(&|| !names(&flows).is_empty()).await;
    puts.abort();
    assert!(puts.await.unwrap_err().is_cancelled());
    until(&|| names(&flows).is_empty()).await;
    std::fs::remove_file(there.join("slow")).unwrap();

    let above = flows.parent().unwrap();
    let days = |many: u64| std::time::SystemTime::now() - Duration::from_secs(many * 86_400);
    let left = [
        ".d.old",
        ".d.new",
        "kept",
        "flows/d.old",
        "flows/d.new",
        "flows/kept",
    ];
    for one in left {
        let one = above.join(one);
        std::fs::create_dir(&one).unwrap();
        std::fs::write(one.join("half"), "").unwrap();
        let old = !one.to_string_lossy().ends_with("new");
        let is = std::fs::File::open(&one).unwrap();
        is.set_modified(days(if old { 3 } else { 0 })).unwrap();
    }
    let put = PathBuf::from(
        Far::new(far.env.clone(), CancellationToken::new())
            .puts(&at)
            .await
            .unwrap(),
    );
    assert!(put.join("hmz.toml").is_file());
    let put = put.parent().unwrap().file_name().unwrap().to_string_lossy();
    let mut kept = vec!["d.new".to_owned(), "kept".into(), put.into_owned()];
    kept.sort_unstable();
    assert_eq!(names(&flows), kept);
    assert_eq!(names(above), [".d.new", "flows", "kept"]);
}

/// A machine that answers nothing any more holds no epic up.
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
    for seconds in [20, 30, 30] {
        assert!(!ran.is_finished());
        bench.runs_out(seconds).await;
    }
    let how = tokio::time::timeout(Duration::from_secs(20), ran).await;
    let how = how.unwrap().unwrap().unwrap();
    assert_eq!(how, crate::seam::run::Outcome::Stopped);
    assert_eq!(reaches.called("closed").len(), 1);
}

/// Stands for the Python of a machine that has no uv, and for the one it makes.
const PYTHON: &str = r#"#!/bin/sh
echo "$(basename "$0") $*" >> "$HOME/python.log"
case "$2" in
venv) mkdir -p "$3/bin" && cp "$0" "$3/bin/python" ;;
pip) ;;
*) exec /usr/bin/python3 "$@" ;;
esac
"#;

#[tokio::test(flavor = "multi_thread")]
async fn a_machine_without_uv_makes_it_with_its_python() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    std::fs::rename(there.join("bin/uv"), there.join("bin/python3")).unwrap();
    std::fs::write(there.join("bin/python3"), PYTHON).unwrap();
    std::fs::write(there.join(".profile"), "PATH=\"$HOME/bin:/usr/bin:/bin\"\n").unwrap();
    let env = bench.envs.open("base").await.unwrap();
    let mut made = Vec::new();
    for _ in 0..2 {
        let far = Far::new(env.clone(), CancellationToken::new());
        made.push(far.python(&[]).await.unwrap());
    }
    assert_eq!(made[0], made[1]);
    assert!(std::path::Path::new(&made[0]).is_file());
    let asked = std::fs::read_to_string(there.join("python.log")).unwrap();
    let made = |one: &&str| one.contains("-m venv ") || one.contains("-m pip ");
    let asked: Vec<&str> = asked.lines().filter(made).collect();
    let [venv, pip] = asked[..] else {
        panic!("made once, by two calls: {asked:?}")
    };
    assert!(venv.starts_with("python3 -m venv "), "{venv}");
    assert!(pip.starts_with("python -m pip install "), "{pip}");
    let package = format!(" hmz-flowrt=={}", env!("CARGO_PKG_VERSION"));
    assert!(pip.ends_with(&package), "{pip}");
}

#[tokio::test(flavor = "multi_thread")]
async fn two_workers_at_once_make_one_python_there() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let env = bench.envs.open("base").await.unwrap();
    let fars: Vec<_> = (0..4)
        .map(|_| Far::new(env.clone(), CancellationToken::new()))
        .collect();
    let made = futures_util::future::join_all(fars.iter().map(|one| one.python(&[]))).await;
    let made: Vec<String> = made.into_iter().map(Result::unwrap).collect();
    assert!(made.iter().all(|one| *one == made[0]));
    assert!(std::path::Path::new(&made[0]).is_file());
    let under = std::fs::read_dir(there.join(".cache/hmz/flow-workers")).unwrap();
    assert_eq!(under.count(), 1);
}

/// What a flow depends on is installed
/// in an environment of its own, by what is told no sign-in that answers any question; half of one
/// is none; and why there is none names it, without what signs in to it.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_flow_depends_on_is_installed_there() {
    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let tells = "PATH=\"$HOME/bin:$PATH\"\nexport GIT_ASKPASS=/says SSH_ASKPASS=/says GH_TOKEN=t \
                 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=a.b GIT_CONFIG_VALUE_0=c\n";
    std::fs::write(there.join(".profile"), tells).unwrap();
    let env = bench.envs.open("base").await.unwrap();
    let python = async |on: &[&str]| {
        let on: Vec<String> = on.iter().map(|one| (*one).to_owned()).collect();
        Far::new(env.clone(), CancellationToken::new())
            .python(&on)
            .await
    };
    let reads = |name: &str| std::fs::read_to_string(there.join(name)).unwrap_or_default();
    let installed = || {
        let all = reads("uv.log");
        let all = all.lines().filter(|one| one.starts_with("pip install "));
        all.map(str::to_owned).collect::<Vec<_>>()
    };
    let told = || {
        let all = reads("uv.env");
        let mut all: Vec<String> = all.lines().map(str::to_owned).collect();
        let named = [
            "GIT_ASK",
            "GIT_CONFIG_",
            "GIT_TERMINAL",
            "SSH_ASK",
            "GH_TOKEN",
        ];
        all.retain(|one| named.iter().any(|name| one.starts_with(name)));
        all.sort_unstable();
        all
    };
    let bare = python(&[]).await.unwrap();
    assert!(told().contains(&"GIT_ASKPASS=/says".to_owned()));

    let on = [
        "a.b>=1",
        "dep @ git+https://me:s3cret@elsewhere.test/dep ; os_name == 'posix'",
    ];
    let own = python(&on).await.unwrap();
    assert_ne!(own, bare);
    assert_eq!(python(&on).await.unwrap(), own);
    let package = format!("hmz-flowrt=={}", env!("CARGO_PKG_VERSION"));
    let asked = installed();
    assert_eq!(asked.len(), 2, "each is made once: {asked:?}");
    assert!(
        asked[1].ends_with(&format!(" {package} a-b>=1 {}", on[1])),
        "{asked:?}"
    );
    // A name is that of no file there.
    assert_eq!(reads("uv.ls"), "");
    let asks_nobody = [
        "GIT_CONFIG_COUNT=1",
        "GIT_CONFIG_KEY_0=core.askPass",
        "GIT_CONFIG_VALUE_0=",
        "GIT_TERMINAL_PROMPT=0",
    ];
    assert_eq!(told(), asks_nobody);
    python(&["dep @ git+https://github.com/me/dep"])
        .await
        .unwrap();
    assert_eq!(told(), [&["GH_TOKEN=t"], &asks_nobody[..]].concat());

    let ready = Path::new(&own).ancestors().nth(2).unwrap();
    let ready = ready.join(".hmz-ready");
    std::fs::remove_file(&ready).unwrap();
    assert_eq!(python(&on).await.unwrap(), own);
    assert!(ready.exists());
    assert_eq!(installed().len(), 4);
    // As where that machine's own Python was upgraded since: what was installed is for another.
    std::fs::write(&ready, "3.1\n").unwrap();
    assert_eq!(python(&on).await.unwrap(), own);
    assert_ne!(std::fs::read_to_string(&ready).unwrap(), "3.1\n");
    assert_eq!(installed().len(), 5);
    // An earlier release did not say which it is for.
    std::fs::write(&ready, "").unwrap();
    assert_eq!(python(&on).await.unwrap(), own);
    assert_eq!(installed().len(), 5);

    let left = || {
        let all = std::fs::read_dir(there.join(".cache/hmz/flow-workers")).unwrap();
        let mut all: Vec<_> = all.map(|one| one.unwrap().file_name()).collect();
        all.sort_unstable();
        all
    };
    let was = left();
    assert_eq!(was.len(), 3);
    std::fs::write(there.join("broken"), " at https://me:s3cret@elsewhere.test").unwrap();
    let why = python(&[&on[..], &["c"]].concat()).await.unwrap_err();
    assert_eq!(
        why.message,
        "remote flow_env bootstrap failed: what the flow depends on, a.b>=1, \
         dep @ git+https://***@elsewhere.test/dep ; os_name == 'posix', c, could not be \
         installed: no such package at https://***@elsewhere.test"
    );
    assert_eq!(left(), was);
}

/// What keeps a worker from starting there, said as it is.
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

/// One that does not go is stopped there 20 s after, and one whose machine is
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
    bench.is_waited(20).await;
    bench.passes(19).await;
    assert!(reaches.called("flows.stop").is_empty());
    bench.passes(2).await;
    let stopped = tokio::time::timeout(Duration::from_secs(20), reaches.closed.cancelled());
    stopped.await.unwrap();
    assert_eq!(reaches.called("flows.stop"), [json!({"flow": "f1"})]);
    std::fs::remove_file(cb).unwrap();

    let reaches = Reaches::of(&bench, None);
    bench.controller = Some(Arc::new(Opens(reaches.clone())));
    let was = reaches.clone();
    let ran = bench.runs(|wire: Wire| async move {
        wire.call("flow.resolve", json!({"ref": "none"}))
            .await
            .unwrap_err();
        reaches.says("closed", Value::Null);
        reaches.closed.cancelled().await;
        Ok(json!({"value": null}))
    });
    let ran = tokio::time::timeout(Duration::from_secs(50), ran).await;
    let ran = ran.unwrap_or_else(|_| panic!("it goes on, having called {:?}", was.calls()));
    let why = ran.unwrap_err();
    assert_eq!(why.kind, "FlowRuntimeError");
    assert!(why.message.contains("as its machine was lost"), "{why}");
    assert_eq!(
        bench.record().ended(),
        Some(Ending::Failed("FlowRuntimeError".into()))
    );
}

/// A repository of one flow, `goal`, with two commits on `main`: answers them, the first first.
fn repository(at: &Path) -> [String; 2] {
    let git = |all: &[&str]| {
        let done = std::process::Command::new("git")
            .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
            .args(["-c", "commit.gpgsign=false"])
            .args(all)
            .current_dir(at)
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .env("GIT_CONFIG_SYSTEM", "/dev/null")
            .output()
            .unwrap();
        assert!(done.status.success(), "{all:?}: {done:?}");
        String::from_utf8(done.stdout).unwrap().trim().to_owned()
    };
    std::fs::create_dir_all(at.join("goal")).unwrap();
    let manifest = "format = \"1\"\ntype = \"flow\"\nname = \"goal\"\n\
                    [exec]\ncommand = [\"run\"]\n[entries.main]\nfunction = \"x:main\"\n";
    std::fs::write(at.join("goal/hmz.toml"), manifest).unwrap();
    git(&["init", "--quiet", "--initial-branch=main"]);
    let mut commits = Vec::new();
    for said in ["one", "two"] {
        std::fs::write(at.join("goal/said"), said).unwrap();
        git(&["add", "--all"]);
        git(&["commit", "--quiet", "-m", said]);
        commits.push(git(&["rev-parse", "HEAD"]));
    }
    [commits[0].clone(), commits[1].clone()]
}

/// A flow named by an id is fetched on the machine of its `flow_env`, by what that machine's own git
/// settings say, into the cache there, at the commit it was read at here though its branch has gone
/// on since; and once for an epic.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_named_by_an_id_is_fetched_there_at_its_commit() {
    use crate::flow_ids::fetching::Fetched;
    use crate::flow_ids::{Pinned, read};

    let mut bench = Bench::new(json!({}));
    let there = afar(&mut bench);
    let at = bench.home.path().join("repository");
    let [first, _] = repository(&at);
    // Only that machine's user knows where the repository is.
    let settings = format!(
        "[url \"file://{}\"]\n\tinsteadOf = https://git.test/team/flows\n",
        at.display()
    );
    std::fs::write(there.join(".gitconfig"), settings).unwrap();
    // What answers whatever host asks there, git settings by variables, and GitHub's tokens.
    let path = std::env::var_os("PATH").unwrap();
    let git = std::env::split_paths(&path)
        .map(|one| one.join("git"))
        .find(|one| one.is_file())
        .unwrap();
    std::fs::create_dir_all(there.join("bin")).unwrap();
    let noted = format!(
        "#!/bin/sh\nenv >>\"$HOME/git.env\"\nexec '{}' \"$@\"\n",
        git.display()
    );
    std::fs::write(there.join("bin/git"), noted).unwrap();
    std::fs::set_permissions(
        there.join("bin/git"),
        std::fs::Permissions::from_mode(0o755),
    )
    .unwrap();
    let tells = "PATH=\"$HOME/bin:$PATH\"\nexport GIT_ASKPASS=/says SSH_ASKPASS=/says GH_TOKEN=t \
                 GITHUB_TOKEN=t GH_ENTERPRISE_TOKEN=t DISPLAY=:9 WAYLAND_DISPLAY=w \
                 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/x\n";
    std::fs::write(there.join(".profile"), tells).unwrap();
    let (id, _) = read("git.test/team/flows//goal@main").unwrap().unwrap();
    let pinned = Pinned {
        fetched: Fetched {
            id,
            machine: "this machine".into(),
            commit: first.clone(),
            root: String::new(),
            at: String::new(),
            first: false,
            before: None,
        },
        setup: None,
    };
    let env = bench.envs.open("base").await.unwrap();
    let far = Far::new(env, CancellationToken::new());
    let (put, fetched) = far.fetches(&pinned).await.unwrap();
    let checkout = there
        .join(".cache/hmz/flows/git.test/team/flows/-")
        .join(&first);
    assert_eq!(PathBuf::from(&put), checkout.join("goal"));
    assert_eq!(
        std::fs::read_to_string(checkout.join("goal/said")).unwrap(),
        "one"
    );
    let fetched = fetched.unwrap();
    assert_eq!(
        (fetched.commit.as_str(), fetched.first),
        (first.as_str(), true)
    );
    assert_ne!(fetched.machine, "this machine");
    let mode = std::fs::metadata(checkout.join("goal/hmz.toml"))
        .unwrap()
        .permissions()
        .mode();
    assert_eq!(mode & 0o222, 0, "a checkout is written to by nobody");
    let told = std::fs::read_to_string(there.join("git.env")).unwrap();
    assert!(told.contains("GIT_TERMINAL_PROMPT=0"), "{told}");
    for name in [
        "GIT_ASKPASS=",
        "SSH_ASKPASS=",
        "GH_TOKEN=",
        "GITHUB_TOKEN=",
        "GH_ENTERPRISE_TOKEN=",
        "DISPLAY=",
        "WAYLAND_DISPLAY=",
        "GIT_CONFIG_",
    ] {
        assert!(
            !told.lines().any(|one| one.starts_with(name)),
            "{name}: {told}"
        );
    }
    // Once for an epic: told of once.
    let (again, fetched) = far.fetches(&pinned).await.unwrap();
    assert_eq!((again, fetched), (put, None));
}
