//! The anchor's `coganchor.v1` gRPC services, served on one end of an in-memory duplex and
//! called by tonic's own clients over HTTP/2 on the other.

use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use coganchor::anchor::ExportTable;
use coganchor::anchor::grpc::{self, pb};
use coganchor::fence::Able;
use hyper_util::rt::TokioIo;
use tokio::sync::mpsc;
use tokio_stream::wrappers::ReceiverStream;
use tonic::transport::{Channel, Endpoint};
use tonic::{Code, Status, Streaming};

use pb::exec_client::ExecClient;
use pb::fs_client::FsClient;
use pb::node_client::NodeClient;
use pb::tunnel_client::TunnelClient;

#[path = "common/alone.rs"]
mod alone;

/// A client channel to services over `real` exported as `/w`, on an in-memory connection.
async fn anchor(real: &Path) -> Channel {
    let exports = ExportTable::parse(&[format!("/w:{}", real.display())]).unwrap();
    let routes = grpc::services(Arc::new(exports), Able::default());
    let (ours, theirs) = tokio::io::duplex(1 << 16);
    tokio::spawn(grpc::serve_connection(theirs, routes));
    let mut ours = Some(ours);
    Endpoint::try_from("http://anchor")
        .unwrap()
        .connect_with_connector(tower::service_fn(move |_| {
            let io = ours.take();
            async move {
                io.map(TokioIo::new)
                    .ok_or_else(|| std::io::Error::other("connected once already"))
            }
        }))
        .await
        .unwrap()
}

fn errno(status: &Status) -> i32 {
    grpc::remote_error(status).errno
}

fn path(said: &str) -> Vec<u8> {
    said.as_bytes().to_vec()
}

