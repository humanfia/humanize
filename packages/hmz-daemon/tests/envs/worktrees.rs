//! Worktrees added to one repository at once. Git looks at the others as it adds one, and fails where
//! it finds another half made.

use std::fs;
use std::future::poll_fn;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::task::Poll;
use std::time::Duration;

use futures_util::future::join_all;
use hmz_daemon::seam::env::{Command, EnvDriver};
use hmz_daemon::seam::reach::{Controller, Envs};

use crate::common::pythons::script;
use crate::controller::{Double, Over};
use crate::home::{Home, rewound, soon};

const MACHINES: &str = "
[machines.double.b.sandbox]
target = \"ssh://box\"
managed = false
";
const MADE: &str = "git init -q -b main; mkdir sub; echo one >sub/file; git add .; \
                    git -c user.name=x -c user.email=x commit -qm one";

/// A machine whose git is a stand-in as it adds a worktree, and that of the system for the rest.
struct Machine {
    home: Home,
    env: Arc<dyn EnvDriver>,
}

impl Machine {
    /// `adding` is what the stand-in does first, in `beside`, with `$from` where it adds from.
    async fn new(adding: &str) -> Self {
        let double = Arc::<Double>::default();
        let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
        let home = Home::with(MACHINES, Some(over));
        *double.state.lock().unwrap() = Some(home.work().with_file_name("theirs"));
        let bin = home.work().with_file_name("bin");
        let beside = home.work().with_file_name("beside");
        fs::create_dir(&beside).unwrap();
        let paths = std::env::var("PATH").unwrap();
        let said = format!(
            "PATH='{paths}'\n\
             case \" $* \" in *' worktree add '*) ;; *) exec git \"$@\" ;; esac\n\
             from=; was=; for one; do [ \"$was\" != -C ] || from=$one; was=$one; done\n\
             cd '{}' || exit\n{adding}\nexec git \"$@\"",
            beside.display()
        );
        script(&bin.join("git"), &said);
        *double.path.lock().unwrap() = Some(format!("{}:{paths}", bin.display()));
        let env = soon(home.envs.open(&home.spec("b"))).await.unwrap();
        let machine = Self { home, env };
        machine.makes(&machine.env).await;
        machine
    }

    async fn makes(&self, env: &Arc<dyn EnvDriver>) {
        let made = env.exec(Command::Script(MADE.to_owned()), None, &[]).await;
        assert_eq!(made.unwrap().status, 0);
    }

    fn beside(&self, name: &str) -> PathBuf {
        self.home.work().with_file_name("beside").join(name)
    }

    /// How many worktrees the repository of the workspace has beside its own.
    fn has(&self) -> usize {
        let kept = fs::read_dir(self.home.work().join(".git/worktrees"));
        kept.map_or(0, Iterator::count)
    }
}

