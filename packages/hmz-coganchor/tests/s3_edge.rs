//! The anchor's S3 service behind the HTTP/2 edge router, driven over an in-memory pipe by
//! an S3 client library (rusty-s3 actions, sent by a hyper HTTP/2 client).

use std::convert::Infallible;
use std::fs;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::Path;
use std::time::Duration;

use bytes::Bytes;
use coganchor::anchor::{ExportTable, s3};
use coganchor::node::http::serve_h2;
use http::{Method, Request, Response, StatusCode};
use http_body_util::{BodyExt, Full};
use hyper::body::Incoming;
use hyper::client::conn::http2::SendRequest;
use hyper_util::rt::{TokioExecutor, TokioIo};
use rusty_s3::actions::{CompleteMultipartUpload, CreateMultipartUpload, ListObjectsV2};
use rusty_s3::{Bucket, S3Action, UrlStyle};
use tokio::task::JoinHandle;
use url::Url;

#[path = "common/alone.rs"]
mod alone;

const HOUR: Duration = Duration::from_secs(3600);

/// A client end of one edge, and the task serving the other end.
struct Edge {
    send: SendRequest<Full<Bytes>>,
    served: JoinHandle<Result<(), hyper::Error>>,
}

async fn edge(real: &Path) -> Edge {
    let exports = ExportTable::parse(&[format!("/w:{}", real.display())]).unwrap();
    let (near, far) = tokio::io::duplex(1 << 16);
    let grpc = tower::service_fn(|_req: Request<Incoming>| async {
        let mut response = Response::new(Full::new(Bytes::from_static(b"grpc")));
        response
            .headers_mut()
            .insert("content-type", "application/grpc".parse().unwrap());
        Ok::<_, Infallible>(response)
    });
    let served = tokio::spawn(serve_h2(far, grpc, s3::service(exports)));
    let (send, connection) =
        hyper::client::conn::http2::handshake(TokioExecutor::new(), TokioIo::new(near))
            .await
            .unwrap();
    tokio::spawn(connection);
    Edge { send, served }
}

fn bucket(name: &str) -> Bucket {
    Bucket::new(
        Url::parse("http://anchor/").unwrap(),
        UrlStyle::Path,
        name.to_owned(),
        "local",
    )
    .unwrap()
}

struct Reply {
    status: StatusCode,
    headers: http::HeaderMap,
    body: Bytes,
}

impl Reply {
    fn text(&self) -> String {
        String::from_utf8_lossy(&self.body).into_owned()
    }

    fn header(&self, name: &str) -> Option<&str> {
        self.headers.get(name).and_then(|v| v.to_str().ok())
    }
}

impl Edge {
    async fn send(
        &mut self,
        method: Method,
        uri: &str,
        headers: &[(&str, &str)],
        body: impl Into<Bytes>,
    ) -> Reply {
        let mut request = Request::builder().method(method).uri(uri);
        for (name, value) in headers {
            request = request.header(*name, *value);
        }
        let request = request.body(Full::new(body.into())).unwrap();
        self.send.ready().await.unwrap();
        let response = self.send.send_request(request).await.unwrap();
        let (parts, body) = response.into_parts();
        Reply {
            status: parts.status,
            headers: parts.headers,
            body: body.collect().await.unwrap().to_bytes(),
        }
    }

    async fn put(&mut self, key: &str, body: &'static [u8], headers: &[(&str, &str)]) -> Reply {
        let url = bucket("e0").put_object(None, key).sign(HOUR);
        self.send(Method::PUT, url.as_str(), headers, body).await
    }

    async fn get(&mut self, key: &str, headers: &[(&str, &str)]) -> Reply {
        let url = bucket("e0").get_object(None, key).sign(HOUR);
        self.send(Method::GET, url.as_str(), headers, Bytes::new())
            .await
    }

    async fn list(&mut self, shape: impl FnOnce(&mut ListObjectsV2<'_>)) -> Reply {
        let b = bucket("e0");
        let mut action = b.list_objects_v2(None);
        shape(&mut action);
        let url = action.sign(HOUR);
        self.send(Method::GET, url.as_str(), &[], Bytes::new())
            .await
    }
}

fn leftovers(dir: &Path) -> Vec<String> {
    fs::read_dir(dir)
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|n| n.ends_with(".tmp"))
        .collect()
}