#[tokio::test(flavor = "multi_thread")]
async fn hello_names_the_node_and_its_exports() {
    let dir = tempfile::tempdir().unwrap();
    let mut node = NodeClient::new(anchor(dir.path()).await);
    let hello = node
        .hello(pb::HelloRequest {
            protocol: "4.0.0".into(),
        })
        .await
        .unwrap()
        .into_inner();
    assert_eq!(hello.pid, i64::from(std::process::id()));
    assert!(hello.version.starts_with("coganchor "));
    assert_eq!(
        (hello.protocol.as_str(), hello.capability.as_str()),
        (coganchor::node::control::PROTOCOL, "work")
    );
    assert!(["linux", "darwin"].contains(&hello.platform.as_str()));
    assert_eq!(hello.exports.len(), 1);
    assert_eq!(hello.exports[0].r#virtual, b"/w");
    assert_eq!(hello.exports[0].bucket, "e0");
    assert!(hello.fence.is_some());
}

#[tokio::test(flavor = "multi_thread")]
async fn metadata_operations() {
    let dir = tempfile::tempdir().unwrap();
    let real = dir.path();
    std::fs::write(real.join("f"), b"hello").unwrap();
    let mut fs = FsClient::new(anchor(real).await);

    let stat = fs
        .stat(pb::PathRequest { path: path("/w/f") })
        .await
        .unwrap()
        .into_inner();
    assert_eq!((stat.kind(), stat.size), (pb::Kind::File, 5));
    assert!(stat.mtime_ns > 0);

    fs.mkdir(pb::MkdirRequest {
        path: path("/w/a/b"),
        mode: Some(0o755),
        parents: true,
    })
    .await
    .unwrap();
    assert!(real.join("a/b").is_dir());

    fs.symlink(pb::SymlinkRequest {
        target: path("f"),
        path: path("/w/l"),
    })
    .await
    .unwrap();
    let link = fs
        .readlink(pb::PathRequest { path: path("/w/l") })
        .await
        .unwrap()
        .into_inner();
    assert_eq!(link.target, b"f");
    let link = fs
        .stat(pb::PathRequest { path: path("/w/l") })
        .await
        .unwrap()
        .into_inner();
    assert_eq!(
        (link.kind(), link.target.as_slice()),
        (pb::Kind::Link, &b"f"[..])
    );

    let listed = fs
        .list_dir(pb::PathRequest { path: path("/w") })
        .await
        .unwrap()
        .into_inner();
    let mut names: Vec<_> = listed.entries.iter().map(|e| e.name.clone()).collect();
    names.sort();
    assert_eq!(names, [path("a"), path("f"), path("l")]);
    assert!(listed.mtime_ns > 0);

    fs.chmod(pb::ChmodRequest {
        path: path("/w/f"),
        mode: 0o600,
    })
    .await
    .unwrap();
    let mode = std::fs::metadata(real.join("f"))
        .unwrap()
        .permissions()
        .mode();
    assert_eq!(mode & 0o7777, 0o600);

    fs.utime(pb::UtimeRequest {
        path: path("/w/f"),
        atime_ns: None,
        mtime_ns: Some(5_000_000_123),
    })
    .await
    .unwrap();
    let info = std::fs::metadata(real.join("f")).unwrap();
    assert_eq!(
        info.mtime() * 1_000_000_000 + info.mtime_nsec(),
        5_000_000_123
    );

    fs.truncate(pb::TruncateRequest {
        path: path("/w/f"),
        size: 2,
    })
    .await
    .unwrap();
    assert_eq!(std::fs::read(real.join("f")).unwrap(), b"he");

    std::fs::write(real.join("g"), b"precious").unwrap();
    let refused = fs
        .rename(pb::RenameRequest {
            src: path("/w/f"),
            dst: path("/w/g"),
            replace: Some(false),
        })
        .await
        .unwrap_err();
    assert_eq!(refused.code(), Code::AlreadyExists);
    assert_eq!(errno(&refused), libc::EEXIST);
    assert_eq!(std::fs::read(real.join("g")).unwrap(), b"precious");
    fs.rename(pb::RenameRequest {
        src: path("/w/f"),
        dst: path("/w/g"),
        replace: None,
    })
    .await
    .unwrap();
    assert_eq!(std::fs::read(real.join("g")).unwrap(), b"he");

    fs.link(pb::LinkRequest {
        src: path("/w/g"),
        dst: path("/w/h"),
    })
    .await
    .unwrap();
    fs.unlink(pb::PathRequest { path: path("/w/h") })
        .await
        .unwrap();
    fs.rmdir(pb::PathRequest {
        path: path("/w/a/b"),
    })
    .await
    .unwrap();
    assert!(!real.join("a/b").exists());
}

#[tokio::test(flavor = "multi_thread")]
async fn errors_carry_the_errno() {
    let dir = tempfile::tempdir().unwrap();
    let mut fs = FsClient::new(anchor(dir.path()).await);
    let missing = fs
        .stat(pb::PathRequest {
            path: path("/w/nope"),
        })
        .await
        .unwrap_err();
    assert_eq!(missing.code(), Code::NotFound);
    let error = grpc::remote_error(&missing);
    assert_eq!(error.errno, libc::ENOENT);
    assert_eq!(
        error.filename.as_deref(),
        Some(dir.path().join("nope").to_str().unwrap())
    );
    let outside = fs
        .stat(pb::PathRequest { path: path("/x") })
        .await
        .unwrap_err();
    assert_eq!(errno(&outside), libc::EACCES);
    let relative = fs
        .unlink(pb::PathRequest { path: path("w") })
        .await
        .unwrap_err();
    assert_eq!(errno(&relative), libc::EINVAL);
    assert_eq!(
        relative.message(),
        "malformed unlink request: virtual paths must be absolute, got 'w'"
    );
    // Not a gRPC error the anchor sent: no errno, read as `EIO`.
    assert_eq!(errno(&Status::unavailable("gone")), libc::EIO);
}

/// Starts a command; the sender feeds the rest of the call.
async fn exec(
    channel: Channel,
    start: pb::ExecStart,
) -> Result<(mpsc::Sender<pb::ExecIn>, Streaming<pb::ExecOut>), Status> {
    let (send, requests) = mpsc::channel(16);
    send.send(pb::ExecIn {
        msg: Some(pb::exec_in::Msg::Start(start)),
    })
    .await
    .unwrap();
    let replies = ExecClient::new(channel)
        .run(ReceiverStream::new(requests))
        .await?
        .into_inner();
    Ok((send, replies))
}

fn sh(script: &str) -> pb::ExecStart {
    pb::ExecStart {
        argv: vec![path("sh"), path("-c"), path(script)],
        cwd: path("/w"),
        ..Default::default()
    }
}

async fn ask(send: &mpsc::Sender<pb::ExecIn>, msg: pb::exec_in::Msg) {
    send.send(pb::ExecIn { msg: Some(msg) }).await.unwrap();
}

/// Everything a command wrote to (stdout, stderr), and how it exited.
async fn drain(replies: &mut Streaming<pb::ExecOut>) -> (Vec<u8>, Vec<u8>, pb::exec_exited::How) {
    let (mut out, mut err) = (Vec::new(), Vec::new());
    while let Some(reply) = replies.message().await.unwrap() {
        match reply.msg.unwrap() {
            pb::exec_out::Msg::Output(output) if output.stream == 1 => out.extend(output.data),
            pb::exec_out::Msg::Output(output) => err.extend(output.data),
            pb::exec_out::Msg::Fenced(_) | pb::exec_out::Msg::Taken(_) => {}
            pb::exec_out::Msg::Exited(exited) => {
                assert!(replies.message().await.unwrap().is_none());
                return (out, err, exited.how.unwrap());
            }
        }
    }
    panic!("no exit");
}

#[tokio::test(flavor = "multi_thread")]
async fn runs_a_command_fed_its_stdin() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("cat; pwd >&2; exit 3")).await.unwrap();
    use pb::exec_in::Msg;
    ask(
        &send,
        Msg::Stdin(pb::ExecStdin {
            data: path("hello "),
            eof: false,
        }),
    )
    .await;
    ask(
        &send,
        Msg::Stdin(pb::ExecStdin {
            data: path("there"),
            eof: false,
        }),
    )
    .await;
    ask(
        &send,
        Msg::Stdin(pb::ExecStdin {
            data: Vec::new(),
            eof: true,
        }),
    )
    .await;
    let (out, err, status) = drain(&mut replies).await;
    assert_eq!(out, b"hello there");
    let cwd = std::fs::canonicalize(dir.path()).unwrap();
    assert_eq!(
        std::fs::canonicalize(String::from_utf8(err).unwrap().trim()).unwrap(),
        cwd
    );
    assert_eq!(status, pb::exec_exited::How::ExitCode(3));
}

