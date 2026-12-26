//! A program run to its end, within a time and with everything it says read, for as long as the
//! call it is run for is not given up.

use std::cell::RefCell;
use std::io::{self, Read};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::sync::{Arc, Mutex};
use std::thread::{sleep, spawn};
use std::time::{Duration, Instant};

use tokio_util::sync::CancellationToken;

use crate::session::lock;

/// How long what is left to be read of one that ended is waited for: what it leaves behind, as ssh
/// does the connection it shares, may hold its output open for good.
const LEFT: Duration = Duration::from_secs(2);
/// How long one told to end is given to, as git does to take its locks away.
pub const ENDING: Duration = Duration::from_secs(1);

/// What one says that is not done as its call was given up.
pub const GIVEN_UP: &str = "the call was given up";

thread_local! {
    /// What gives up the call this thread works for.
    static CALL: RefCell<CancellationToken> = RefCell::default();
}

/// Works for a call: what it runs or waits for ends once `cancelled` is.
pub fn during<T>(cancelled: CancellationToken, does: impl FnOnce() -> T) -> T {
    struct Before(CancellationToken);
    impl Drop for Before {
        fn drop(&mut self) {
            CALL.replace(std::mem::take(&mut self.0));
        }
    }
    let _before = Before(CALL.replace(cancelled));
    does()
}

/// What gives up the call this thread works for: nothing, where it is for none.
pub fn cancelled() -> CancellationToken {
    CALL.with_borrow(CancellationToken::clone)
}

/// Refuses to go on for a call given up.
pub fn wanted() -> Result<(), String> {
    match cancelled().is_cancelled() {
        true => Err(GIVEN_UP.to_owned()),
        false => Ok(()),
    }
}

/// What one that ended said.
pub struct Ran {
    pub out: String,
    pub err: String,
    /// Whether it ended well, or None for one ended for taking too long.
    pub well: Option<bool>,
}

/// Tells a program these of this process's variables, and nothing else.
pub fn told<'a>(command: &'a mut Command, names: &[&str]) -> &'a mut Command {
    let said = names.iter();
    let said = said.filter_map(|name| Some((name, std::env::var_os(name)?)));
    command.env_clear().envs(said)
}

/// Runs a program that reads nothing. One that takes longer than `patience`, or whose call is given
/// up, is ended with every program it started.
pub fn run(command: &mut Command, patience: Duration) -> io::Result<Ran> {
    runs(command, patience, true)
}

/// As [`run`], and ends what it leaves running as well.
pub fn run_whole(command: &mut Command, patience: Duration) -> io::Result<Ran> {
    runs(command, patience, false)
}

fn runs(command: &mut Command, patience: Duration, leaves: bool) -> io::Result<Ran> {
    let given_up = || io::Error::other(GIVEN_UP);
    let cancelled = cancelled();
    if cancelled.is_cancelled() {
        return Err(given_up());
    }
    #[cfg(target_os = "linux")]
    ends_with_this(command);
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0)
        .spawn()?;
    let (out, err) = (drained(child.stdout.take()), drained(child.stderr.take()));
    let well = waited(&mut child, patience, leaves, &cancelled);
    if well.is_none() && cancelled.is_cancelled() {
        return Err(given_up());
    }
    let until = Instant::now() + LEFT;
    Ok(Ran {
        out: out.said(until),
        err: err.said(until),
        well,
    })
}

/// Has a program told to end once this process is gone, however that went: whoever comes after it
/// does the same in the same place. The thread that starts one waits for it, as the system looks
/// at that thread rather than at the process.
#[cfg(target_os = "linux")]
fn ends_with_this(command: &mut Command) {
    let this = std::process::id() as i32;
    let asks = move || {
        // SAFETY: two plain system calls, which may be made between a fork and an exec.
        let (asked, over) = unsafe {
            let asked = libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM, 0, 0, 0);
            (asked, libc::getppid())
        };
        match (asked, over) {
            (0, over) if over == this => Ok(()),
            (0, _) => Err(io::Error::from_raw_os_error(libc::ESRCH)),
            _ => Err(io::Error::last_os_error()),
        }
    };
    // SAFETY: what is run there allocates nothing and takes no lock.
    unsafe { command.pre_exec(asks) };
}

/// What is read of a program as it says it.
struct Drained {
    held: Arc<Mutex<Vec<u8>>>,
    /// Closed once there is no more.
    ended: Receiver<()>,
}

fn drained(from: Option<impl Read + Send + 'static>) -> Drained {
    let held = Arc::new(Mutex::new(Vec::new()));
    let (ends, ended) = channel::<()>();
    let into = held.clone();
    spawn(move || {
        let _ends = ends;
        let mut some = [0; 8192];
        let Some(mut from) = from else { return };
        loop {
            match from.read(&mut some) {
                Ok(count) if count > 0 => lock(&into).extend_from_slice(&some[..count]),
                Err(why) if why.kind() == io::ErrorKind::Interrupted => {}
                _ => return,
            }
        }
    });
    Drained { held, ended }
}

impl Drained {
    /// All of it, or what there is by `until`.
    fn said(self, until: Instant) -> String {
        let left = until.saturating_duration_since(Instant::now());
        let _ = self.ended.recv_timeout(left);
        String::from_utf8_lossy(&lock(&self.held)).into_owned()
    }
}