#[tokio::test]
async fn put_get_head_and_ranges() {
    let dir = tempfile::tempdir().unwrap();
    let mut edge = edge(dir.path()).await;

    let put = edge
        .put("a/b.txt", b"hello world", &[("x-amz-meta-mode", "33216")])
        .await;
    assert_eq!(put.status, StatusCode::OK, "{}", put.text());
    let landed = dir.path().join("a/b.txt");
    assert_eq!(fs::read(&landed).unwrap(), b"hello world");
    assert_eq!(fs::metadata(&landed).unwrap().mode() & 0o7777, 0o700);

    let got = edge.get("a/b.txt", &[]).await;
    assert_eq!(got.status, StatusCode::OK);
    assert_eq!(&got.body[..], b"hello world");
    assert_eq!(got.header("x-amz-meta-mode"), Some("33216"));

    let part = edge.get("a/b.txt", &[("range", "bytes=6-")]).await;
    assert_eq!(part.status, StatusCode::PARTIAL_CONTENT);
    assert_eq!(&part.body[..], b"world");
    assert_eq!(part.header("content-range"), Some("bytes 6-10/11"));
    let tail = edge.get("a/b.txt", &[("range", "bytes=-3")]).await;
    assert_eq!(&tail.body[..], b"rld");

    let url = bucket("e0").head_object(None, "a/b.txt").sign(HOUR);
    let head = edge
        .send(Method::HEAD, url.as_str(), &[], Bytes::new())
        .await;
    assert_eq!(head.status, StatusCode::OK);
    assert_eq!(head.header("content-length"), Some("11"));
    let info = fs::metadata(&landed).unwrap();
    let mtime_ns = (info.mtime() * 1_000_000_000 + info.mtime_nsec()).to_string();
    assert_eq!(head.header("x-amz-meta-mtime-ns"), Some(mtime_ns.as_str()));
    assert!(head.header("etag").is_some());

    // Rewritten without a mode, the file keeps the one it had; given a time, it lands with it.
    let at = [("x-amz-meta-mtime-ns", "1600000000123456789")];
    edge.put("a/b.txt", b"again", &at).await;
    assert_eq!(fs::read(&landed).unwrap(), b"again");
    let info = fs::metadata(&landed).unwrap();
    assert_eq!(info.mode() & 0o7777, 0o700);
    assert_eq!(
        info.mtime() * 1_000_000_000 + info.mtime_nsec(),
        1_600_000_000_123_456_789
    );

    let missing = edge.get("a/none", &[]).await;
    assert_eq!(missing.status, StatusCode::NOT_FOUND);
    assert!(missing.text().contains("NoSuchKey"), "{}", missing.text());
    assert_eq!(
        missing.header("x-errno"),
        Some(libc::ENOENT.to_string().as_str())
    );
    // A key ending in `/` names a directory, whatever is there: it is no object.
    let slashed = edge.get("a/b.txt/", &[]).await;
    assert_eq!(slashed.status, StatusCode::NOT_FOUND, "{}", slashed.text());
    assert_eq!(
        slashed.header("x-errno"),
        Some(libc::EISDIR.to_string().as_str())
    );
    // Metadata that says nothing is refused, its errno said as every other.
    let malformed = edge
        .put("a/c.txt", b"x", &[("x-amz-meta-mode", "rw-")])
        .await;
    assert_eq!(malformed.status, StatusCode::BAD_REQUEST);
    assert_eq!(
        malformed.header("x-errno"),
        Some(libc::EINVAL.to_string().as_str())
    );
    assert!(!dir.path().join("a/c.txt").exists());
    assert!(leftovers(&dir.path().join("a")).is_empty());
}

#[tokio::test]
async fn writes_follow_a_link_at_the_key() {
    let dir = tempfile::tempdir().unwrap();
    fs::write(dir.path().join("target"), b"old").unwrap();
    fs::set_permissions(dir.path().join("target"), fs::Permissions::from_mode(0o640)).unwrap();
    std::os::unix::fs::symlink("target", dir.path().join("link")).unwrap();
    let mut edge = edge(dir.path()).await;

    let put = edge.put("link", b"new", &[]).await;
    assert_eq!(put.status, StatusCode::OK, "{}", put.text());
    assert!(
        fs::symlink_metadata(dir.path().join("link"))
            .unwrap()
            .file_type()
            .is_symlink()
    );
    assert_eq!(fs::read(dir.path().join("target")).unwrap(), b"new");
    assert_eq!(
        fs::metadata(dir.path().join("target")).unwrap().mode() & 0o7777,
        0o640
    );
    assert!(leftovers(dir.path()).is_empty());
}

