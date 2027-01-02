//! File content over S3 on the edge's own HTTP/2 connection: path-style, unsigned (the carrier
//! is already authenticated), each export's bucket as the anchor's `Hello` names it, key the
//! path below that export. Requests are built by `rusty-s3` and sent by [`H2`].

use std::time::Duration;

use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use rusty_s3::actions::{CreateMultipartUpload, ListObjectsV2, S3Action};
use rusty_s3::{Bucket, UrlStyle};
use tonic::body::Body;

use super::edge::H2;
use crate::anchor::exports::normalise;
use crate::proto::{Meta, RemoteError, path_within};

/// How long a built URL is said to be good for. Unsigned, it is never checked.
const VALID: Duration = Duration::from_secs(3600);

/// The size of each part of a multipart upload, and so the largest file put in one request.
pub const PART: usize = 8 << 20;

/// The metadata header carrying a file's permission bits.
const MODE: &str = "x-amz-meta-mode";

/// The metadata header carrying a file's modification time in nanoseconds.
const MTIME_NS: &str = "x-amz-meta-mtime-ns";

/// The exports of one anchor, as S3 buckets on its edge.
pub struct Objects {
    h2: H2,
    /// Each export's virtual root and its bucket, in `Hello`'s order.
    exports: Vec<(String, Bucket)>,
    /// Whether the anchor's filesystem ignores case, so its paths are matched as it would.
    fold_case: bool,
}

impl Objects {
    /// The buckets of `exports` (each virtual root and its bucket, as `Hello` lists them) on
    /// `h2`, every request naming the authority of `origin`.
    pub fn new(
        h2: H2,
        origin: &http::Uri,
        exports: &[(String, String)],
        fold_case: bool,
    ) -> Result<Objects, RemoteError> {
        let endpoint: url::Url = origin
            .to_string()
            .parse()
            .map_err(|error: url::ParseError| RemoteError::new(libc::EINVAL, error.to_string()))?;
        let exports = exports
            .iter()
            .map(|(root, name)| {
                Bucket::new(endpoint.clone(), UrlStyle::Path, name.clone(), "local")
                    .map(|bucket| (root.clone(), bucket))
                    .map_err(|error| RemoteError::new(libc::EINVAL, error.to_string()))
            })
            .collect::<Result<_, _>>()?;
        Ok(Objects {
            h2,
            exports,
            fold_case,
        })
    }

    /// The bucket and key a virtual path is: the first export in `Hello`'s order holding it,
    /// which is the one the anchor resolves it through.
    fn locate(&self, path: &str) -> Result<(&Bucket, String), RemoteError> {
        let normal = normalise(path).map_err(|why| RemoteError::new(libc::EINVAL, why))?;
        let found = self.exports.iter().find_map(|(root, bucket)| {
            path_within(&normal, root, self.fold_case).map(|below| (bucket, below))
        });
        match found {
            // An export's root is a directory, never an object.
            Some((_, below)) if below.is_empty() => {
                Err(RemoteError::errno(libc::EISDIR).with_filename(path))
            }
            Some((bucket, below)) => Ok((bucket, below)),
            None => Err(
                RemoteError::new(libc::EACCES, "path is outside every export").with_filename(path),
            ),
        }
    }

    /// How many exports there are: buckets `e0` up to this.
    pub fn len(&self) -> usize {
        self.exports.len()
    }

    /// Whether there is no export at all.
    pub fn is_empty(&self) -> bool {
        self.exports.is_empty()
    }

    /// Every key of the bucket of export `index`, in byte order, as `ListObjectsV2` lists
    /// them page after page.
    pub async fn keys(&self, index: usize) -> Result<Vec<String>, RemoteError> {
        let (root, bucket) = self.exports.get(index).ok_or_else(|| {
            RemoteError::new(libc::ENOENT, format!("there is no bucket e{index}"))
        })?;
        let mut keys = Vec::new();
        let mut token: Option<String> = None;
        loop {
            let mut listing = ListObjectsV2::new(bucket, None);
            if let Some(token) = &token {
                listing.with_continuation_token(token.clone());
            }
            let url = listing.sign(VALID);
            let answer = self
                .send(http::Method::GET, &url, &[], Bytes::new(), root)
                .await?;
            let body = answer
                .into_body()
                .collect()
                .await
                .map_err(|error| lost(&error))?
                .to_bytes();
            let text = std::str::from_utf8(&body)
                .map_err(|error| RemoteError::new(libc::EPROTO, error.to_string()))?;
            let listed = ListObjectsV2::parse_response(text)
                .map_err(|error| RemoteError::new(libc::EPROTO, error.to_string()))?;
            keys.extend(listed.contents.into_iter().map(|object| object.key));
            match listed.next_continuation_token {
                Some(next) => token = Some(next),
                None => return Ok(keys),
            }
        }
    }