/// `ExecTaken`: how many bytes of its standard input the command's pipe took so far.
#[tokio::test(flavor = "multi_thread")]
async fn says_how_much_of_its_stdin_the_commands_pipe_took() {
    use pb::exec_out::Msg;
    /// More than any pipe holds.
    const LOTS: usize = 2_097_152;

    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let script = "while [ ! -e go ]; do sleep .02 </dev/null; done; head -c 1000000 | wc -c; \
                  exec </dev/null; echo closed; while [ ! -e end ]; do sleep .02; done";
    let (send, mut replies) = exec(channel, sh(script)).await.unwrap();
    let feeds = |size: usize| {
        let data = vec![b'x'; size];
        ask(
            &send,
            pb::exec_in::Msg::Stdin(pb::ExecStdin { data, eof: false }),
        )
    };
    let wait = Duration::from_secs(20);
    // What the pipe holds is taken, though the program reads none of it.
    feeds(10).await;
    let first = tokio::time::timeout(wait, replies.message()).await.unwrap();
    assert_eq!(
        first.unwrap().unwrap().msg,
        Some(Msg::Taken(pb::ExecTaken { count: 10 }))
    );
    // What it has no room for is not, until the program reads, or closes its input.
    feeds(LOTS).await;
    let deadline = Instant::now() + Duration::from_millis(500);
    while let Ok(said) = tokio::time::timeout_at(deadline.into(), replies.message()).await {
        match said.unwrap().unwrap().msg {
            Some(Msg::Taken(taken)) => assert!(taken.count < LOTS as u64, "{taken:?}"),
            other => panic!("{other:?}"),
        }
    }
    std::fs::write(dir.path().join("go"), "").unwrap();
    let (mut count, mut out) = (0, Vec::new());
    while count < 10 + LOTS as u64 {
        let said = tokio::time::timeout(wait, replies.message()).await.unwrap();
        match said.unwrap().unwrap().msg {
            Some(Msg::Taken(taken)) => {
                assert!(taken.count > count, "{taken:?} after {count}");
                count = taken.count;
            }
            Some(Msg::Output(said)) => out.extend(said.data),
            other => panic!("{other:?}"),
        }
    }
    assert_eq!(count, 10 + LOTS as u64);
    std::fs::write(dir.path().join("end"), "").unwrap();
    let (rest, _, status) = drain(&mut replies).await;
    out.extend(rest);
    assert_eq!(String::from_utf8(out).unwrap().trim(), "1000000\nclosed");
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

#[tokio::test(flavor = "multi_thread")]
async fn a_signal_reaches_the_command() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("sleep 30 & echo up; wait")).await.unwrap();
    let first = replies.message().await.unwrap().unwrap();
    assert!(matches!(first.msg, Some(pb::exec_out::Msg::Output(_))));
    ask(
        &send,
        pb::exec_in::Msg::Signal(pb::ExecSignal { sig: libc::SIGTERM }),
    )
    .await;
    let (_, _, status) = drain(&mut replies).await;
    assert_eq!(status, pb::exec_exited::How::Signal(libc::SIGTERM));
}