#[tokio::test]
async fn lists_with_prefix_delimiter_and_continuation() {
    let dir = tempfile::tempdir().unwrap();
    for (path, body) in [
        ("a.txt", "1"),
        ("d/x", "2"),
        ("d/y/z", "3"),
        ("e", "4"),
        ("half.hmz-1-2.tmp", "landing"),
    ] {
        let at = dir.path().join(path);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(at, body).unwrap();
    }
    let mut edge = edge(dir.path()).await;

    let all = edge.list(|_| {}).await;
    assert_eq!(all.status, StatusCode::OK);
    let parsed = ListObjectsV2::parse_response(&all.text()).unwrap();
    let keys: Vec<_> = parsed.contents.iter().map(|c| c.key.as_str()).collect();
    assert_eq!(keys, ["a.txt", "d/x", "d/y/z", "e"]);

    let rolled = edge.list(|a| a.with_delimiter("/")).await;
    let parsed = ListObjectsV2::parse_response(&rolled.text()).unwrap();
    let keys: Vec<_> = parsed.contents.iter().map(|c| c.key.as_str()).collect();
    assert_eq!(keys, ["a.txt", "e"]);
    let prefixes: Vec<_> = parsed
        .common_prefixes
        .iter()
        .map(|p| p.prefix.as_str())
        .collect();
    assert_eq!(prefixes, ["d/"]);

    let under = edge
        .list(|a| {
            a.with_prefix("d/");
            a.with_delimiter("/");
        })
        .await;
    let parsed = ListObjectsV2::parse_response(&under.text()).unwrap();
    let keys: Vec<_> = parsed.contents.iter().map(|c| c.key.as_str()).collect();
    assert_eq!(keys, ["d/x"]);
    assert_eq!(parsed.common_prefixes[0].prefix, "d/y/");

    // One entry a page, following the continuation token to the end.
    let mut seen = Vec::new();
    let mut token: Option<String> = None;
    loop {
        let t = token.clone();
        let page = edge
            .list(move |a| {
                a.with_delimiter("/");
                a.with_max_keys(1);
                if let Some(t) = t {
                    a.with_continuation_token(t);
                }
            })
            .await;
        let parsed = ListObjectsV2::parse_response(&page.text()).unwrap();
        seen.extend(parsed.contents.iter().map(|c| c.key.clone()));
        seen.extend(parsed.common_prefixes.iter().map(|p| p.prefix.clone()));
        match parsed.next_continuation_token {
            Some(next) => token = Some(next),
            None => break,
        }
    }
    assert_eq!(seen, ["a.txt", "d/", "e"]);

    // The listing is url-encoded (rusty-s3 asks for it), and its keys decode to the names.
    fs::write(dir.path().join("a+b c%.txt"), "5").unwrap();
    let encoded = edge.list(|a| a.with_prefix("a+")).await;
    assert!(
        encoded.text().contains("<Key>a%2Bb%20c%25.txt</Key>"),
        "{}",
        encoded.text()
    );
    let parsed = ListObjectsV2::parse_response(&encoded.text()).unwrap();
    assert_eq!(parsed.contents[0].key, "a+b c%.txt");
}