    /// The file `key` of the bucket of export `index`, as [`Objects::get`] gives it.
    pub async fn get_key(&self, index: usize, key: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        let (root, bucket) = self.exports.get(index).ok_or_else(|| {
            RemoteError::new(libc::ENOENT, format!("there is no bucket e{index}"))
        })?;
        self.fetch(bucket, key, &format!("{root}/{key}")).await
    }

    /// A whole file and `{size, mode, mtime_ns}` as it was when the anchor opened it.
    pub async fn get(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        let (bucket, key) = self.locate(path)?;
        self.fetch(bucket, &key, path).await
    }

    async fn fetch(
        &self,
        bucket: &Bucket,
        key: &str,
        path: &str,
    ) -> Result<(Vec<u8>, Meta), RemoteError> {
        let url = bucket.get_object(None, key).sign(VALID);
        let answer = self
            .send(http::Method::GET, &url, &[], Bytes::new(), path)
            .await?;
        let (parts, body) = answer.into_parts();
        let data = body
            .collect()
            .await
            .map_err(|error| lost(&error))?
            .to_bytes()
            .to_vec();
        let mut said = described(&parts.headers)?;
        said.insert("size".into(), (data.len() as u64).into());
        Ok((data, said))
    }

    /// `{kind, mode, size, mtime_ns}` of a file, as `HeadObject` gives it.
    pub async fn head(&self, path: &str) -> Result<Meta, RemoteError> {
        let (bucket, key) = self.locate(path)?;
        let url = bucket.head_object(None, &key).sign(VALID);
        let answer = self
            .send(http::Method::HEAD, &url, &[], Bytes::new(), path)
            .await?;
        let headers = answer.headers();
        let size = headers
            .get(http::header::CONTENT_LENGTH)
            .and_then(|value| value.to_str().ok()?.parse::<u64>().ok())
            .unwrap_or(0);
        let mut said = Meta::new();
        said.insert("kind".into(), "file".into());
        said.append(&mut described(headers)?);
        said.insert("size".into(), size.into());
        Ok(said)
    }

    /// The inode of a file on the machine it is on, as its validator says it.
    pub async fn number(&self, path: &str) -> Result<u64, RemoteError> {
        let (bucket, key) = self.locate(path)?;
        let url = bucket.head_object(None, &key).sign(VALID);
        let answer = self
            .send(http::Method::HEAD, &url, &[], Bytes::new(), path)
            .await?;
        let tag = answer.headers().get(http::header::ETAG);
        tag.and_then(|tag| {
            let (number, _) = tag.to_str().ok()?.trim_matches('"').split_once('-')?;
            u64::from_str_radix(number, 16).ok()
        })
        .ok_or_else(|| RemoteError::new(libc::EPROTO, "the object does not say its inode"))
    }

    /// Writes a whole file, in one request up to [`PART`] bytes and as a multipart upload
    /// beyond; the anchor makes it appear whole or not at all.
    pub async fn put(&self, path: &str, data: Bytes, mode: Option<u32>) -> Result<(), RemoteError> {
        let (bucket, key) = self.locate(path)?;
        let moded = mode.map(|mode| (MODE, mode.to_string()));
        let headers: Vec<(&str, String)> = moded.into_iter().collect();
        if data.len() <= PART {
            let url = bucket.put_object(None, &key).sign(VALID);
            self.send(http::Method::PUT, &url, &headers, data, path)
                .await?;
            return Ok(());
        }
        let url = bucket.create_multipart_upload(None, &key).sign(VALID);
        let answer = self
            .send(http::Method::POST, &url, &headers, Bytes::new(), path)
            .await?;
        let body = text(answer).await?;
        let created = CreateMultipartUpload::parse_response(&body)
            .map_err(|error| RemoteError::new(libc::EPROTO, error.to_string()))?;
        let upload = created.upload_id().to_owned();
        let uploaded = self.parts(bucket, &key, &upload, data, path).await;
        let etags = match uploaded {
            Ok(etags) => etags,
            Err(error) => {
                let url = bucket
                    .abort_multipart_upload(None, &key, &upload)
                    .sign(VALID);
                let _ = self
                    .send(http::Method::DELETE, &url, &[], Bytes::new(), path)
                    .await;
                return Err(error);
            }
        };
        let complete =
            bucket.complete_multipart_upload(None, &key, &upload, etags.iter().map(String::as_str));
        let url = complete.sign(VALID);
        let body = Bytes::from(complete.body());
        self.send(http::Method::POST, &url, &[], body, path).await?;
        Ok(())
    }