#[tokio::test(flavor = "multi_thread")]
async fn resizes_the_terminal() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let start = pb::ExecStart {
        tty: true,
        winsize: Some(pb::Winsize { rows: 24, cols: 80 }),
        ..sh("stty size; read line; stty size")
    };
    let (send, mut replies) = exec(channel, start).await.unwrap();
    let mut seen = Vec::new();
    while !String::from_utf8_lossy(&seen).contains("24 80") {
        match replies.message().await.unwrap().unwrap().msg.unwrap() {
            pb::exec_out::Msg::Output(output) => seen.extend(output.data),
            other => panic!("exited early: {other:?}"),
        }
    }
    use pb::exec_in::Msg;
    ask(
        &send,
        Msg::Resize(pb::Winsize {
            rows: 40,
            cols: 120,
        }),
    )
    .await;
    ask(
        &send,
        Msg::Stdin(pb::ExecStdin {
            data: path("go\n"),
            eof: false,
        }),
    )
    .await;
    let (out, _, status) = drain(&mut replies).await;
    assert!(String::from_utf8_lossy(&out).contains("40 120"), "{out:?}");
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

/// Says that nobody reads the command's output `stream` any more.
async fn unread(send: &mpsc::Sender<pb::ExecIn>, stream: u32) {
    ask(send, pb::exec_in::Msg::Unread(pb::ExecUnread { stream })).await;
}

/// What a command wrote to its standard output until it said `said` there.
async fn until_said(replies: &mut Streaming<pb::ExecOut>, said: &str) -> String {
    let mut seen = Vec::new();
    while !String::from_utf8_lossy(&seen).ends_with(said) {
        let reply = tokio::time::timeout(Duration::from_secs(20), replies.message());
        match reply.await.unwrap().unwrap().unwrap().msg.unwrap() {
            pb::exec_out::Msg::Output(output) if output.stream == 1 => seen.extend(output.data),
            pb::exec_out::Msg::Output(_) | pb::exec_out::Msg::Taken(_) => {}
            other => panic!("before {said:?}: {other:?}"),
        }
    }
    String::from_utf8(seen).unwrap()
}

/// Whether the process `pid` has ended: one nobody has reaped yet has too.
fn ended(pid: &str) -> bool {
    let said = std::process::Command::new("ps")
        .args(["-o", "stat=", "-p", pid])
        .output()
        .unwrap();
    let said = String::from_utf8(said.stdout).unwrap();
    said.trim().is_empty() || said.trim().starts_with('Z')
}

/// `ExecUnread`: a command that writes where nobody reads any more gets SIGPIPE, held or not,
/// while what it sent before is read.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_writing_where_nobody_reads_gets_sigpipe_held_or_not() {
    use pb::exec_in::Msg;
    for held in [false, true] {
        let dir = tempfile::tempdir().unwrap();
        let channel = anchor(dir.path()).await;
        let (send, mut replies) = exec(channel, sh("echo $$; read go; exec yes"))
            .await
            .unwrap();
        let said = until_said(&mut replies, "\n").await;
        let pid = said.trim().to_owned();
        let read = tokio::spawn(async move { drain(&mut replies).await });
        ask(&send, Msg::Hold(pb::ExecHold { held })).await;
        let go = pb::ExecStdin {
            data: path("go\n"),
            eof: false,
        };
        ask(&send, Msg::Stdin(go)).await;
        unread(&send, 1).await;
        let deadline = Instant::now() + Duration::from_secs(20);
        while !ended(&pid) {
            assert!(Instant::now() < deadline, "held {held}: yes writes on");
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        // A held command's other output is read once it is let go of.
        ask(&send, Msg::Hold(pb::ExecHold { held: false })).await;
        let (_, _, status) = read.await.unwrap();
        assert_eq!(status, pb::exec_exited::How::Signal(libc::SIGPIPE));
    }
}