#[tokio::test]
async fn multipart_lands_whole_or_not_at_all() {
    let dir = tempfile::tempdir().unwrap();
    fs::write(dir.path().join("big"), b"before").unwrap();
    let mut edge = edge(dir.path()).await;
    let b = bucket("e0");

    // Completed: the parts, in order, replace the file at once.
    let url = CreateMultipartUpload::new(&b, None, "big").sign(HOUR);
    let created = edge
        .send(Method::POST, url.as_str(), &[], Bytes::new())
        .await;
    assert_eq!(created.status, StatusCode::OK, "{}", created.text());
    let created = CreateMultipartUpload::parse_response(&created.text()).unwrap();
    let id = created.upload_id().to_owned();
    let mut tags = Vec::new();
    for (n, chunk) in [(1u16, &b"first-"[..]), (2, &b"second"[..])] {
        let url = b.upload_part(None, "big", n, &id).sign(HOUR);
        let sent = edge
            .send(Method::PUT, url.as_str(), &[], Bytes::from_static(chunk))
            .await;
        assert_eq!(sent.status, StatusCode::OK, "{}", sent.text());
        tags.push(sent.header("etag").unwrap().trim_matches('"').to_owned());
    }
    // Before completion the target is untouched.
    assert_eq!(fs::read(dir.path().join("big")).unwrap(), b"before");
    // A completion naming a part wrongly fails, and leaves the upload to be completed again.
    let wrong = CompleteMultipartUpload::new(&b, None, "big", &id, ["nope", "nope"].into_iter());
    let url = wrong.sign(HOUR);
    let refused = edge
        .send(Method::POST, url.as_str(), &[], wrong.body())
        .await;
    assert_eq!(
        refused.status,
        StatusCode::BAD_REQUEST,
        "{}",
        refused.text()
    );
    assert_eq!(fs::read(dir.path().join("big")).unwrap(), b"before");
    let done = CompleteMultipartUpload::new(&b, None, "big", &id, tags.iter().map(|t| t.as_str()));
    let url = done.sign(HOUR);
    let body = done.body();
    let finished = edge.send(Method::POST, url.as_str(), &[], body).await;
    assert_eq!(finished.status, StatusCode::OK, "{}", finished.text());
    assert_eq!(fs::read(dir.path().join("big")).unwrap(), b"first-second");
    assert!(leftovers(dir.path()).is_empty());

    // Aborted: nothing of it lands, and no part is left behind, one sent again included.
    let url = CreateMultipartUpload::new(&b, None, "big").sign(HOUR);
    let created = edge
        .send(Method::POST, url.as_str(), &[], Bytes::new())
        .await;
    let id = CreateMultipartUpload::parse_response(&created.text())
        .unwrap()
        .upload_id()
        .to_owned();
    for _ in 0..2 {
        let url = b.upload_part(None, "big", 1, &id).sign(HOUR);
        edge.send(Method::PUT, url.as_str(), &[], Bytes::from_static(b"torn"))
            .await;
    }
    assert_eq!(leftovers(dir.path()).len(), 1);
    let url = b.abort_multipart_upload(None, "big", &id).sign(HOUR);
    let aborted = edge
        .send(Method::DELETE, url.as_str(), &[], Bytes::new())
        .await;
    assert_eq!(aborted.status, StatusCode::NO_CONTENT, "{}", aborted.text());
    assert_eq!(fs::read(dir.path().join("big")).unwrap(), b"first-second");
    assert!(leftovers(dir.path()).is_empty());

    // Left open as the connection goes: the same.
    let url = CreateMultipartUpload::new(&b, None, "big").sign(HOUR);
    let created = edge
        .send(Method::POST, url.as_str(), &[], Bytes::new())
        .await;
    let id = CreateMultipartUpload::parse_response(&created.text())
        .unwrap()
        .upload_id()
        .to_owned();
    let url = b.upload_part(None, "big", 1, &id).sign(HOUR);
    edge.send(Method::PUT, url.as_str(), &[], Bytes::from_static(b"torn"))
        .await;
    let Edge { send, served } = edge;
    drop(send);
    served.await.unwrap().unwrap();
    assert_eq!(fs::read(dir.path().join("big")).unwrap(), b"first-second");
    assert!(leftovers(dir.path()).is_empty());
}

/// A part waits for its upload to be completed, however long: until then it is for nobody the
/// mode the object lands with keeps out, whether asked for or that of what it replaces.
#[tokio::test]
async fn a_part_is_as_private_as_the_object_it_is_of() {
    let dir = tempfile::tempdir().unwrap();
    fs::write(dir.path().join("kept"), b"before").unwrap();
    fs::set_permissions(dir.path().join("kept"), fs::Permissions::from_mode(0o600)).unwrap();
    let mut edge = edge(dir.path()).await;
    let b = bucket("e0");
    let asked = [("x-amz-meta-mode", "33152")];
    for (key, headers) in [("new", &asked[..]), ("kept", &[])] {
        let url = CreateMultipartUpload::new(&b, None, key).sign(HOUR);
        let created = edge
            .send(Method::POST, url.as_str(), headers, Bytes::new())
            .await;
        let created = CreateMultipartUpload::parse_response(&created.text()).unwrap();
        let url = b.upload_part(None, key, 1, created.upload_id()).sign(HOUR);
        let sent = edge
            .send(Method::PUT, url.as_str(), &[], Bytes::from_static(b"told"))
            .await;
        assert_eq!(sent.status, StatusCode::OK, "{}", sent.text());
    }
    let parts = leftovers(dir.path());
    assert_eq!(parts.len(), 2);
    for part in parts {
        let mode = fs::metadata(dir.path().join(&part)).unwrap().mode();
        assert_eq!(mode & 0o777, 0o600, "{part}");
    }
}