    /// Uploads `data` in [`PART`]-sized parts, returning their ETags in order.
    async fn parts(
        &self,
        bucket: &Bucket,
        key: &str,
        upload: &str,
        data: Bytes,
        path: &str,
    ) -> Result<Vec<String>, RemoteError> {
        let mut etags = Vec::new();
        for (index, start) in (0..data.len()).step_by(PART).enumerate() {
            let number = u16::try_from(index + 1)
                .map_err(|_| RemoteError::errno(libc::EFBIG).with_filename(path))?;
            let piece = data.slice(start..(start + PART).min(data.len()));
            let url = bucket.upload_part(None, key, number, upload).sign(VALID);
            let answer = self.send(http::Method::PUT, &url, &[], piece, path).await?;
            let etag = answer
                .headers()
                .get(http::header::ETAG)
                .and_then(|value| value.to_str().ok())
                .ok_or_else(|| RemoteError::new(libc::EPROTO, "a part was stored without an ETag"))?
                .to_owned();
            etags.push(etag);
        }
        Ok(etags)
    }

    /// Sends one S3 request; a refusal is the anchor's errno (`x-errno`) or, from a server
    /// that does not say one, what its S3 error code means.
    async fn send(
        &self,
        method: http::Method,
        url: &url::Url,
        headers: &[(&str, String)],
        body: Bytes,
        path: &str,
    ) -> Result<http::Response<hyper::body::Incoming>, RemoteError> {
        let mut request = http::Request::builder()
            .method(method)
            .uri(url.as_str())
            .header(http::header::CONTENT_LENGTH, body.len());
        for (name, value) in headers {
            request = request.header(*name, value);
        }
        let request = request
            .body(Body::new(Full::new(body)))
            .map_err(|error| RemoteError::new(libc::EINVAL, error.to_string()))?;
        let answer = self.h2.send(request).await?;
        if answer.status().is_success() {
            return Ok(answer);
        }
        Err(refused(answer, path).await)
    }
}

/// The error an S3 refusal stands for.
async fn refused(answer: http::Response<hyper::body::Incoming>, path: &str) -> RemoteError {
    let status = answer.status();
    let errno = answer
        .headers()
        .get("x-errno")
        .and_then(|value| value.to_str().ok()?.trim().parse::<i32>().ok());
    let filename = answer
        .headers()
        .get("x-filename")
        .and_then(|value| value.to_str().ok())
        .map(str::to_owned);
    let body = text(answer).await.unwrap_or_default();
    let code = element(&body, "Code");
    let errno = errno.unwrap_or(match code.as_deref() {
        Some("NoSuchKey" | "NoSuchBucket" | "NoSuchUpload") => libc::ENOENT,
        Some("AccessDenied") => libc::EACCES,
        Some("InvalidArgument" | "InvalidRequest" | "InvalidRange") => libc::EINVAL,
        Some("EntityTooLarge") => libc::EFBIG,
        Some("NotImplemented") => libc::ENOSYS,
        _ if status == http::StatusCode::NOT_FOUND => libc::ENOENT,
        _ if status == http::StatusCode::FORBIDDEN => libc::EACCES,
        _ => libc::EIO,
    });
    let error = match element(&body, "Message").filter(|message| !message.is_empty()) {
        Some(message) => RemoteError::new(errno, message),
        None => RemoteError::errno(errno),
    };
    error.with_filename(filename.unwrap_or_else(|| path.to_owned()))
}

/// A response's body as text.
async fn text(answer: http::Response<hyper::body::Incoming>) -> Result<String, RemoteError> {
    let bytes = answer
        .into_body()
        .collect()
        .await
        .map_err(|error| lost(&error))?
        .to_bytes();
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

/// The text of the first `<name>` element of an S3 error document.
fn element(xml: &str, name: &str) -> Option<String> {
    let start = xml.find(&format!("<{name}>"))? + name.len() + 2;
    let end = start + xml[start..].find(&format!("</{name}>"))?;
    Some(xml[start..end].to_owned())
}

/// `{mode, mtime_ns}` as an object's metadata headers say them; an anchor always says both.
fn described(headers: &http::HeaderMap) -> Result<Meta, RemoteError> {
    let number = |name: &str| {
        headers
            .get(name)
            .and_then(|value| value.to_str().ok()?.trim().parse::<i64>().ok())
            .ok_or_else(|| RemoteError::new(libc::EPROTO, format!("the object has no {name}")))
    };
    let mut said = Meta::new();
    said.insert("mode".into(), number(MODE)?.into());
    said.insert("mtime_ns".into(), number(MTIME_NS)?.into());
    Ok(said)
}

fn lost(error: &dyn std::fmt::Display) -> RemoteError {
    RemoteError::new(
        libc::EPIPE,
        format!("the connection to the target is lost: {error}"),
    )
}