/// Once nobody reads its standard output, nothing more of it is sent, its standard error is read
/// on, and a command that ignores SIGPIPE gets EPIPE. An `unread` of another stream is ignored:
/// standard input and output are read on after it.
#[tokio::test(flavor = "multi_thread")]
async fn standard_error_is_read_on_once_nobody_reads_standard_output() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    // Written again until it fails: a program started meanwhile in this process holds a copy of
    // the pipe's reader until it has started.
    let script = "trap '' PIPE; echo up; read go; echo \"$go\"; read again; \
                  while echo more; do sleep .1; done; echo failed >&2";
    let (send, mut replies) = exec(channel, sh(script)).await.unwrap();
    until_said(&mut replies, "up\n").await;
    for stream in [0, 3] {
        unread(&send, stream).await;
    }
    let line = |text: &str| pb::ExecStdin {
        data: path(text),
        eof: false,
    };
    ask(&send, pb::exec_in::Msg::Stdin(line("go\n"))).await;
    until_said(&mut replies, "go\n").await;
    unread(&send, 1).await;
    ask(&send, pb::exec_in::Msg::Stdin(line("again\n"))).await;
    let (out, err, status) = drain(&mut replies).await;
    assert_eq!(out, b"");
    assert!(
        err.ends_with(b"failed\n"),
        "{}",
        String::from_utf8_lossy(&err)
    );
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

/// Once nobody reads either of its outputs, a command still reads all of its standard input, up
/// to the end the client gives it.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_nobody_reads_reads_all_of_its_input() {
    const PIECE: usize = 1 << 16;
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("echo ready; cat > out.txt"))
        .await
        .unwrap();
    until_said(&mut replies, "ready\n").await;
    unread(&send, 1).await;
    unread(&send, 2).await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    for _ in 0..16 {
        let data = vec![b'x'; PIECE];
        ask(
            &send,
            pb::exec_in::Msg::Stdin(pb::ExecStdin { data, eof: false }),
        )
        .await;
    }
    let end = pb::ExecStdin {
        data: Vec::new(),
        eof: true,
    };
    ask(&send, pb::exec_in::Msg::Stdin(end)).await;
    let (out, _, status) = drain(&mut replies).await;
    assert_eq!(out, b"");
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
    let got = std::fs::metadata(dir.path().join("out.txt")).unwrap().len();
    assert_eq!(got, 16 * PIECE as u64);
}

/// An `unread` reaches what the command started, for as long as `exited` is not sent: once the
/// command itself has exited, a process it left writing to its standard output gets SIGPIPE, and
/// the call ends.
#[tokio::test(flavor = "multi_thread")]
async fn an_unread_reaches_what_an_exited_command_left_writing() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let script = "echo $$ > pid; (while :; do echo tick; sleep .1; done) & exit 0";
    let (send, mut replies) = exec(channel, sh(script)).await.unwrap();
    until_said(&mut replies, "tick\n").await;
    let pid = std::fs::read_to_string(dir.path().join("pid")).unwrap();
    let deadline = Instant::now() + Duration::from_secs(20);
    while !ended(pid.trim()) {
        assert!(Instant::now() < deadline, "the command runs on");
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    unread(&send, 1).await;
    let read = tokio::time::timeout(Duration::from_secs(20), drain(&mut replies));
    let (_, _, status) = read.await.expect("what the command left writes on");
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

/// An `unread` once `exited` was sent changes nothing: the call ends as it would have.
#[tokio::test(flavor = "multi_thread")]
async fn an_unread_after_exited_changes_nothing() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("echo one")).await.unwrap();
    let mut out = Vec::new();
    let status = loop {
        match replies.message().await.unwrap().unwrap().msg.unwrap() {
            pb::exec_out::Msg::Output(output) => out.extend(output.data),
            pb::exec_out::Msg::Exited(exited) => break exited.how.unwrap(),
            pb::exec_out::Msg::Fenced(_) | pb::exec_out::Msg::Taken(_) => {}
        }
    };
    // The call may be over by the time it is sent: nothing is to come of it either way.
    let unread = pb::exec_in::Msg::Unread(pb::ExecUnread { stream: 1 });
    let _ = send.send(pb::ExecIn { msg: Some(unread) }).await;
    assert!(replies.message().await.unwrap().is_none());
    assert_eq!(out, b"one\n");
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

/// Under `tty`, `unread` is ignored: the command's terminal is read on.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_read_on_after_an_unread() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let start = pb::ExecStart {
        tty: true,
        ..sh("stty -echo; echo up; read go; echo more")
    };
    let (send, mut replies) = exec(channel, start).await.unwrap();
    until_said(&mut replies, "up\r\n").await;
    unread(&send, 1).await;
    let go = pb::ExecStdin {
        data: path("go\n"),
        eof: false,
    };
    ask(&send, pb::exec_in::Msg::Stdin(go)).await;
    let (out, _, status) = drain(&mut replies).await;
    assert!(
        out.ends_with(b"more\r\n"),
        "{}",
        String::from_utf8_lossy(&out)
    );
    assert_eq!(status, pb::exec_exited::How::ExitCode(0));
}

