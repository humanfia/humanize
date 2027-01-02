//! The cog's client, against a fake anchor serving `coganchor.v1` gRPC and S3 (s3s) on one
//! HTTP/2 connection over an in-memory pipe, run on a runtime of its own.

use std::collections::HashMap;
use std::convert::Infallible;
use std::sync::mpsc::Receiver;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use bytes::Bytes;
use coganchor::client::{Edge, Event, Exchange, RemoteClient};
use coganchor::meta;
use coganchor::pb;
use coganchor::proto::{Meta, Op, Stream};
use hyper::server::conn::http2;
use hyper_util::rt::{TokioExecutor, TokioIo};
use s3s::dto::{self, ETag, StreamingBlob};
use s3s::{S3, S3Request, S3Response, S3Result, s3_error};
use serde_json::{Value, json};
use tokio_stream::StreamExt;
use tokio_stream::wrappers::ReceiverStream;
use tonic::{Request, Response, Status, Streaming};

#[path = "common/alone.rs"]
mod alone;

/// A gRPC failure as an anchor spells one: the OS description, `x-errno`, `x-filename`.
fn os_error(errno: i32, path: &str) -> Status {
    let mut status = Status::unknown(std::io::Error::from_raw_os_error(errno).to_string());
    status
        .metadata_mut()
        .insert("x-errno", errno.to_string().parse().unwrap());
    status.metadata_mut().insert_bin(
        "x-filename-bin",
        tonic::metadata::MetadataValue::from_bytes(path.as_bytes()),
    );
    status
}

/// What the fake anchor was asked, for the tests to look at.
#[derive(Default)]
struct Seen {
    calls: Vec<String>,
    objects: HashMap<(String, String), (Vec<u8>, String)>,
    uploads: HashMap<String, Vec<(i32, Vec<u8>)>>,
    parts: usize,
    /// Whether it is a node of protocol 3.9.0, which refuses a client of another major version.
    older: bool,
    /// The protocol it answers with, where not this build's.
    protocol: Option<String>,
}

#[derive(Clone, Default)]
struct Fake(Arc<Mutex<Seen>>);

impl Fake {
    fn saw(&self, call: String) {
        self.0.lock().unwrap().calls.push(call);
    }
}

#[tonic::async_trait]
impl pb::node_server::Node for Fake {
    async fn hello(
        &self,
        request: Request<pb::HelloRequest>,
    ) -> Result<Response<pb::HelloReply>, Status> {
        let theirs = request.into_inner().protocol;
        if self.0.lock().unwrap().older && !theirs.starts_with("3.") {
            return Err(Status::failed_precondition(format!(
                "the target speaks protocol 3.9.0, this Humanize speaks {theirs}"
            )));
        }
        let protocol = self.0.lock().unwrap().protocol.clone();
        Ok(Response::new(pb::HelloReply {
            version: "coganchor 0.0.0".into(),
            protocol: protocol.unwrap_or_else(|| coganchor::node::control::PROTOCOL.into()),
            hostname: "far".into(),
            platform: "linux".into(),
            pid: 7,
            capability: "work".into(),
            exe: "/far/coganchor".into(),
            exports: vec![
                pb::Export {
                    r#virtual: b"/w/deep".to_vec(),
                    real: b"/r/deep".to_vec(),
                    bucket: "e0".into(),
                },
                pb::Export {
                    r#virtual: b"/w".to_vec(),
                    real: b"/r".to_vec(),
                    bucket: "e1".into(),
                },
                // Matched as `/tmp`, so listed after `/tmp/a`, though spelled longer.
                pb::Export {
                    r#virtual: b"/tmp/a".to_vec(),
                    real: b"/r/a".to_vec(),
                    bucket: "e2".into(),
                },
                pb::Export {
                    r#virtual: b"/private/tmp".to_vec(),
                    real: b"/r/tmp".to_vec(),
                    bucket: "e3".into(),
                },
            ],
            fence: Some(pb::FenceAbility {
                fs: true,
                net: false,
            }),
        }))
    }
}