async fn appears(path: &Path) {
    rewound(async {
        while !path.exists() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await;
}

/// Whichever directory of the repository each is asked for from, one in a worktree of it too.
#[tokio::test]
async fn worktrees_of_one_repository_are_added_one_at_a_time() {
    // It is at work until it has removed what it made, unless another is.
    let adding = "mkdir busy || { echo \"$from\" >>overlapped; exit 1; }
                  sleep 0.2; git \"$@\"; ended=$?; rmdir busy; exit $ended";
    let machine = Machine::new(adding).await;
    let env = &machine.env;
    let linked = rewound(env.worktree(None, None)).await.unwrap();
    let sub = env.subdir("sub").await.unwrap();
    let below = linked.subdir("sub").await.unwrap();

    let asked = [env, &sub, &linked, &below, env];
    let added = rewound(join_all(asked.map(|one| one.worktree(None, None)))).await;

    let overlapped = fs::read_to_string(machine.beside("overlapped"));
    assert_eq!(overlapped.unwrap_or_default(), "");
    for one in added {
        assert_eq!(one.unwrap().read("sub/file").await.unwrap(), b"one\n");
    }
    assert_eq!(machine.has(), 6);
}

#[tokio::test]
async fn worktrees_of_two_repositories_do_not_wait_for_one_another() {
    // Each ends once the other has begun.
    let adding = "case $from in */other) mine=other its=one ;; *) mine=one its=other ;; esac
                  : >$mine; for _ in $(seq 300); do [ -e $its ] && break; sleep 0.1; done
                  [ -e $its ] || { echo alone >&2; exit 1; }";
    let machine = Machine::new(adding).await;
    // In the directory of the first, which is not what tells them apart.
    let other = machine.env.subdir("other").await.unwrap();
    machine.makes(&other).await;

    let asked = [&machine.env, &other].map(|one| one.worktree(None, None));

    for one in rewound(join_all(asked)).await {
        one.unwrap();
    }
}

/// Nor does it add one later on.
#[tokio::test]
async fn whoever_gives_up_waiting_for_a_turn_is_let_go_at_once() {
    let adding = "echo >>begun; : >at-work; while [ ! -e go ]; do sleep 0.05; done";
    let machine = Machine::new(adding).await;
    let first = machine.env.clone();
    let first = tokio::spawn(async move { first.worktree(None, None).await.map(drop) });
    appears(&machine.beside("at-work")).await;

    let waits = tokio::time::timeout(Duration::from_millis(500), machine.env.worktree(None, None));
    assert!(waits.await.is_err(), "it did not wait for its turn");
    soon(machine.env.write("file", b"held")).await.unwrap();

    fs::write(machine.beside("go"), "").unwrap();
    rewound(first).await.unwrap().unwrap();
    rewound(machine.env.worktree(None, None)).await.unwrap();
    assert_eq!(fs::read(machine.beside("begun")).unwrap(), b"\n\n");
    assert_eq!(machine.has(), 2);
}

#[tokio::test]
async fn closing_waits_for_no_turn() {
    let adding = ": >at-work; exec sleep 60";
    let machine = Machine::new(adding).await;
    let env = &machine.env;
    let mut first = env.worktree(None, None);
    let mut second = env.worktree(None, None);
    let at_work = machine.beside("at-work");
    rewound(poll_fn(|cx| {
        assert!(first.as_mut().poll(cx).is_pending());
        assert!(second.as_mut().poll(cx).is_pending());
        cx.waker().wake_by_ref();
        if at_work.exists() {
            Poll::Ready(())
        } else {
            Poll::Pending
        }
    }))
    .await;

    soon(env.close()).await;

    for one in soon(join_all([first, second])).await {
        assert_eq!(one.err().unwrap().kind, "EnvError");
    }
    assert_eq!(machine.has(), 0);
}

/// What git says where a worktree that another process is adding is half made.
const HALF_MADE: &str = "echo >>tried
    half=.git/worktrees/other/commondir
    [ -e whole ] || { echo \"fatal: failed to read $half: Success\" >&2; exit 128; }";

/// A run of another epic, or the user, takes no turns with this.
#[tokio::test]
async fn a_worktree_another_process_has_half_made_is_waited_for() {
    let machine = Machine::new(HALF_MADE).await;
    let env = machine.env.clone();
    let added = tokio::spawn(async move { env.worktree(None, None).await.map(drop) });
    appears(&machine.beside("tried")).await;

    fs::write(machine.beside("whole"), "").unwrap();

    rewound(added).await.unwrap().unwrap();
    assert_eq!(machine.has(), 1);
}

#[tokio::test]
async fn a_worktree_left_half_made_is_said_to_be_why() {
    let machine = Machine::new(HALF_MADE).await;

    let why = rewound(machine.env.worktree(None, None))
        .await
        .err()
        .unwrap();

    assert_eq!(why.kind, "WorktreeError");
    assert!(why.message.contains("worktrees/other/commondir"), "{why}");
}

/// Git is asked once where trying again changes nothing.
#[tokio::test]
async fn a_worktree_git_refuses_is_refused_at_once() {
    let machine = Machine::new("echo >>tried").await;

    let why = rewound(machine.env.worktree(Some("no-such"), None)).await;

    assert_eq!(why.err().unwrap().kind, "WorktreeError");
    assert_eq!(fs::read(machine.beside("tried")).unwrap(), b"\n");
}