#[tokio::test(flavor = "multi_thread")]
async fn the_call_going_kills_the_command() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("sleep 30 & echo $$; wait")).await.unwrap();
    let mut said = Vec::new();
    while !said.ends_with(b"\n") {
        match replies.message().await.unwrap().unwrap().msg.unwrap() {
            pb::exec_out::Msg::Output(output) => said.extend(output.data),
            other => panic!("exited early: {other:?}"),
        }
    }
    let pid: libc::pid_t = String::from_utf8(said).unwrap().trim().parse().unwrap();
    drop(replies);
    drop(send);
    let deadline = Instant::now() + Duration::from_secs(10);
    // SAFETY: kill with signal 0 only asks whether the process is there.
    while unsafe { libc::kill(pid, 0) } == 0 {
        assert!(Instant::now() < deadline, "{pid} still runs");
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_command_that_cannot_start_is_its_errno() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let start = pb::ExecStart {
        argv: vec![path("/no/such/program-hmz")],
        cwd: path("/w"),
        ..Default::default()
    };
    let missing = exec(channel.clone(), start).await.unwrap_err();
    assert_eq!(errno(&missing), libc::ENOENT);

    let (send, requests) = mpsc::channel(1);
    send.send(pb::ExecIn {
        msg: Some(pb::exec_in::Msg::Stdin(pb::ExecStdin {
            data: path("x"),
            eof: false,
        })),
    })
    .await
    .unwrap();
    let unstarted = ExecClient::new(channel.clone())
        .run(ReceiverStream::new(requests))
        .await
        .unwrap_err();
    assert_eq!(errno(&unstarted), libc::EINVAL);

    let fence = pb::ExecStart {
        fence: "{not json".into(),
        ..sh("true")
    };
    assert_eq!(
        errno(&exec(channel, fence).await.unwrap_err()),
        libc::EINVAL
    );
}

/// Held by each test binding a port: a port one test lets go of could otherwise be the next
/// another binds, and its listener then accept a connection meant to be refused.
static PORTS: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

async fn tunnel(
    channel: Channel,
    port: u16,
) -> Result<(mpsc::Sender<pb::TunnelIn>, Streaming<pb::TunnelOut>), Status> {
    let (send, requests) = mpsc::channel(16);
    send.send(pb::TunnelIn {
        msg: Some(pb::tunnel_in::Msg::Open(pb::TunnelOpen {
            host: "127.0.0.1".into(),
            port: port.into(),
        })),
    })
    .await
    .unwrap();
    let replies = TunnelClient::new(channel)
        .open(ReceiverStream::new(requests))
        .await?
        .into_inner();
    Ok((send, replies))
}

#[tokio::test(flavor = "multi_thread")]
async fn tunnels_to_a_local_echo_server() {
    use std::io::{Read, Write};
    let _ports = PORTS.lock().await;
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let echo = std::thread::spawn(move || {
        let (mut peer, _) = listener.accept().unwrap();
        let mut said = Vec::new();
        peer.read_to_end(&mut said).unwrap();
        peer.write_all(&said).unwrap();
    });
    let dir = tempfile::tempdir().unwrap();
    let (send, mut replies) = tunnel(anchor(dir.path()).await, port).await.unwrap();
    use pb::tunnel_in::Msg;
    for msg in [Msg::Data(path("ping ")), Msg::Data(path("pong"))] {
        send.send(pb::TunnelIn { msg: Some(msg) }).await.unwrap();
    }
    // The end of the client's stream shuts the connection's writing half.
    drop(send);
    let mut back = Vec::new();
    while let Some(reply) = replies.message().await.unwrap() {
        back.extend(reply.data);
    }
    assert_eq!(back, b"ping pong");
    echo.join().unwrap();
}

#[tokio::test(flavor = "multi_thread")]
async fn a_refused_tunnel_is_its_errno() {
    let _ports = PORTS.lock().await;
    let port = {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.local_addr().unwrap().port()
    };
    let dir = tempfile::tempdir().unwrap();
    let (_send, mut replies) = tunnel(anchor(dir.path()).await, port).await.unwrap();
    let refused = replies.message().await.unwrap_err();
    assert_eq!(errno(&refused), libc::ECONNREFUSED);
}