#[tokio::test]
async fn deletes() {
    let dir = tempfile::tempdir().unwrap();
    fs::write(dir.path().join("gone"), b"x").unwrap();
    let mut edge = edge(dir.path()).await;
    let url = bucket("e0").delete_object(None, "gone").sign(HOUR);
    let deleted = edge
        .send(Method::DELETE, url.as_str(), &[], Bytes::new())
        .await;
    assert_eq!(deleted.status, StatusCode::NO_CONTENT, "{}", deleted.text());
    assert!(!dir.path().join("gone").exists());
    // Deleting what is not there is no error, as S3 has it.
    let again = edge
        .send(Method::DELETE, url.as_str(), &[], Bytes::new())
        .await;
    assert_eq!(again.status, StatusCode::NO_CONTENT);
}

#[tokio::test]
async fn refuses_what_no_export_holds() {
    let parent = tempfile::tempdir().unwrap();
    let dir = parent.path().join("w");
    fs::create_dir(&dir).unwrap();
    fs::write(parent.path().join("secret"), b"no").unwrap();
    let mut edge = edge(&dir).await;

    let out = edge
        .send(
            Method::GET,
            "http://anchor/e0/%2E%2E/secret",
            &[],
            Bytes::new(),
        )
        .await;
    assert_eq!(out.status, StatusCode::FORBIDDEN, "{}", out.text());
    assert!(out.text().contains("AccessDenied"));
    assert_eq!(
        out.header("x-errno"),
        Some(libc::EACCES.to_string().as_str())
    );
    let put = edge
        .send(
            Method::PUT,
            "http://anchor/e0/%2E%2E/escape",
            &[],
            Bytes::from_static(b"x"),
        )
        .await;
    assert_eq!(put.status, StatusCode::FORBIDDEN);
    assert!(!parent.path().join("escape").exists());
    // Nor is the bucket's own directory a key: it can be neither replaced nor removed.
    for (method, uri) in [
        (Method::PUT, "http://anchor/e0/x/%2E%2E"),
        (Method::DELETE, "http://anchor/e0/x/%2E%2E/"),
    ] {
        let out = edge.send(method, uri, &[], Bytes::new()).await;
        assert_eq!(out.status, StatusCode::FORBIDDEN, "{}", out.text());
    }
    assert!(dir.is_dir());
    assert!(
        fs::read_dir(parent.path())
            .unwrap()
            .all(|e| { !e.unwrap().file_name().to_string_lossy().ends_with(".tmp") })
    );

    let unknown = edge.get_from("e7", "x").await;
    assert_eq!(unknown.status, StatusCode::NOT_FOUND);
    assert!(
        unknown.text().contains("NoSuchBucket"),
        "{}",
        unknown.text()
    );
}

#[tokio::test]
async fn grpc_goes_to_the_grpc_service() {
    let dir = tempfile::tempdir().unwrap();
    let mut edge = edge(dir.path()).await;
    let out = edge
        .send(
            Method::POST,
            "http://anchor/coganchor.v1.Node/Hello",
            &[("content-type", "application/grpc+proto")],
            Bytes::new(),
        )
        .await;
    assert_eq!(out.status, StatusCode::OK);
    assert_eq!(&out.body[..], b"grpc");
    // The same path without the gRPC content type is S3's to answer.
    let s3 = edge
        .send(
            Method::POST,
            "http://anchor/coganchor.v1.Node/Hello",
            &[],
            Bytes::new(),
        )
        .await;
    assert_ne!(&s3.body[..], b"grpc");
}

impl Edge {
    async fn get_from(&mut self, name: &str, key: &str) -> Reply {
        let url = bucket(name).get_object(None, key).sign(HOUR);
        self.send(Method::GET, url.as_str(), &[], Bytes::new())
            .await
    }
}
