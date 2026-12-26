//! Terminals, here and on another machine: each ends, says why, and goes with what it is of.

use std::os::unix::fs::PermissionsExt;
use std::sync::Arc;
use std::sync::atomic::Ordering;
use std::time::Duration;

use hmz_daemon::seam::env::EnvDriver;
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;

use crate::far::there;
use crate::home::{ends, is_gone, reads, says, soon};
use crate::local::here;

fn sh(script: &str) -> Option<Vec<String>> {
    Some(["sh", "-c", script].map(str::to_owned).to_vec())
}

/// Said on the terminal and by its status, as a shell says it.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_that_cannot_be_run_there_is_said_on_its_terminal() {
    let there = there("b").await;
    std::fs::write(there.at("text"), "text").unwrap();
    let text = there.at("text").to_str().unwrap().to_owned();

    for (program, status, why) in [
        ("no-such-program".to_owned(), 127, "No such file"),
        (text, 126, "Permission denied"),
    ] {
        let pty = there.env.pty(Some(vec![program.clone()]), 80, 24).await;
        let pty = pty.unwrap();
        let said = String::from_utf8(soon(reads(&pty)).await).unwrap();
        assert!(said.starts_with(&format!("{program}: ")), "{said:?}");
        assert!(said.contains(why) && said.ends_with("\r\n"), "{said:?}");
        assert_eq!(soon(pty.wait()).await, status);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_whose_connection_went_is_hung_up() {
    let there = there("b").await;
    let pty = there.env.pty(sh("echo $$ >pid; sleep 60"), 80, 24).await;
    let pty = pty.unwrap();
    let pid = there.home.pid("pid").await;

    there.double.breaks();

    assert_eq!(soon(pty.wait()).await, 128 + libc::SIGHUP);
    assert_eq!(soon(pty.read()).await, b"");
    assert!(!there.env.available());
    let _ = killpg(Pid::from_raw(pid), Signal::SIGKILL);
}

/// One held for nobody reading it is let go of as it is killed, or its end were never heard.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_that_is_held_there_is_killed_all_the_same() {
    let there = there("b").await;
    let pty = there.env.pty(sh("echo $$ >pid; exec yes"), 80, 24).await;
    let pty = pty.unwrap();
    let pid = there.home.pid("pid").await;
    let holds = || there.double.asked("exec.hold");
    soon(async {
        while holds().is_empty() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await;

    // Sooner than one whose end is not heard is given up.
    let killing = tokio::time::timeout(Duration::from_secs(8), pty.kill());
    killing.await.expect("its end is heard");

    assert_eq!(pty.wait().await, 137);
    assert_eq!(holds().last().unwrap()["held"], false);
    ends(pid).await;
}

/// Of one that cannot be held, no more is kept for whoever reads it than a few megabytes: the
/// last of what it wrote.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_terminal_that_cannot_be_held_wrote_first_is_dropped() {
    let there = there("b").await;
    there.double.holds_none.store(true, Ordering::SeqCst);
    let wrote = "echo begin; head -c 12000000 /dev/zero | tr '\\0' x; echo; echo end";
    let pty = there.env.pty(sh(wrote), 80, 24).await.unwrap();
    let waits = tokio::time::timeout(Duration::from_secs(60), pty.wait());
    assert_eq!(waits.await.expect("it is not held up"), 0);

    let held = soon(reads(&pty)).await;

    assert!((1 << 20..9 << 20).contains(&held.len()), "{}", held.len());
    assert!(!held.starts_with(b"begin") && held.ends_with(b"end\r\n"));
    assert_eq!(there.double.asked("exec.hold").len(), 1);
}

/// Nothing is kept of what a program here writes to a terminal nobody reads: the program waits.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_nobody_reads_holds_up_its_program_here() {
    let here = here().await;
    let wrote = "head -c 3000000 /dev/zero | tr '\\0' x; echo >wrote; echo; echo end";
    let pty = here.env.pty(sh(wrote), 80, 24).await.unwrap();
    let over = tokio::time::timeout(Duration::from_millis(500), pty.wait()).await;
    assert!(over.is_err() && !here.at("wrote").exists());

    let held = tokio::time::timeout(Duration::from_secs(60), reads(&pty)).await;
    let held = held.expect("it goes on once it is read");

    assert_eq!(held.iter().filter(|one| **one == b'x').count(), 3_000_000);
    assert!(held.ends_with(b"end\r\n"));
    assert_eq!(soon(pty.wait()).await, 0);
}

/// Closing an environment ends its terminals, with the program each has in its foreground, which a
/// shell puts in a group of its own; closing a derived one those of it alone.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_goes_with_its_environment() {
    let (here, there) = (here().await, there("b").await);

    for (home, env) in [(&here.home, &here.env), (&there.home, &there.env)] {
        let sub = env.subdir("sub").await.unwrap();
        let at_home = format!("HOME={}", home.work().display());
        let opens = async |env: &Arc<dyn EnvDriver>, name: &str| {
            let bash = ["env", &at_home, "bash", "--norc", "--noprofile", "-i"].map(str::to_owned);
            let pty = env.pty(Some(bash.to_vec()), 80, 24).await.unwrap();
            let at = home.work().join(name);
            let line = format!("sh -c 'echo $$ >\"{}\"; exec sleep 60'\n", at.display());
            pty.write(line.as_bytes()).await;
            (pty, home.pid(name).await)
        };
        let (first, one) = opens(env, "one").await;
        let (second, two) = opens(&sub, "two").await;

        sub.close().await;
        assert_eq!(soon(second.wait()).await, 137);
        ends(two).await;
        first.write(b"\n").await;
        assert!(!is_gone(one));

        env.close().await;
        assert_eq!(soon(first.wait()).await, 137);
        ends(one).await;
        let shell = Some(vec!["/bin/sh".to_owned()]);
        let Err(why) = env.pty(shell, 80, 24).await else {
            panic!("a terminal of an environment that is closed");
        };
        assert!(why.message.contains("closed"), "{why}");
    }
}

/// With no program said, it is the login shell of whoever the machine is reached as.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_of_no_program_is_the_login_shell() {
    let there = there("b").await;
    let shell = there.home.work().with_file_name("their-shell");
    std::fs::write(&shell, "#!/bin/sh\necho \"it is $* in $(pwd).\"\n").unwrap();
    std::fs::set_permissions(&shell, std::fs::Permissions::from_mode(0o755)).unwrap();
    let said = shell.to_str().unwrap().to_owned();
    there.double.says.lock().unwrap().insert("SHELL", said);

    let pty = there.env.pty(None, 400, 24).await.unwrap();

    let at = there.home.work();
    says(&pty, &format!("it is -l in {}.", at.display())).await;
    assert_eq!(soon(pty.wait()).await, 0);
}
