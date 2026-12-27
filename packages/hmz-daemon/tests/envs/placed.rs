//! What a machine says of itself, and what goes with whichever environment of it is let go of.

use std::os::unix::fs::PermissionsExt;
use std::sync::Arc;

use hmz_daemon::seam::env::Hardware;
use hmz_daemon::seam::reach::{Controller, Envs};

use crate::controller::{Double, Over};
use crate::far::{machines, there};
use crate::home::{Home, is_gone, says, soon};
use crate::local::here;

/// `unfenced` of what `env.open` answers (`protocol/envdriver/openrpc.json`): what a driver says of
/// the fences of a machine it brings up goes with where that machine is, by which a session held to
/// a permission is refused there; one that says nothing of them says nothing there either.
#[tokio::test(flavor = "multi_thread")]
async fn whether_a_machine_can_fence_is_said_where_it_is() {
    let double = Arc::<Double>::default();
    let settings = "[runtimes.double.no]\nunfenced = true\n\
                    [runtimes.double.no.sandbox]\ntarget = \"ssh://box\"\n\
                    [runtimes.double.yes]\nunfenced = false\n\
                    [runtimes.double.yes.sandbox]\ntarget = \"ssh://box\"\n\
                    [runtimes.double.mute.sandbox]\ntarget = \"ssh://box\"\n";
    let home = Home::with(settings, Some(Arc::new(Over(double))));
    for (machine, unfenced) in [("no", Some(true)), ("yes", Some(false)), ("mute", None)] {
        let env = home.envs.open(&home.spec(machine)).await.unwrap();
        assert_eq!(env.placement().wire.unfenced, unfenced, "{machine}");
        env.close().await;
    }
}

/// The GPUs of a machine are those `CUDA_VISIBLE_DEVICES` leaves there to be seen.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_has_the_gpus_it_lets_be_seen() {
    let bin = tempfile::TempDir::new().unwrap();
    let smi = bin.path().join("nvidia-smi");
    let says = "#!/bin/sh\necho '0, GPU-a, 100'\necho '1, GPU-b, 200'\necho '2, GPU-c, 300'\n";
    std::fs::write(&smi, says).unwrap();
    std::fs::set_permissions(&smi, std::fs::Permissions::from_mode(0o755)).unwrap();
    for (visible, gpus) in [(None, 3), (Some("1,2"), 2), (Some(""), 0)] {
        let double = Arc::<Double>::default();
        let path = format!("{}:/usr/bin:/bin", bin.path().display());
        *double.path.lock().unwrap() = Some(path);
        if let Some(visible) = visible {
            let mut says = double.says.lock().unwrap();
            says.insert("CUDA_VISIBLE_DEVICES", visible.to_owned());
        }
        let over: Arc<dyn Controller> = Arc::new(Over(double));
        let settings = "[runtimes.double.b.sandbox]\ntarget = \"ssh://box\"\nmanaged = false\n";
        let home = Home::with(settings, Some(over));
        let env = home.envs.open(&home.spec("b")).await.unwrap();
        assert_eq!(env.hardware().gpus, gpus, "{visible:?}");
    }
}

/// A machine whose every program named here prints what it is given to, or fails where that is
/// nothing, with these settings of it.
async fn told(programs: &[(&str, &str)], resources: &str) -> Hardware {
    let bin = tempfile::TempDir::new().unwrap();
    for (name, says) in programs {
        let at = bin.path().join(name);
        let does = match *says {
            "" => "exit 1".to_owned(),
            says => format!("echo '{says}'"),
        };
        std::fs::write(&at, format!("#!/bin/sh\n{does}\n")).unwrap();
        std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    let double = Arc::<Double>::default();
    *double.path.lock().unwrap() = Some(format!("{}:/usr/bin:/bin", bin.path().display()));
    let over: Arc<dyn Controller> = Arc::new(Over(double));
    let settings = "[runtimes.double.b.sandbox]\ntarget = \"ssh://box\"\nmanaged = false\n";
    let home = Home::with(&format!("{settings}{resources}"), Some(over));
    let env = home.envs.open(&home.spec("b")).await.unwrap();
    let (all, some) = (env.hardware(), env.hardware_but_gpus());
    assert_eq!((some.cpus, some.memory), (all.cpus, all.memory));
    all
}

/// REQ-FLOW-037, scenario "Container with a limit": what the driver says it gave, and the rest as
/// it is found on the host.
#[tokio::test(flavor = "multi_thread")]
async fn a_container_has_what_it_was_given_and_the_rest_of_its_host() {
    // What reads `/proc/meminfo` there is `sed`, in KiB, and a Mac has `sysctl` say the bytes.
    let host = [
        ("nproc", "64"),
        ("sed", "134217728"),
        ("sysctl", "137438953472"),
    ];
    let whole = told(&host, "").await;
    assert_eq!((whole.cpus, whole.memory), (64, 137_438_953_472));
    let limit = "[runtimes.double.b.sandbox.resources]\ncpu_count = 4\n";
    let limited = told(&host, limit).await;
    assert_eq!((limited.cpus, limited.memory), (4, 137_438_953_472));
}

/// REQ-FLOW-037, scenario "Amount the machine does not tell".
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_that_tells_nothing_has_one_cpu() {
    let mute = ["nproc", "getconf", "sysctl", "sed", "nvidia-smi"].map(|one| (one, ""));
    let has = told(&mute, "").await;
    assert_eq!(
        (has.cpus, has.memory, has.gpus, has.gpu_memory),
        (1, 0, 0, 0)
    );
}

/// An environment that was closed opens no terminal, here or on another machine, and says why.
#[tokio::test(flavor = "multi_thread")]
async fn a_closed_environment_opens_no_terminal() {
    let (here, there) = (here().await, there("b").await);
    for (home, env) in [(&here.home, &here.env), (&there.home, &there.env)] {
        env.close().await;
        let why = soon(env.pty(None, 80, 24)).await.err().unwrap();
        let closed = format!("the environment at {} is closed", home.work().display());
        assert_eq!(why.message, closed);
    }
}

/// A subdirectory is worked in through the anchor of its workspace, which letting go of the
/// subdirectory leaves as it is, with what runs over it.
#[tokio::test(flavor = "multi_thread")]
async fn letting_a_subdirectory_go_closes_nothing_of_its_workspace() {
    let (home, double) = machines();
    let env = home.envs.open(&home.spec("b")).await.unwrap();
    env.write("file", b"x").await.unwrap();
    let sub = env.subdir("sub").await.unwrap();
    sub.write("file", b"y").await.unwrap();
    let sh = ["sh", "-c", "echo $$ >pid; echo up; cat"].map(str::to_owned);
    let pty = env.pty(Some(sh.to_vec()), 80, 24).await.unwrap();
    says(&pty, "up").await;
    let opened = double.asked("anchors.open").len();

    soon(sub.close()).await;

    assert_eq!(double.asked("anchors.close").len(), 0);
    assert_eq!(soon(env.read("sub/file")).await.unwrap(), b"y");
    assert_eq!(double.asked("anchors.open").len(), opened);
    assert!(!is_gone(home.pid("pid").await));
    soon(env.close()).await;
}
