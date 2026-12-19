//! A carrier: a pipe of bytes each way, whatever is under it.
//!
//! The controller reaches a node, and a node another, over standard streams (of this process,
//! or of a child started through ssh, `docker exec` or `srun`), a Unix socket, TCP, or a p2p
//! data channel. Each is a [`Carrier`]; what rides on it -- TLS-PSK ([`super::psk`]), NDJSON
//! lines ([`super::lines`]), HTTP/2 -- takes any of them. [`Carried`] says, beside the carrier,
//! whether whoever is at its other end is trusted as it is: a pipe this side started, or a
//! socket only this user reaches, is; TCP and p2p are not, and carry TLS-PSK first.

use std::fs::File;
use std::io;
use std::os::fd::{AsFd, FromRawFd, OwnedFd};

use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::{TcpStream, UnixStream};
use tokio::process::{ChildStdin, ChildStdout};

/// Any pipe of bytes each way that one task may own.
pub trait Carrier: AsyncRead + AsyncWrite + Unpin + Send + 'static {}

impl<T: AsyncRead + AsyncWrite + Unpin + Send + 'static> Carrier for T {}

/// A carrier, and whether the other end of it is trusted without further proof.
pub struct Carried {
    pub io: Box<dyn Carrier>,
    /// True for a pipe this side started and a Unix socket; false for TCP and p2p, which carry
    /// TLS-PSK before anything else.
    pub trusted: bool,
}

impl std::fmt::Debug for Carried {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Carried")
            .field("trusted", &self.trusted)
            .finish_non_exhaustive()
    }
}

impl Carried {
    /// Any carrier, trusted or not.
    pub fn new(io: impl Carrier, trusted: bool) -> Carried {
        Carried {
            io: Box::new(io),
            trusted,
        }
    }

    /// This process's own standard input and output, which whoever started it holds: trusted.
    ///
    /// Both are duplicated away and descriptors 0 and 1 pointed at `/dev/null`, so that a stray
    /// write from this process, or from a program it starts, cannot land among the bytes the
    /// carrier carries; descriptor 2 keeps carrying the log. The duplicates are close-on-exec,
    /// so a program started here does not hold the pipe open. Call it once.
    ///
    /// Reads go through tokio's blocking pool, as `tokio::io::stdin` does, and one waiting on
    /// an input nobody closes cannot be given up: a runtime carrying this ends with
    /// `Runtime::shutdown_background` (or `shutdown_timeout`), not by being dropped.
    pub fn stdio() -> io::Result<Carried> {
        let reading = File::from(dup_cloexec(&io::stdin())?);
        let writing = File::from(dup_cloexec(&io::stdout())?);
        let null = OwnedFd::from(File::options().read(true).write(true).open("/dev/null")?);
        nix::unistd::dup2_stdin(&null)?;
        nix::unistd::dup2_stdout(&null)?;
        Ok(Carried::new(
            tokio::io::join(
                tokio::fs::File::from_std(reading),
                tokio::fs::File::from_std(writing),
            ),
            true,
        ))
    }

    /// A child's standard output and input, the child started by this side: trusted.
    ///
    /// Shutting its writing half down closes nothing (tokio's `ChildStdin` has no shutdown);
    /// the child sees its input end once the carrier is dropped.
    pub fn child(stdout: ChildStdout, stdin: ChildStdin) -> Carried {
        Carried::new(tokio::io::join(stdout, stdin), true)
    }

    /// A Unix socket, which only who may open its path reaches: trusted.
    pub fn unix(stream: UnixStream) -> Carried {
        Carried::new(stream, true)
    }

    /// A TCP connection, which anyone may have opened: untrusted. `TCP_NODELAY`, since what
    /// crosses it is short messages answered one by one.
    pub fn tcp(stream: TcpStream) -> io::Result<Carried> {
        stream.set_nodelay(true)?;
        Ok(Carried::new(stream, false))
    }
}

fn dup_cloexec(fd: &impl AsFd) -> io::Result<OwnedFd> {
    let raw = nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_DUPFD_CLOEXEC(3))?;
    // SAFETY: `fcntl` just made this descriptor, and nothing else owns it.
    Ok(unsafe { OwnedFd::from_raw_fd(raw) })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Stdio;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    #[tokio::test]
    async fn a_child_carries_both_ways() {
        let mut child = tokio::process::Command::new("cat")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let carried = Carried::child(child.stdout.take().unwrap(), child.stdin.take().unwrap());
        assert!(carried.trusted);
        let mut io = carried.io;
        io.write_all(b"echo\n").await.unwrap();
        let mut back = [0u8; 5];
        io.read_exact(&mut back).await.unwrap();
        assert_eq!(&back, b"echo\n");
        // Shutting a child's stdin down closes nothing; dropping it is what the child sees end.
        drop(io);
        assert!(child.wait().await.unwrap().success());
    }

    #[tokio::test]
    async fn sockets_say_whether_they_are_trusted() {
        let (a, _b) = UnixStream::pair().unwrap();
        assert!(Carried::unix(a).trusted);
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let dialled = TcpStream::connect(listener.local_addr().unwrap())
            .await
            .unwrap();
        let carried = Carried::tcp(dialled).unwrap();
        assert!(!carried.trusted);
        assert!(format!("{carried:?}").contains("trusted: false"));
    }
}