type Done = Result<Response<pb::Empty>, Status>;

fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

#[tonic::async_trait]
impl pb::fs_server::Fs for Fake {
    async fn stat(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::StatReply>, Status> {
        let path = text(&request.into_inner().path);
        if path == "/w/missing" {
            // Darwin's EAGAIN, verbatim whatever this machine calls 35.
            return Err(os_error(35, &path));
        }
        Ok(Response::new(pb::StatReply {
            kind: pb::Kind::Link as i32,
            mode: 0o120777,
            size: 3,
            mtime_ns: 5,
            target: b"x".to_vec(),
        }))
    }
    async fn list_dir(
        &self,
        _request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::ListDirReply>, Status> {
        Ok(Response::new(pb::ListDirReply {
            entries: vec![pb::Entry {
                name: b"f".to_vec(),
                stat: Some(pb::StatReply {
                    kind: pb::Kind::File as i32,
                    mode: 0o100644,
                    size: 2,
                    mtime_ns: 9,
                    target: Vec::new(),
                }),
            }],
            mode: 0o40755,
            mtime_ns: 11,
        }))
    }
    async fn mkdir(&self, request: Request<pb::MkdirRequest>) -> Done {
        let said = request.into_inner();
        self.saw(format!(
            "mkdir {} {:?} {}",
            text(&said.path),
            said.mode,
            said.parents
        ));
        Ok(Response::new(pb::Empty {}))
    }
    async fn rmdir(&self, _request: Request<pb::PathRequest>) -> Done {
        Ok(Response::new(pb::Empty {}))
    }
    async fn unlink(&self, _request: Request<pb::PathRequest>) -> Done {
        Ok(Response::new(pb::Empty {}))
    }
    async fn rename(&self, request: Request<pb::RenameRequest>) -> Done {
        let said = request.into_inner();
        self.saw(format!(
            "rename {} {} {:?}",
            text(&said.src),
            text(&said.dst),
            said.replace
        ));
        Ok(Response::new(pb::Empty {}))
    }
    async fn symlink(&self, _request: Request<pb::SymlinkRequest>) -> Done {
        Ok(Response::new(pb::Empty {}))
    }
    async fn link(&self, _request: Request<pb::LinkRequest>) -> Done {
        Ok(Response::new(pb::Empty {}))
    }
    async fn readlink(
        &self,
        _request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::ReadlinkReply>, Status> {
        Ok(Response::new(pb::ReadlinkReply {
            target: b"t".to_vec(),
        }))
    }
    async fn chmod(&self, request: Request<pb::ChmodRequest>) -> Done {
        self.saw(format!("chmod {:o}", request.into_inner().mode));
        Ok(Response::new(pb::Empty {}))
    }
    async fn truncate(&self, request: Request<pb::TruncateRequest>) -> Done {
        // A target that never answers this one.
        if request.into_inner().path == b"/w/slow" {
            tokio::time::sleep(Duration::from_secs(60)).await;
        }
        Ok(Response::new(pb::Empty {}))
    }
    async fn utime(&self, request: Request<pb::UtimeRequest>) -> Done {
        let said = request.into_inner();
        self.saw(format!("utime {:?} {:?}", said.atime_ns, said.mtime_ns));
        Ok(Response::new(pb::Empty {}))
    }
}

type Outputs = ReceiverStream<Result<pb::ExecOut, Status>>;
type Tunnelled = ReceiverStream<Result<pb::TunnelOut, Status>>;

fn output(stream: u32, data: Vec<u8>) -> Result<pb::ExecOut, Status> {
    Ok(pb::ExecOut {
        msg: Some(pb::exec_out::Msg::Output(pb::ExecOutput { stream, data })),
    })
}

fn exited(how: pb::exec_exited::How) -> Result<pb::ExecOut, Status> {
    Ok(pb::ExecOut {
        msg: Some(pb::exec_out::Msg::Exited(pb::ExecExited { how: Some(how) })),
    })
}

/// A command that upper-cases its stdin to stdout, says its argv on stderr, exits 0 at the end
/// of its stdin and by the signal it is sent; `/no/such` is `ENOENT`.
#[tonic::async_trait]
impl pb::exec_server::Exec for Fake {
    type RunStream = Outputs;

    async fn run(
        &self,
        request: Request<Streaming<pb::ExecIn>>,
    ) -> Result<Response<Outputs>, Status> {
        let mut input = request.into_inner();
        let Some(pb::ExecIn {
            msg: Some(pb::exec_in::Msg::Start(start)),
        }) = input.message().await?
        else {
            return Err(Status::invalid_argument("start first"));
        };
        if start.argv[0] == b"/no/such" {
            return Err(os_error(libc::ENOENT, "/no/such"));
        }
        let (tx, rx) = tokio::sync::mpsc::channel(16);
        tokio::spawn(async move {
            let mut count = 0;
            let said: Vec<String> = start.argv.iter().map(|word| text(word)).collect();
            let _ = tx.send(output(2, said.join(" ").into_bytes())).await;
            while let Ok(Some(said)) = input.message().await {
                let ending = match said.msg {
                    Some(pb::exec_in::Msg::Stdin(stdin)) => {
                        if !stdin.data.is_empty() {
                            count += stdin.data.len() as u64;
                            let taken = pb::exec_out::Msg::Taken(pb::ExecTaken { count });
                            let _ = tx.send(Ok(pb::ExecOut { msg: Some(taken) })).await;
                            let _ = tx.send(output(1, stdin.data.to_ascii_uppercase())).await;
                        }
                        stdin.eof.then_some(pb::exec_exited::How::ExitCode(0))
                    }
                    Some(pb::exec_in::Msg::Signal(signal)) => {
                        Some(pb::exec_exited::How::Signal(signal.sig))
                    }
                    // Said on standard error, for the tests to see that it came.
                    Some(pb::exec_in::Msg::Unread(unread)) => {
                        let said = format!(" unread {}", unread.stream);
                        let _ = tx.send(output(2, said.into_bytes())).await;
                        None
                    }
                    _ => None,
                };
                if let Some(how) = ending {
                    let _ = tx.send(exited(how)).await;
                    return;
                }
            }
        });
        Ok(Response::new(ReceiverStream::new(rx)))
    }
}

/// A tunnel that echoes, ending its side when the client ends its own.
#[tonic::async_trait]
impl pb::tunnel_server::Tunnel for Fake {
    type OpenStream = Tunnelled;

    async fn open(
        &self,
        request: Request<Streaming<pb::TunnelIn>>,
    ) -> Result<Response<Tunnelled>, Status> {
        let mut input = request.into_inner();
        match input.message().await? {
            Some(pb::TunnelIn {
                msg: Some(pb::tunnel_in::Msg::Open(to)),
            }) if to.port == 1 => return Err(os_error(libc::ECONNREFUSED, "")),
            Some(pb::TunnelIn {
                msg: Some(pb::tunnel_in::Msg::Open(_)),
            }) => {}
            _ => return Err(Status::invalid_argument("open first")),
        }
        let (tx, rx) = tokio::sync::mpsc::channel(16);
        tokio::spawn(async move {
            while let Ok(Some(said)) = input.message().await {
                if let Some(pb::tunnel_in::Msg::Data(data)) = said.msg {
                    let _ = tx.send(Ok(pb::TunnelOut { data })).await;
                }
            }
            // The client's stream ended: so does this side's, the call with it.
        });
        Ok(Response::new(ReceiverStream::new(rx)))
    }
}

async fn collected(body: Option<StreamingBlob>) -> Vec<u8> {
    let mut data = Vec::new();
    if let Some(mut body) = body {
        while let Some(piece) = body.next().await {
            data.extend_from_slice(&piece.unwrap());
        }
    }
    data
}

fn metadata(mode: &str) -> dto::Metadata {
    let mut said = dto::Metadata::new();
    said.insert("mode".into(), mode.into());
    said.insert("mtime-ns".into(), "42".into());
    said
}

/// An object store in memory; a missing key is `NoSuchKey` with the anchor's `x-errno`.
#[async_trait::async_trait]
impl S3 for Fake {
    async fn get_object(
        &self,
        req: S3Request<dto::GetObjectInput>,
    ) -> S3Result<S3Response<dto::GetObjectOutput>> {
        let key = (req.input.bucket.clone(), req.input.key.clone());
        let Some((data, mode)) = self.0.lock().unwrap().objects.get(&key).cloned() else {
            let mut error = s3_error!(NoSuchKey, "No such file or directory");
            let mut headers = http::HeaderMap::new();
            headers.insert("x-errno", "2".parse().unwrap());
            error.set_headers(headers);
            return Err(error);
        };
        Ok(S3Response::new(dto::GetObjectOutput {
            content_length: Some(data.len() as i64),
            metadata: Some(metadata(&mode)),
            body: Some(StreamingBlob::from(Bytes::from(data))),
            ..Default::default()
        }))
    }

    async fn head_object(
        &self,
        req: S3Request<dto::HeadObjectInput>,
    ) -> S3Result<S3Response<dto::HeadObjectOutput>> {
        let key = (req.input.bucket.clone(), req.input.key.clone());
        let Some((data, mode)) = self.0.lock().unwrap().objects.get(&key).cloned() else {
            return Err(s3_error!(NoSuchKey));
        };
        Ok(S3Response::new(dto::HeadObjectOutput {
            content_length: Some(data.len() as i64),
            metadata: Some(metadata(&mode)),
            ..Default::default()
        }))
    }

    async fn put_object(
        &self,
        req: S3Request<dto::PutObjectInput>,
    ) -> S3Result<S3Response<dto::PutObjectOutput>> {
        let input = req.input;
        let mode = input
            .metadata
            .and_then(|m| m.get("mode").cloned())
            .unwrap_or_else(|| "33188".into());
        let data = collected(input.body).await;
        let mut seen = self.0.lock().unwrap();
        seen.calls
            .push(format!("put {}/{}", input.bucket, input.key));
        seen.objects.insert((input.bucket, input.key), (data, mode));
        Ok(S3Response::new(dto::PutObjectOutput::default()))
    }

    async fn create_multipart_upload(
        &self,
        req: S3Request<dto::CreateMultipartUploadInput>,
    ) -> S3Result<S3Response<dto::CreateMultipartUploadOutput>> {
        let input = req.input;
        let mode = input
            .metadata
            .and_then(|m| m.get("mode").cloned())
            .unwrap_or_else(|| "33188".into());
        let mut seen = self.0.lock().unwrap();
        let id = format!("u{}", seen.uploads.len());
        seen.uploads.insert(id.clone(), Vec::new());
        seen.calls
            .push(format!("create {}/{} {mode}", input.bucket, input.key));
        Ok(S3Response::new(dto::CreateMultipartUploadOutput {
            bucket: Some(input.bucket),
            key: Some(input.key),
            upload_id: Some(id),
            ..Default::default()
        }))
    }

    async fn upload_part(
        &self,
        req: S3Request<dto::UploadPartInput>,
    ) -> S3Result<S3Response<dto::UploadPartOutput>> {
        let input = req.input;
        let data = collected(input.body).await;
        let mut seen = self.0.lock().unwrap();
        seen.parts += 1;
        let Some(parts) = seen.uploads.get_mut(&input.upload_id) else {
            return Err(s3_error!(NoSuchUpload));
        };
        parts.push((input.part_number, data));
        Ok(S3Response::new(dto::UploadPartOutput {
            e_tag: Some(ETag::Strong(format!("p{}", input.part_number))),
            ..Default::default()
        }))
    }

    async fn complete_multipart_upload(
        &self,
        req: S3Request<dto::CompleteMultipartUploadInput>,
    ) -> S3Result<S3Response<dto::CompleteMultipartUploadOutput>> {
        let input = req.input;
        let mut seen = self.0.lock().unwrap();
        let Some(mut parts) = seen.uploads.remove(&input.upload_id) else {
            return Err(s3_error!(NoSuchUpload));
        };
        let listed = input
            .multipart_upload
            .and_then(|m| m.parts)
            .unwrap_or_default();
        assert_eq!(listed.len(), parts.len());
        parts.sort_by_key(|(number, _)| *number);
        let data = parts.into_iter().flat_map(|(_, data)| data).collect();
        let mode = seen
            .calls
            .iter()
            .rev()
            .find_map(|call| call.strip_prefix("create "))
            .and_then(|said| said.split(' ').nth(1))
            .unwrap_or_default()
            .to_owned();
        seen.objects.insert((input.bucket, input.key), (data, mode));
        Ok(S3Response::new(
            dto::CompleteMultipartUploadOutput::default(),
        ))
    }
}

/// A client of the fake anchor; its runtime lives on a thread of its own as long as the test.
fn fake() -> (RemoteClient, Fake) {
    let fake = Fake::default();
    let (ours, theirs) = tokio::io::duplex(1 << 20);
    let serving = fake.clone();
    std::thread::spawn(move || {
        let runtime = tokio::runtime::Runtime::new().unwrap();
        runtime.block_on(serve(serving, theirs));
    });
    let client = RemoteClient::with_timeout(move || Ok(ours), Duration::from_secs(10));
    (client, fake)
}

/// Any bucket name an anchor numbers its exports with.
struct Buckets;

impl s3s::validation::NameValidation for Buckets {
    fn validate_bucket_name(&self, name: &str) -> bool {
        !name.is_empty()
    }
}

/// Serves one connection, `application/grpc` to tonic and the rest to s3s.
async fn serve(fake: Fake, carrier: tokio::io::DuplexStream) {
    let grpc = tonic::service::Routes::new(pb::node_server::NodeServer::new(fake.clone()))
        .add_service(pb::fs_server::FsServer::new(fake.clone()))
        .add_service(pb::exec_server::ExecServer::new(fake.clone()))
        .add_service(pb::tunnel_server::TunnelServer::new(fake.clone()));
    // `e0` is shorter than AWS lets a bucket be named.
    let mut s3 = s3s::service::S3ServiceBuilder::new(fake);
    s3.set_validation(Buckets);
    let s3 = s3.build();
    let service =
        hyper::service::service_fn(move |request: http::Request<hyper::body::Incoming>| {
            let (mut grpc, s3) = (grpc.clone(), s3.clone());
            async move {
                let is_grpc = request
                    .headers()
                    .get(http::header::CONTENT_TYPE)
                    .is_some_and(|said| said.as_bytes().starts_with(b"application/grpc"));
                let answer = if is_grpc {
                    let request = request.map(tonic::body::Body::new);
                    tower_service::Service::call(&mut grpc, request)
                        .await
                        .unwrap()
                } else {
                    hyper::service::Service::call(&s3, request)
                        .await
                        .unwrap()
                        .map(tonic::body::Body::new)
                };
                Ok::<_, Infallible>(answer)
            }
        });
    let _ = http2::Builder::new(TokioExecutor::new())
        .serve_connection(TokioIo::new(carrier), service)
        .await;
}

fn drain(events: &Receiver<Event>) -> (Vec<u8>, Vec<u8>, Option<Meta>, bool) {
    let (mut out, mut err, mut ended) = (Vec::new(), Vec::new(), false);
    loop {
        match events.recv_timeout(Duration::from_secs(10)).unwrap() {
            Event::Chunk(Stream::Stderr, data) => err.extend(data),
            Event::Chunk(_, data) => out.extend(data),
            Event::End(_) => ended = true,
            Event::Fenced(_) => {}
            Event::Done(done) => return (out, err, done.ok(), ended),
        }
    }
}

#[test]
fn hello_is_spelled_as_the_session_wire_spelled_it() {
    let (client, _) = fake();
    let hello = client.start().unwrap();
    assert_eq!(hello["platform"], "linux");
    assert_eq!(hello["fence"], json!({"fs": true, "net": false}));
    assert_eq!(hello["exports"][1], json!({"virtual": "/w", "real": "/r"}));
    assert_eq!(client.info(), hello);
    // A second start is the first's answer.
    assert_eq!(client.start().unwrap(), hello);
}

#[test]
fn nothing_runs_before_the_start() {
    let (client, _) = fake();
    let early = client.call(Op::Stat, meta! {"path" => "/w"}).unwrap_err();
    assert_eq!(early.errno, libc::ENOTCONN);
}

#[test]
fn metadata_calls_and_the_targets_errno() {
    let (client, fake) = fake();
    client.start().unwrap();
    let stat = client.call(Op::Stat, meta! {"path" => "/w/l"}).unwrap();
    assert_eq!(
        stat,
        meta! {"kind" => "link", "mode" => 0o120777, "size" => 3, "mtime_ns" => 5, "target" => "x"}
    );
    let listed = client.call(Op::Listdir, meta! {"path" => "/w"}).unwrap();
    assert_eq!(listed["entries"][0]["name"], "f");
    assert_eq!(listed["mode"], 0o40755);
    // The errno is the target's own number, whatever it means here.
    let missing = client
        .call(Op::Stat, meta! {"path" => "/w/missing"})
        .unwrap_err();
    assert_eq!(missing.errno, 35);
    assert_eq!(missing.filename.as_deref(), Some("/w/missing"));
    client
        .call(Op::Mkdir, meta! {"path" => "/w/d", "parents" => true})
        .unwrap();
    client
        .call(
            Op::Rename,
            meta! {"src" => "/w/a", "dst" => "/w/b", "replace" => false},
        )
        .unwrap();
    client
        .call(Op::Rename, meta! {"src" => "/w/a", "dst" => "/w/b"})
        .unwrap();
    client
        .call(Op::Chmod, meta! {"path" => "/w/a", "mode" => 0o104755})
        .unwrap();
    client
        .call(
            Op::Utime,
            meta! {"path" => "/w/a", "atime_ns" => Value::Null, "mtime_ns" => 3},
        )
        .unwrap();
    assert_eq!(
        client.call(Op::Readlink, meta! {"path" => "/w/s"}).unwrap()["target"],
        "t"
    );
    let malformed = client
        .call(Op::Truncate, meta! {"path" => "/w/a"})
        .unwrap_err();
    assert_eq!(malformed.errno, libc::EINVAL);
    assert_eq!(
        fake.0.lock().unwrap().calls,
        [
            "mkdir /w/d None true",
            "rename /w/a /w/b Some(false)",
            "rename /w/a /w/b None",
            "chmod 4755",
            "utime None Some(3)",
        ]
    );
}

#[test]
fn files_go_by_s3_into_the_deepest_export() {
    let (client, fake) = fake();
    client.start().unwrap();
    let wrote = client
        .write_file("/w/deep/a/f", b"hi", Some(0o100600))
        .unwrap();
    assert_eq!(
        wrote,
        meta! {"kind" => "file", "mode" => 0o100600, "mtime_ns" => 42, "size" => 2}
    );
    assert_eq!(fake.0.lock().unwrap().calls, ["put e0/a/f"]);
    let (data, said) = client.read_file("/w/deep/a/f").unwrap();
    assert_eq!(data, b"hi");
    assert_eq!(said["size"], 2);
    assert_eq!(said["mode"], 0o100600);
    client.write_file("/w/g", b"", None).unwrap();
    // The export holding a path is the first in `Hello`'s order, as the anchor takes it.
    client.write_file("/tmp/a/key", b"", None).unwrap();
    for (bucket, key) in [("e1", "g"), ("e2", "key")] {
        let objects = &fake.0.lock().unwrap().objects;
        assert!(
            objects.contains_key(&(bucket.into(), key.into())),
            "{bucket}"
        );
    }
    // The anchor's errno, carried in `x-errno`.
    let missing = client.read_file("/w/nope").unwrap_err();
    assert_eq!(missing.errno, libc::ENOENT);
    assert_eq!(
        client.read_file("/elsewhere").unwrap_err().errno,
        libc::EACCES
    );
    assert_eq!(client.read_file("/w").unwrap_err().errno, libc::EISDIR);
}

#[test]
fn a_large_file_is_uploaded_in_parts() {
    let (client, fake) = fake();
    client.start().unwrap();
    let data: Vec<u8> = (0..(coganchor::client::s3::PART * 2 + 12345))
        .map(|at| (at % 251) as u8)
        .collect();
    let wrote = client.write_file("/w/big", &data, Some(0o100644)).unwrap();
    assert_eq!(wrote["size"], data.len());
    {
        let seen = fake.0.lock().unwrap();
        assert_eq!(seen.parts, 3);
        assert_eq!(seen.calls, ["create e1/big 33188"]);
    }
    let (back, _) = client.read_file("/w/big").unwrap();
    assert!(back == data);
}

fn exec(client: &RemoteClient, argv: &[&str]) -> Exchange {
    client
        .start_exec(meta! {"argv" => json!(argv), "program" => Value::Null, "cwd" => "/w", "env" => json!({}), "tty" => false, "winsize" => Value::Null, "fence" => Value::Null})
        .unwrap()
}

#[test]
fn a_command_takes_stdin_and_ends() {
    let (client, _) = fake();
    client.start().unwrap();
    let running = exec(&client, &["cat", "-"]);
    running.send(Stream::Stdin, b"abc").unwrap();
    running.send(Stream::Stdin, b"def").unwrap();
    running.end(Stream::Stdin).unwrap();
    let (out, err, done, _) = drain(&running.events);
    assert_eq!(out, b"ABCDEF");
    assert_eq!(err, b"cat -");
    assert_eq!(done, Some(meta! {"exit_code" => 0}));
}

/// `ExecTaken`: what the command's pipe took so far, heard whether or not its output is.
#[test]
fn what_the_commands_pipe_took_is_heard() {
    let (client, _) = fake();
    client.start().unwrap();
    let command = exec(&client, &["up"]);
    assert_eq!(*command.taken.borrow(), 0);
    command.send(Stream::Stdin, b"one").unwrap();
    command.send(Stream::Stdin, b"three").unwrap();
    let mut taken = command.taken.clone();
    tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap()
        .block_on(taken.wait_for(|count| *count == 8))
        .unwrap();
    command.end(Stream::Stdin).unwrap();
    assert_eq!(drain(&command.events).0, b"ONETHREE");
}

/// A node of 3.9.0 is asked as 4.0.0, which it refuses, and never served by with less.
#[test]
fn an_older_node_is_not_served_by() {
    let (client, node) = fake();
    node.0.lock().unwrap().older = true;
    let refused = client.start().unwrap_err();
    let why = refused.to_string();
    assert!(why.contains("the target speaks protocol 3.9.0"), "{why}");
    assert!(why.contains(coganchor::node::control::SPOKEN), "{why}");
}

/// `ExecUnread` goes only to a node whose protocol has it: one of 4.0 is never sent it.
#[test]
fn an_unread_goes_only_to_a_node_that_knows_it() {
    for (protocol, told) in [("4.0.0", false), (coganchor::node::control::PROTOCOL, true)] {
        let (client, node) = fake();
        node.0.lock().unwrap().protocol = Some(protocol.into());
        client.start().unwrap();
        let running = exec(&client, &["yes"]);
        running.unread(Stream::Stdout).unwrap();
        running.unread(Stream::Stderr).unwrap();
        running.end(Stream::Stdin).unwrap();
        let (_, err, done, _) = drain(&running.events);
        let err = String::from_utf8(err).unwrap();
        let said = if told { "yes unread 1 unread 2" } else { "yes" };
        assert_eq!(err, said, "{protocol}");
        assert_eq!(done, Some(meta! {"exit_code" => 0}));
    }
}

#[test]
fn a_command_is_signalled() {
    let (client, _) = fake();
    client.start().unwrap();
    let running = exec(&client, &["sleep", "9"]);
    running.signal(libc::SIGTERM).unwrap();
    let (_, _, done, _) = drain(&running.events);
    assert_eq!(done, Some(meta! {"signal" => libc::SIGTERM}));
    // A tunnel's bytes are nothing a command is sent.
    assert_eq!(
        running.send(Stream::Data, b"x").unwrap_err().errno,
        libc::EINVAL
    );
}

#[test]
fn a_command_that_cannot_start_ends_with_the_errno() {
    let (client, _) = fake();
    client.start().unwrap();
    let running = exec(&client, &["/no/such"]);
    match running
        .events
        .recv_timeout(Duration::from_secs(10))
        .unwrap()
    {
        Event::Done(Err(error)) => assert_eq!(error.errno, libc::ENOENT),
        other => panic!("{other:?}"),
    }
}

#[test]
fn a_tunnel_carries_bytes_both_ways() {
    let (client, _) = fake();
    client.start().unwrap();
    let tunnel = client.open_tunnel("example.com", 80).unwrap();
    let big = vec![7u8; 300_000];
    tunnel.send(Stream::Data, &big).unwrap();
    tunnel.send(Stream::Data, b"tail").unwrap();
    tunnel.end(Stream::Data).unwrap();
    let (out, _, done, ended) = drain(&tunnel.events);
    assert_eq!(out.len(), big.len() + 4);
    assert!(out.ends_with(b"tail"));
    assert!(ended);
    assert_eq!(done, Some(Meta::new()));
    let refused = client.open_tunnel("example.com", 1).unwrap();
    match refused
        .events
        .recv_timeout(Duration::from_secs(10))
        .unwrap()
    {
        Event::Done(Err(error)) => assert_eq!(error.errno, libc::ECONNREFUSED),
        other => panic!("{other:?}"),
    }
}

#[test]
fn closing_under_a_call_in_flight_fails_it() {
    let (client, _) = fake();
    client.start().unwrap();
    let client = Arc::new(client);
    let calling = {
        let client = client.clone();
        std::thread::spawn(move || {
            client.call(Op::Truncate, meta! {"path" => "/w/slow", "size" => 0})
        })
    };
    std::thread::sleep(Duration::from_millis(300));
    let started = std::time::Instant::now();
    client.close();
    assert!(started.elapsed() < Duration::from_secs(5));
    assert_eq!(calling.join().unwrap().unwrap_err().errno, libc::EPIPE);
}

/// One connection to the fake anchor, made on `runtime`: the client's edge, and the task
/// serving it, whose abort closes it.
fn connected(
    runtime: &tokio::runtime::Runtime,
    fake: &Fake,
) -> (Edge, tokio::task::JoinHandle<()>) {
    let (ours, theirs) = tokio::io::duplex(1 << 20);
    let serving = runtime.spawn(serve(fake.clone(), theirs));
    let edge = runtime.block_on(Edge::connect(ours)).unwrap();
    (edge, serving)
}

#[test]
fn a_client_following_its_edge_calls_over_the_connection_brought_up_again() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let fake = Fake::default();
    let (first, serving) = connected(&runtime, &fake);
    let newest: Arc<Mutex<Option<Edge>>> = Arc::new(Mutex::new(Some(first.clone())));
    let follow = {
        let newest = Arc::clone(&newest);
        Box::new(move || newest.lock().unwrap().clone())
    };
    let client = RemoteClient::following(runtime.handle().clone(), first.clone(), follow);
    client.start().unwrap();
    client.call(Op::Stat, meta! {"path" => "/w/l"}).unwrap();

    serving.abort();
    let since = std::time::Instant::now();
    while !first.is_closed() {
        assert!(since.elapsed() < Duration::from_secs(10), "the edge closed");
        std::thread::sleep(Duration::from_millis(10));
    }
    // Brought up again a moment later: the call waits for it rather than failing.
    let again = {
        let newest = Arc::clone(&newest);
        let (second, _serving) = connected(&runtime, &fake);
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(200));
            *newest.lock().unwrap() = Some(second);
            _serving
        })
    };

    let stat = client.call(Op::Stat, meta! {"path" => "/w/l"}).unwrap();
    assert_eq!(stat["target"], "x");
    drop(again.join().unwrap());
}