/// Whether a child has ended. It is left to be waited for, so that its number stays its own.
fn has_ended(child: &Child) -> bool {
    let how = libc::WEXITED | libc::WNOHANG | libc::WNOWAIT;
    // SAFETY: a question of a child of this process, answered into a value of its own.
    let (asked, said) = unsafe {
        let mut said: libc::siginfo_t = std::mem::zeroed();
        (libc::waitid(libc::P_PID, child.id(), &mut said, how), said)
    };
    match asked {
        0 => said.si_signo != 0,
        _ => io::Error::last_os_error().raw_os_error() != Some(libc::EINTR),
    }
}

/// Waits for a child to end, and says how it did, or None for one that was ended.
fn waited(
    child: &mut Child,
    patience: Duration,
    leaves: bool,
    cancelled: &CancellationToken,
) -> Option<bool> {
    let ends = |child: &Child, until: Instant, cut: &dyn Fn() -> bool| {
        while !has_ended(child) {
            if Instant::now() >= until || cut() {
                return false;
            }
            sleep(Duration::from_millis(5));
        }
        true
    };
    // SAFETY: a plain system call on a group whose leader has not been waited for.
    let tells = |child: &Child, signal| unsafe { libc::killpg(child.id() as i32, signal) };
    let until = Instant::now() + patience;
    let ended = ends(child, until, &|| cancelled.is_cancelled());
    if !ended {
        tells(child, libc::SIGTERM);
        ends(child, Instant::now() + ENDING, &|| false);
    }
    if !ended || !leaves {
        tells(child, libc::SIGKILL);
    }
    let how = child.wait();
    how.ok().filter(|_| ended).map(|how| how.success())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::flow::descent::is_running;

    #[test]
    fn one_that_never_ends_is_ended_with_what_it_started() {
        let since = Instant::now();
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "echo said; sleep 60 & sleep 60"]);
        let ran = run(&mut command, Duration::from_millis(200)).unwrap();
        assert_eq!((ran.well, ran.out.as_str()), (None, "said\n"));
        assert!(since.elapsed() < Duration::from_secs(30));
    }

    #[test]
    fn what_one_leaves_running_is_not_waited_for() {
        let since = Instant::now();
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "sleep 40 & echo said; echo $! >&2"]);
        let ran = run(&mut command, Duration::from_secs(60)).unwrap();
        let left: i32 = ran.err.trim().parse().unwrap();
        // SAFETY: a plain system call, on what this test left running.
        unsafe { libc::kill(left, libc::SIGKILL) };
        assert_eq!((ran.well, ran.out.as_str()), (Some(true), "said\n"));
        assert!(since.elapsed() < Duration::from_secs(30));
    }

    #[test]
    fn what_one_leaves_running_is_ended_where_asked() {
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "sleep 40 & echo $!"]);
        let ran = run_whole(&mut command, Duration::from_secs(60)).unwrap();
        assert_eq!(ran.well, Some(true));
        let left: i32 = ran.out.trim().parse().unwrap();
        let until = Instant::now() + Duration::from_secs(20);
        while is_running(left) {
            assert!(Instant::now() < until, "it was left running");
            sleep(Duration::from_millis(5));
        }
    }

    /// One that goes on at full load whatever it is told, as an old git may amid a fetch, is killed
    /// a second later with what it started.
    #[test]
    fn one_that_heeds_nothing_is_killed_with_what_it_started() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("pids");
        let goes_on = "while :; do :; done";
        let does = format!(
            "trap '' TERM; sh -c '{goes_on}' & echo $! $$ >'{0}.new'; mv '{0}.new' '{0}'; {goes_on}",
            at.display()
        );
        let call = CancellationToken::new();
        let gives_up = call.clone();
        let both = spawn(move || {
            let until = Instant::now() + Duration::from_secs(20);
            let said = loop {
                if let Ok(said) = std::fs::read_to_string(&at) {
                    break said;
                }
                assert!(Instant::now() < until, "it did not start");
                sleep(Duration::from_millis(5));
            };
            gives_up.cancel();
            let pids = said.split_whitespace().map(|one| one.parse().unwrap());
            (Instant::now(), pids.collect::<Vec<i32>>())
        });
        let ran = during(call, || {
            let mut command = Command::new("/bin/sh");
            run(command.args(["-c", &does]), Duration::from_secs(60))
        });
        let ended = Instant::now();
        assert_eq!(ran.err().unwrap().to_string(), GIVEN_UP);
        let (since, both) = both.join().unwrap();
        let took = ended.saturating_duration_since(since);
        assert!(
            took >= ENDING / 2 && took < Duration::from_secs(20),
            "{took:?}"
        );
        assert_eq!(both.len(), 2);
        let until = Instant::now() + Duration::from_secs(20);
        while both.iter().any(|one| is_running(*one)) {
            assert!(Instant::now() < until, "{both:?} go on");
            sleep(Duration::from_millis(5));
        }
    }

    /// One that will not end as it is told to is ended all the same.
    #[test]
    fn one_whose_call_is_given_up_is_ended() {
        let call = CancellationToken::new();
        let (gives_up, since) = (call.clone(), Instant::now());
        let waits = spawn(move || {
            sleep(Duration::from_millis(100));
            gives_up.cancel();
        });
        let ran = during(call, || {
            let mut command = Command::new("/bin/sh");
            command.args(["-c", "trap '' TERM; while :; do sleep 1; done"]);
            let ran = run(&mut command, Duration::from_secs(60));
            // Nor is another started.
            let next = run(
                &mut Command::new("/nowhere/at-all"),
                Duration::from_secs(60),
            );
            [ran, next].map(|ran| ran.err().unwrap().to_string())
        });
        waits.join().unwrap();
        assert_eq!(ran, [GIVEN_UP, GIVEN_UP]);
        assert!(since.elapsed() < Duration::from_secs(30));
        assert!(wanted().is_ok());
    }
}
