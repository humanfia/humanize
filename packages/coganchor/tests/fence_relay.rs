//! `coganchor internal fence --relay` run for real, handed connections as the wrapper outside a
//! bubblewrap fence hands them: what a caller hears of the program at the port it listens on.
//! Run in this machine's own network namespace, which the relay cannot tell from one of its own.
#![cfg(target_os = "linux")]

use std::io::{BufRead, BufReader, IoSlice, Read, Write};
use std::net::{Shutdown, TcpListener};
use std::os::fd::{AsFd, AsRawFd, OwnedFd};
use std::os::unix::net::UnixStream;
use std::os::unix::process::CommandExt;
use std::process::{Child, ChildStdout, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

use coganchor::fence::relay;
use nix::poll::{PollFd, PollFlags, poll};
use nix::sys::socket::{ControlMessage, MsgFlags, sendmsg};

#[path = "common/alone.rs"]
mod alone;

/// More than a socket pair holds with nobody reading, and less than what the program's own
/// connection holds with it: the program can say it all and end, and some is still on its way.
const LONG: usize = 400_000;

struct Fenced {
    relay: Child,
    said: BufReader<ChildStdout>,
    inward: OwnedFd,
    port: u16,
}

impl Fenced {
    /// The relay, running a Python `script` that finds `port` and `long` set. It says its pid.
    fn runs(script: &str) -> Fenced {
        let port = TcpListener::bind(("127.0.0.1", 0))
            .and_then(|one| one.local_addr())
            .unwrap()
            .port();
        let (inward, theirs) = relay::channel().unwrap();
        let (_heard, report) = nix::unistd::pipe().unwrap();
        let script = format!(
            "import os, socket, sys, time\n\
             port, long = {port}, {LONG}\n\
             print(os.getpid(), flush=True)\n\
             def listens():\n\
             \x20   s = socket.socket()\n\
             \x20   s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n\
             \x20   s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * long)\n\
             \x20   s.bind(('127.0.0.1', port)); s.listen()\n\
             \x20   return s\n\
             {script}"
        );
        let mut command = Command::new(env!("CARGO_BIN_EXE_coganchor"));
        command
            .args(["internal", "fence", "--relay"])
            .args(["--report", &report.as_raw_fd().to_string()])
            .args(["--inward", &theirs.as_raw_fd().to_string()])
            .args(["--", "python3", "-I", "-c", &script])
            .stdout(Stdio::piped());
        let theirs_fd = theirs.as_raw_fd();
        // SAFETY: fcntl is async-signal-safe, and the descriptor is open until after the spawn.
        unsafe {
            command.pre_exec(move || match libc::fcntl(theirs_fd, libc::F_SETFD, 0) {
                -1 => Err(std::io::Error::last_os_error()),
                _ => Ok(()),
            });
        }
        let mut relay = command.spawn().expect("coganchor runs");
        let said = BufReader::new(relay.stdout.take().unwrap());
        Fenced {
            relay,
            said,
            inward,
            port,
        }
    }

    /// The next number the program says.
    fn says(&mut self) -> i32 {
        let mut line = String::new();
        self.said.read_line(&mut line).unwrap();
        line.trim().parse().expect(&line)
    }

    /// A connection to the port the program listens on, which has sent `ping` and no more.
    fn dialled(&self) -> UnixStream {
        let near = self.dialled_open();
        near.shutdown(Shutdown::Write).unwrap();
        near
    }

    /// A connection to the port the program listens on, which has sent `ping` and may go on.
    fn dialled_open(&self) -> UnixStream {
        let (mut near, far) = UnixStream::pair().unwrap();
        let named = self.port.to_be_bytes();
        sendmsg::<()>(
            self.inward.as_raw_fd(),
            &[IoSlice::new(&named)],
            &[ControlMessage::ScmRights(&[far.as_raw_fd()])],
            MsgFlags::MSG_NOSIGNAL,
            None,
        )
        .unwrap();
        near.set_read_timeout(Some(Duration::from_secs(30)))
            .unwrap();
        near.write_all(b"ping").unwrap();
        near
    }

    fn ended(mut self) -> ExitStatus {
        self.relay.wait().unwrap()
    }
}

/// Waits until a process has gone, reaped and all.
fn gone(pid: i32) {
    let until = Instant::now() + Duration::from_secs(30);
    while std::path::Path::new(&format!("/proc/{pid}")).exists() {
        assert!(Instant::now() < until, "{pid} is still there");
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Waits until all that a program which has ended said at its `port` is on the relay's side of
/// the connection, the end of it too: until then, something sent to it loses the rest.
fn arrived(port: u16) {
    const FIN_WAIT2: &str = "05";
    let end = format!(":{port:04X}");
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        let held = std::fs::read_to_string("/proc/net/tcp").unwrap();
        if held.lines().any(|line| {
            let said: Vec<_> = line.split_whitespace().collect();
            said[1].ends_with(&end) && said[3] == FIN_WAIT2
        }) {
            return;
        }
        assert!(Instant::now() < until, "{held}");
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// How much `from` is told before it ends, however it ends.
fn heard(mut from: UnixStream) -> usize {
    let mut held = Vec::new();
    if let Err(why) = from.read_to_end(&mut held) {
        assert_eq!(why.kind(), std::io::ErrorKind::ConnectionReset, "{why}");
    }
    held.len()
}

/// A connection handed in before the program listens waits for it, and is answered.
#[test]
fn a_program_slow_to_listen_is_waited_for() {
    let mut fenced = Fenced::runs(
        "time.sleep(1)\n\
         c, _ = listens().accept(); c.sendall(c.recv(4)); c.close(); sys.exit(3)\n",
    );
    fenced.says();
    let dialled = fenced.dialled();
    assert_eq!(heard(dialled), 4);
    assert_eq!(fenced.ended().code(), Some(3));
}

/// What a program said before it ended is heard whole, as it is of one that no fence holds.
#[test]
fn the_last_words_of_a_program_that_ended_are_heard() {
    let mut fenced = Fenced::runs(
        "c, _ = listens().accept(); c.recv(4); c.sendall(b'x' * long); c.close(); sys.exit(3)\n",
    );
    let program = fenced.says();
    let dialled = fenced.dialled();
    gone(program);
    // Not read before the program is gone: what the pair does not hold is still inside.
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(heard(dialled), LONG);
    assert_eq!(fenced.ended().code(), Some(3));
}

/// A caller that goes on sending to a program that has ended hears all that had reached this side
/// of the program's connection, as it would of one that no fence holds: more than the pair holds,
/// and with it less than the relay is sent before it reads any of it. What a program's own end
/// still held is lost to the reset, fence or none.
#[test]
fn a_caller_still_sending_hears_the_last_words() {
    const REACHED: usize = 230_000;
    let mut fenced = Fenced::runs(&format!(
        "c, _ = listens().accept(); c.recv(4); c.sendall(b'x' * {REACHED}); c.close()\n\
         sys.exit(3)\n",
    ));
    let program = fenced.says();
    let dialled = fenced.dialled_open();
    gone(program);
    arrived(fenced.port);
    // Each is passed on to a connection whose far end has gone; refused once the relay has too.
    let mut sending = dialled.try_clone().unwrap();
    for _ in 0..5 {
        let _ = sending.write_all(b"more");
        std::thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(heard(dialled), REACHED);
    assert_eq!(fenced.ended().code(), Some(3));
}

/// A stop that comes once the program has ended ends the relay at once, with the status the
/// program ended with.
#[test]
fn a_stop_while_the_last_words_are_passed_on_keeps_the_status() {
    for signal in [libc::SIGTERM, libc::SIGINT, libc::SIGHUP, libc::SIGQUIT] {
        let mut fenced = Fenced::runs(
            "c, _ = listens().accept(); c.recv(4); c.sendall(b'x' * long); c.close()\n\
             sys.exit(3)\n",
        );
        let program = fenced.says();
        let dialled = fenced.dialled();
        gone(program);
        // SAFETY: this test's own child, not waited for yet.
        unsafe { libc::kill(fenced.relay.id() as libc::pid_t, signal) };
        assert_eq!(fenced.ended().code(), Some(3), "{signal}");
        drop(dialled);
    }
}

/// A program told to stop, by a signal the relay passes on, still has its answer heard.
#[test]
fn what_a_program_says_to_a_stop_is_heard() {
    let mut fenced = Fenced::runs(
        "import signal\n\
         c, _ = listens().accept(); c.recv(4)\n\
         def told(*_):\n\
         \x20   c.sendall(b'farewell'); c.close(); sys.exit(3)\n\
         signal.signal(signal.SIGTERM, told); print(0, flush=True)\n\
         while True: time.sleep(1)\n",
    );
    fenced.says();
    let dialled = fenced.dialled();
    fenced.says();
    // SAFETY: this test's own child, not waited for yet.
    unsafe { libc::kill(fenced.relay.id() as libc::pid_t, libc::SIGTERM) };
    assert_eq!(heard(dialled), "farewell".len());
    assert_eq!(fenced.ended().code(), Some(3));
}

/// One that was told to stop keeps the relay for less than one that ended by itself does, where
/// nobody reads what it said last. The best of a few, on a machine that may be busy.
#[test]
fn a_stop_the_program_ended_by_leaves_no_long_wait() {
    let took = (0..5).map(|_| {
        let mut fenced = Fenced::runs(
            "import signal\n\
             signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))\n\
             c, _ = listens().accept(); c.recv(4); c.sendall(b'x' * long)\n\
             print(0, flush=True)\n\
             while True: time.sleep(1)\n",
        );
        let program = fenced.says();
        let dialled = fenced.dialled();
        fenced.says();
        // SAFETY: this test's own child, not waited for yet.
        unsafe { libc::kill(fenced.relay.id() as libc::pid_t, libc::SIGTERM) };
        gone(program);
        let since = Instant::now();
        assert_eq!(fenced.ended().code(), Some(3));
        drop(dialled);
        since.elapsed()
    });
    let took = took.min().unwrap();
    assert!(took < Duration::from_millis(900), "{took:?}");
}

/// A connection that something the program left behind still holds does not keep the fence up.
#[test]
fn a_connection_left_open_does_not_keep_the_relay() {
    let mut fenced = Fenced::runs(
        "c, _ = listens().accept(); c.recv(4)\n\
         left = os.fork()\n\
         if not left:\n\
         \x20   os.close(1); time.sleep(20); os._exit(0)\n\
         print(left, flush=True); os._exit(3)\n",
    );
    let program = fenced.says();
    let dialled = fenced.dialled();
    let left = fenced.says();
    gone(program);
    let since = Instant::now();
    assert_eq!(fenced.ended().code(), Some(3));
    let took = since.elapsed();
    // Its namespace would have taken it along.
    // SAFETY: a process this test's own program started, asleep for as long as this runs.
    unsafe { libc::kill(left, libc::SIGKILL) };
    assert!(took < Duration::from_secs(10), "{took:?}");
    drop(dialled);
}

/// `internal fence --relay --input`: the program's standard input, handed by the wrapper outside,
/// is the program's alone, so that whoever writes to it hears once the program closed it.
#[test]
fn the_input_handed_to_the_relay_is_the_programs_alone() {
    let (read, write) = nix::unistd::pipe().unwrap();
    let (_heard, report) = nix::unistd::pipe().unwrap();
    let handed = read.as_raw_fd();
    let ours = write.as_raw_fd();
    let mut command = Command::new(env!("CARGO_BIN_EXE_coganchor"));
    command
        .args(["internal", "fence", "--relay"])
        .args(["--report", &report.as_raw_fd().to_string()])
        .args(["--input", &handed.to_string()])
        .args(["--", "sh", "-c"])
        .arg("read -r line; echo \"$line\"; exec </dev/null; echo closed; exec sleep 60")
        .stdin(Stdio::null())
        .stdout(Stdio::piped());
    // SAFETY: close is async-signal-safe.
    unsafe {
        command.pre_exec(move || {
            libc::close(ours);
            Ok(())
        });
    }
    let mut relay = command.spawn().expect("coganchor runs");
    drop((read, report));
    let mut said = BufReader::new(relay.stdout.take().unwrap()).lines();
    let mut write = std::fs::File::from(write);
    write.write_all(b"typed\n").unwrap();
    assert_eq!(said.next().unwrap().unwrap(), "typed");
    assert_eq!(said.next().unwrap().unwrap(), "closed");
    // The relay lets go of it once it started the program, which may have closed it before that.
    let mut closes = [PollFd::new(write.as_fd(), PollFlags::empty())];
    assert_eq!(poll(&mut closes, 30_000_u16), Ok(1), "it is held still");
    let refused = write.write_all(b"more").unwrap_err();
    assert_eq!(refused.kind(), std::io::ErrorKind::BrokenPipe);
    relay.kill().unwrap();
    relay.wait().unwrap();
}

/// An `--input` the relay does not hold is refused before anything runs.
#[test]
fn an_input_the_relay_does_not_hold_is_refused() {
    let (_heard, report) = nix::unistd::pipe().unwrap();
    for input in ["0", "999"] {
        let ran = Command::new(env!("CARGO_BIN_EXE_coganchor"))
            .args(["internal", "fence", "--relay"])
            .args(["--report", &report.as_raw_fd().to_string()])
            .args(["--input", input, "--", "echo", "ran"])
            .output()
            .unwrap();
        assert_eq!(ran.status.code(), Some(2), "{ran:?}");
        assert_eq!(ran.stdout, b"", "{ran:?}");
    }
}
