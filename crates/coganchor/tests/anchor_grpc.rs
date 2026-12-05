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

#[tokio::test(flavor = "multi_thread")]
async fn serves_on_standard_input_and_output() {
    let dir = tempfile::tempdir().unwrap();
    std::fs::write(dir.path().join("f"), b"hello").unwrap();
    let mut child = tokio::process::Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args([
            "anchor",
            "--stdio",
            "--token",
            "ignored-on-a-pipe",
            "--export",
        ])
        .arg(format!("/w:{}", dir.path().display()))
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .kill_on_drop(true)
        .spawn()
        .unwrap();
    let wire = tokio::io::join(child.stdout.take().unwrap(), child.stdin.take().unwrap());
    let mut wire = Some(wire);
    let channel = Endpoint::try_from("http://anchor")
        .unwrap()
        .connect_with_connector(tower::service_fn(move |_| {
            let io = wire.take();
            async move {
                io.map(TokioIo::new)
                    .ok_or_else(|| std::io::Error::other("connected once already"))
            }
        }))
        .await
        .unwrap();
    let hello = NodeClient::new(channel.clone())
        .hello(pb::HelloRequest {})
        .await
        .unwrap()
        .into_inner();
    assert_eq!(hello.pid, child.id().unwrap());
    let stat = FsClient::new(channel.clone())
        .stat(pb::PathRequest { path: path("/w/f") })
        .await
        .unwrap()
        .into_inner();
    assert_eq!(stat.size, 5);
    let (send, mut replies) = exec(channel.clone(), sh("echo hi")).await.unwrap();
    let (out, _, status) = drain(&mut replies).await;
    assert_eq!(
        (out.as_slice(), status),
        (&b"hi\n"[..], pb::exited::Status::ExitCode(0))
    );
    // The connection going ends the anchor.
    drop((send, replies, channel));
    let exited = tokio::time::timeout(Duration::from_secs(10), child.wait())
        .await
        .unwrap()
        .unwrap();
    assert!(exited.success());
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
    let hello = node.hello(pb::HelloRequest {}).await.unwrap().into_inner();
    assert_eq!(hello.pid, std::process::id());
    assert!(hello.build.starts_with("coganchor "));
    assert!(["linux", "darwin"].contains(&hello.platform.as_str()));
    assert_eq!(hello.exports.len(), 1);
    assert_eq!(hello.exports[0].r#virtual, "/w");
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
    assert_eq!((stat.kind.as_str(), stat.size), ("file", 5));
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
        (link.kind.as_str(), link.target.as_deref()),
        ("link", Some(&b"f"[..]))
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
) -> Result<(mpsc::Sender<pb::ExecRequest>, Streaming<pb::ExecReply>), Status> {
    let (send, requests) = mpsc::channel(16);
    send.send(pb::ExecRequest {
        msg: Some(pb::exec_request::Msg::Start(start)),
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

async fn ask(send: &mpsc::Sender<pb::ExecRequest>, msg: pb::exec_request::Msg) {
    send.send(pb::ExecRequest { msg: Some(msg) }).await.unwrap();
}

/// Everything a command wrote to (stdout, stderr), and how it exited.
async fn drain(replies: &mut Streaming<pb::ExecReply>) -> (Vec<u8>, Vec<u8>, pb::exited::Status) {
    let (mut out, mut err) = (Vec::new(), Vec::new());
    while let Some(reply) = replies.message().await.unwrap() {
        match reply.msg.unwrap() {
            pb::exec_reply::Msg::Output(output) if output.stream == 1 => out.extend(output.data),
            pb::exec_reply::Msg::Output(output) => err.extend(output.data),
            pb::exec_reply::Msg::Exited(exited) => {
                assert!(replies.message().await.unwrap().is_none());
                return (out, err, exited.status.unwrap());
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
    use pb::exec_request::Msg;
    ask(&send, Msg::Stdin(path("hello "))).await;
    ask(&send, Msg::Stdin(path("there"))).await;
    ask(&send, Msg::Eof(pb::Empty {})).await;
    let (out, err, status) = drain(&mut replies).await;
    assert_eq!(out, b"hello there");
    let cwd = std::fs::canonicalize(dir.path()).unwrap();
    assert_eq!(
        std::fs::canonicalize(String::from_utf8(err).unwrap().trim()).unwrap(),
        cwd
    );
    assert_eq!(status, pb::exited::Status::ExitCode(3));
}

#[tokio::test(flavor = "multi_thread")]
async fn a_signal_reaches_the_command() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("sleep 30 & echo up; wait")).await.unwrap();
    let first = replies.message().await.unwrap().unwrap();
    assert!(matches!(first.msg, Some(pb::exec_reply::Msg::Output(_))));
    ask(&send, pb::exec_request::Msg::Signal(libc::SIGTERM)).await;
    let (_, _, status) = drain(&mut replies).await;
    assert_eq!(status, pb::exited::Status::Signal(libc::SIGTERM));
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
            pb::exec_reply::Msg::Output(output) => seen.extend(output.data),
            other => panic!("exited early: {other:?}"),
        }
    }
    use pb::exec_request::Msg;
    ask(
        &send,
        Msg::Resize(pb::Winsize {
            rows: 40,
            cols: 120,
        }),
    )
    .await;
    ask(&send, Msg::Stdin(path("go\n"))).await;
    let (out, _, status) = drain(&mut replies).await;
    assert!(String::from_utf8_lossy(&out).contains("40 120"), "{out:?}");
    assert_eq!(status, pb::exited::Status::ExitCode(0));
}

#[tokio::test(flavor = "multi_thread")]
async fn the_call_going_kills_the_command() {
    let dir = tempfile::tempdir().unwrap();
    let channel = anchor(dir.path()).await;
    let (send, mut replies) = exec(channel, sh("sleep 30 & echo $$; wait")).await.unwrap();
    let mut said = Vec::new();
    while !said.ends_with(b"\n") {
        match replies.message().await.unwrap().unwrap().msg.unwrap() {
            pb::exec_reply::Msg::Output(output) => said.extend(output.data),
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
    send.send(pb::ExecRequest {
        msg: Some(pb::exec_request::Msg::Stdin(path("x"))),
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
) -> Result<(mpsc::Sender<pb::TunnelRequest>, Streaming<pb::TunnelReply>), Status> {
    let (send, requests) = mpsc::channel(16);
    send.send(pb::TunnelRequest {
        msg: Some(pb::tunnel_request::Msg::Open(pb::TunnelOpen {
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
    use pb::tunnel_request::Msg;
    for msg in [
        Msg::Data(path("ping ")),
        Msg::Data(path("pong")),
        Msg::Eof(pb::Empty {}),
    ] {
        send.send(pb::TunnelRequest { msg: Some(msg) })
            .await
            .unwrap();
    }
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
