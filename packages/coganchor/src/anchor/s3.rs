//! File content between nodes as S3, served over this anchor's exports.
//!
//! Requests are path-style and unsigned: the carrier the HTTP/2 connection runs on is already
//! authenticated, so [`s3s`] runs with no `S3Auth`. Bucket `eN` is the export given `N`th, from
//! 0, as a hello names it, whatever place the [`ExportTable`] gives it for lookup, and a key is
//! a path below that export. Every key is resolved beneath the table's exports
//! (`ExportTable::walk`), so the export list stays this machine's authorisation boundary: a
//! key that climbs out of its bucket, or a link that would lead it out, is `AccessDenied`.
//!
//! Content lands as the anchor's `write` does (`Landing`): on a sibling
//! `<name>.hmz-<pid>-<n>.tmp` renamed over the target, a symbolic link at the target followed
//! inside the export, missing parents made, and the mode taken from `x-amz-meta-mode` (the
//! decimal `st_mode`) or else kept from the file it replaces.
//! A multipart upload keeps each part on a temporary sibling of its own until it completes; an
//! aborted upload, or one still open when the connection goes, leaves the target untouched.
//! `HeadObject` and `GetObject` report `x-amz-meta-mode` and `x-amz-meta-mtime-ns` (decimal),
//! and an error the operating system gave carries its errno in the header `x-errno`.

use std::collections::{BTreeMap, HashMap};
use std::ffi::OsString;
use std::fs::File;
use std::io;
use std::os::fd::OwnedFd;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, UNIX_EPOCH};

use bytes::Bytes;
use futures_util::StreamExt;
use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat};
use nix::sys::stat::{FchmodatFlags, Mode, fchmodat, fstat, fstatat};
use nix::unistd::{UnlinkatFlags, unlinkat};
use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
use s3s::dto::*;
use s3s::service::{S3Service, S3ServiceBuilder};
use s3s::validation::NameValidation;
use s3s::{S3, S3Error, S3ErrorCode, S3Request, S3Response, S3Result};
use tokio::io::{AsyncReadExt, AsyncSeekExt, AsyncWriteExt};
use tokio_util::io::ReaderStream;

use crate::anchor::ExportTable;
use crate::anchor::exports::Reached;
use crate::anchor::fsops::{Landing, open_read};
use crate::beneath::{Last, Stat, Stream, entries, passing};
use crate::proto::RemoteError;
use crate::proto::json::from_os;

/// The S3 service over `exports`, ready to serve one connection.
pub fn service(exports: ExportTable) -> S3Service {
    let mut builder = S3ServiceBuilder::new(AnchorS3::new(exports));
    builder.set_validation(ExportBuckets);
    builder.build()
}

/// Bucket names are `e0`, `e1`, ...: shorter than AWS allows, so the name check is ours.
struct ExportBuckets;

impl NameValidation for ExportBuckets {
    fn validate_bucket_name(&self, name: &str) -> bool {
        bucket_index(name).is_some()
    }
}

/// The export index bucket `name` stands for.
fn bucket_index(name: &str) -> Option<usize> {
    let digits = name.strip_prefix('e')?;
    if digits.is_empty() || (digits.len() > 1 && digits.starts_with('0')) {
        return None;
    }
    if !digits.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    digits.parse().ok()
}

/// The [`S3`] implementation: this anchor's exports, and the multipart uploads in flight.
pub struct AnchorS3 {
    exports: Arc<ExportTable>,
    uploads: Mutex<HashMap<String, Upload>>,
    next_upload: AtomicU64,
}

/// A multipart upload: where it lands, and the parts sent so far, each on a temporary file
/// beside it.
struct Upload {
    bucket: String,
    key: String,
    landing: Arc<Landing>,
    mode: Option<u32>,
    mtime_ns: Option<i64>,
    parts: BTreeMap<i32, Part>,
}

struct Part {
    temp: OsString,
    e_tag: String,
}

impl Drop for Upload {
    /// An upload forgotten (completed, aborted, or left open as the connection went) leaves
    /// no part behind.
    fn drop(&mut self) {
        for part in self.parts.values() {
            self.landing.discard(&part.temp);
        }
    }
}

/// A temporary file beside a landing, removed unless it was renamed into place or kept.
struct Temp {
    landing: Arc<Landing>,
    name: OsString,
    kept: bool,
}

impl Temp {
    /// A new temporary beside `landing`, of what lands there with `mode`, and the file, open to
    /// write.
    fn new(landing: &Arc<Landing>, mode: Option<u32>) -> S3Result<(Temp, File)> {
        let (name, file) = landing.spare(mode).map_err(refusal)?;
        let temp = Temp {
            landing: Arc::clone(landing),
            name,
            kept: false,
        };
        Ok((temp, file))
    }

    /// Gives the file up: whoever holds its name now removes it.
    fn keep(mut self) -> OsString {
        self.kept = true;
        std::mem::take(&mut self.name)
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        if !self.kept {
            self.landing.discard(&self.name);
        }
    }
}

/// Runs `work` on the blocking pool: what walks the exports waits on the filesystem.
async fn blocking<T: Send + 'static>(
    work: impl FnOnce() -> S3Result<T> + Send + 'static,
) -> S3Result<T> {
    tokio::task::spawn_blocking(work)
        .await
        .map_err(|e| S3Error::with_message(S3ErrorCode::InternalError, e.to_string()))?
}

impl AnchorS3 {
    pub fn new(exports: ExportTable) -> AnchorS3 {
        AnchorS3 {
            exports: Arc::new(exports),
            uploads: Mutex::new(HashMap::new()),
            next_upload: AtomicU64::new(0),
        }
    }

    /// The place in the table of the export bucket `name` stands for: `eN` is the one given
    /// `N`th.
    fn index(&self, name: &str) -> S3Result<usize> {
        bucket_index(name)
            .and_then(|given| {
                let exports = self.exports.exports();
                exports.iter().position(|export| export.bucket == given)
            })
            .ok_or_else(|| S3Error::with_message(S3ErrorCode::NoSuchBucket, name.to_owned()))
    }

    /// The key `key` of bucket `bucket`: the bucket's export, and the key as the path below it,
    /// taken as it is spelled: `.` and empty segments dropped, `..` taken within the key. A key
    /// names something below its bucket, never the bucket's own directory.
    fn locate(&self, bucket: &str, key: &str) -> S3Result<Located> {
        let index = self.index(bucket)?;
        let outside = || {
            refusal(RemoteError::new(libc::EACCES, "key is outside its bucket").with_filename(key))
        };
        let mut below: Vec<&str> = Vec::new();
        for part in key.split('/') {
            match part {
                "" | "." => {}
                ".." => {
                    below.pop().ok_or_else(outside)?;
                }
                part => below.push(part),
            }
        }
        if below.is_empty() {
            return Err(outside());
        }
        Ok(Located {
            index,
            below: below.join("/"),
            directory: key.ends_with('/'),
        })
    }

    /// The key `key` of bucket `bucket` where an object is asked for: located, then refused
    /// where it names a directory, before anything is looked at.
    fn object(&self, bucket: &str, key: &str) -> S3Result<Located> {
        let at = self.locate(bucket, key)?;
        if at.directory {
            return Err(refusal(RemoteError::errno(libc::EISDIR).with_filename(key)));
        }
        Ok(at)
    }

    /// Runs `work` on the blocking pool with what the key `at` reaches beneath its bucket's
    /// export, as `last` says.
    async fn beneath<T: Send + 'static>(
        &self,
        at: Located,
        last: Last,
        work: impl FnOnce(Result<Reached, RemoteError>) -> S3Result<T> + Send + 'static,
    ) -> S3Result<T> {
        let exports = Arc::clone(&self.exports);
        blocking(move || work(exports.walk_below(at.index, &at.below, last))).await
    }

    /// Where a write of the key `at` lands, with the directories above it made.
    async fn prepare(&self, at: Located) -> S3Result<Arc<Landing>> {
        self.beneath(at, Last::Landing, |at| {
            Ok(Arc::new(Landing::at(at.map_err(refusal)?)))
        })
        .await
    }
}

/// A key of a bucket: the place of the bucket's export in the table, the path below it, and
/// whether the key names a directory, as one ending in `/` does.
struct Located {
    index: usize,
    below: String,
    directory: bool,
}

/// An S3 error for what this machine refused, its errno in `x-errno`.
fn refusal(error: RemoteError) -> S3Error {
    let code = match error.errno {
        libc::ENOENT | libc::ENOTDIR | libc::EISDIR => S3ErrorCode::NoSuchKey,
        // A key a link would lead out of its export is outside it, as one that climbs out is.
        libc::EACCES | libc::EPERM | libc::EXDEV => S3ErrorCode::AccessDenied,
        libc::EINVAL => S3ErrorCode::InvalidArgument,
        _ => S3ErrorCode::InternalError,
    };
    let message = match &error.filename {
        Some(name) => format!("{}: {name}", error.strerror),
        None => error.strerror.clone(),
    };
    let mut out = S3Error::with_message(code, message);
    let mut headers = http::HeaderMap::new();
    headers.insert("x-errno", http::HeaderValue::from(error.errno));
    out.set_headers(headers);
    out
}

/// An `io::Error` about `real` as an S3 error.
fn os(error: &io::Error, real: &str) -> S3Error {
    refusal(RemoteError::from_io(error, Some(real)))
}

/// An errno about `real` as an S3 error.
fn failed(errno: Errno, real: &str) -> S3Error {
    os(&io::Error::from(errno), real)
}

/// A validator that changes whenever the file is replaced or rewritten.
fn e_tag(info: &Stat) -> ETag {
    ETag::Strong(format!(
        "{:x}-{:x}-{:x}",
        info.ino(),
        info.size(),
        info.mtime_ns()
    ))
}

fn last_modified(info: &Stat) -> Timestamp {
    let ns = info.mtime_ns();
    let when = if ns >= 0 {
        UNIX_EPOCH + Duration::from_nanos(ns as u64)
    } else {
        UNIX_EPOCH - Duration::from_nanos(ns.unsigned_abs())
    };
    Timestamp::from(when)
}

/// The `x-amz-meta-*` a file is described by.
fn described(info: &Stat) -> Metadata {
    let mut meta = Metadata::new();
    meta.insert("mode".into(), info.mode().to_string());
    meta.insert("mtime-ns".into(), info.mtime_ns().to_string());
    meta
}

/// The mode `x-amz-meta-mode` asks for, if any.
fn asked_mode(meta: Option<&Metadata>) -> S3Result<Option<u32>> {
    let Some(text) = meta.and_then(|m| m.get("mode")) else {
        return Ok(None);
    };
    text.parse::<u32>().map(Some).map_err(|_| {
        let why = format!("x-amz-meta-mode must be a decimal mode, got {text:?}");
        refusal(RemoteError::new(libc::EINVAL, why))
    })
}

/// The modification time `x-amz-meta-mtime-ns` asks for, if any.
fn asked_mtime(meta: Option<&Metadata>) -> S3Result<Option<i64>> {
    let Some(text) = meta.and_then(|m| m.get("mtime-ns")) else {
        return Ok(None);
    };
    text.parse::<i64>().map(Some).map_err(|_| {
        let why = format!("x-amz-meta-mtime-ns must be decimal nanoseconds, got {text:?}");
        refusal(RemoteError::new(libc::EINVAL, why))
    })
}

/// The file a [`Last::Referent`] walk reached (a link followed inside its export), else
/// `NoSuchKey`. Opened where it may be: a server that has it is then asked anew which it is.
fn file_info(at: Result<Reached, RemoteError>) -> S3Result<Stat> {
    let at = at.map_err(refusal)?;
    let info = fstatat(&at.dir, at.name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW)
        .map_err(|errno| failed(errno, &at.real))?;
    let info = Stat(info);
    if info.is_dir() {
        return Err(failed(Errno::EISDIR, &at.real));
    }
    if !info.is_file() {
        return Ok(info);
    }
    let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
    let opened = openat(&at.dir, at.name.as_os_str(), flags, Mode::empty());
    let now = opened.ok().and_then(|fd| fstat(&fd).ok()).map(Stat);
    Ok(now.filter(Stat::is_file).unwrap_or(info))
}

/// Writes `body` to a fresh temporary beside `landing`, of what lands there with `mode`, the file
/// left open.
async fn spool(
    landing: &Arc<Landing>,
    mode: Option<u32>,
    body: Option<StreamingBlob>,
) -> S3Result<(Temp, File)> {
    let (temp, file) = Temp::new(landing, mode)?;
    let mut file = tokio::fs::File::from_std(file);
    let written = |e: io::Error| os(&e, &landing.beside(&temp.name));
    if let Some(mut body) = body {
        while let Some(chunk) = body.next().await {
            let chunk: Bytes = chunk
                .map_err(|e| S3Error::with_message(S3ErrorCode::IncompleteBody, e.to_string()))?;
            file.write_all(&chunk).await.map_err(written)?;
        }
    }
    file.flush().await.map_err(written)?;
    let file = file.into_std().await;
    Ok((temp, file))
}

/// Gives `temp`, written as `file`, the mode asked for (else that of the file it replaces) and
/// the modification time asked for, and renames it over its landing, or removes it; returns
/// what the landing now is.
fn commit(temp: Temp, file: File, mode: Option<u32>, mtime_ns: Option<i64>) -> S3Result<Stat> {
    let landing = Arc::clone(&temp.landing);
    let name = temp.keep();
    landing.commit(&name, file, mode, mtime_ns).map_err(refusal)
}

/// Whether `name` is a temporary file a write is landing on, which listings leave out.
fn is_landing(name: &str) -> bool {
    let Some(stem) = name.strip_suffix(".tmp") else {
        return false;
    };
    let Some((_, tag)) = stem.rsplit_once(".hmz-") else {
        return false;
    };
    let Some((pid, seq)) = tag.split_once('-') else {
        return false;
    };
    [pid, seq]
        .iter()
        .all(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
}

/// Whether a failure leaves an entry out of a listing: what vanished, was replaced on the way,
/// cannot be read, or leads out of the export. Any other failure fails the listing.
fn left_out(errno: i32) -> bool {
    [
        libc::ENOENT,
        libc::ENOTDIR,
        libc::ELOOP,
        libc::EACCES,
        libc::EPERM,
        libc::EXDEV,
    ]
    .contains(&errno)
}

/// Every file below the export at `index` whose key could start with `prefix`, keyed by its
/// path below it. A directory is walked, never listed; a link to a directory is neither. A link
/// to a file is listed as that file where it stays inside the export, and not at all where it
/// would lead out. Directories are walked depth first, each open only while what is below it
/// is read.
fn walk(
    exports: &ExportTable,
    index: usize,
    prefix: &str,
) -> Result<Vec<(String, Stat)>, RemoteError> {
    let root = exports.walk_below(index, "", Last::Directory)?;
    let failed = |errno: i32, key: &str| {
        let at = format!("{}/{key}", root.real.trim_end_matches('/'));
        RemoteError::from_io(&io::Error::from_raw_os_error(errno), Some(&at))
    };
    let names =
        entries(&root.dir).map_err(|e| failed(e.raw_os_error().unwrap_or(libc::EIO), ""))?;
    let mut open: Vec<(OwnedFd, Stream, String)> = vec![(root.dir, names, String::new())];
    let mut found = Vec::new();
    while let Some((dir, names, above)) = open.last_mut() {
        let Some(name) = names.next() else {
            open.pop();
            continue;
        };
        let name = name.map_err(|e| failed(e.raw_os_error().unwrap_or(libc::EIO), above))?;
        let info = match fstatat(&*dir, name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
            Ok(info) => Stat(info),
            Err(errno) if left_out(errno as i32) => continue,
            Err(errno) => return Err(failed(errno as i32, &format!("{above}{}", from_os(&name)))),
        };
        let Ok(name) = name.into_string() else {
            continue;
        };
        let key = format!("{above}{name}");
        if info.is_dir() {
            let below = format!("{key}/");
            if below.starts_with(prefix) || prefix.starts_with(&below) {
                let opened = openat(&*dir, name.as_str(), passing(), Mode::empty())
                    .map_err(|errno| errno as i32)
                    .and_then(|fd| {
                        let names =
                            entries(&fd).map_err(|e| e.raw_os_error().unwrap_or(libc::EIO))?;
                        Ok((fd, names))
                    });
                match opened {
                    Ok((fd, names)) => open.push((fd, names, below)),
                    Err(errno) if left_out(errno) => {}
                    Err(errno) => return Err(failed(errno, &key)),
                }
            }
            continue;
        }
        if !key.starts_with(prefix) || is_landing(&name) {
            continue;
        }
        let info = if info.is_link() {
            let reached = exports
                .walk_below(index, &key, Last::Referent)
                .and_then(|at| {
                    fstatat(&at.dir, at.name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW)
                        .map(Stat)
                        .map_err(|errno| {
                            RemoteError::from_io(&io::Error::from(errno), Some(&at.real))
                        })
                });
            match reached {
                Ok(info) => info,
                Err(error) if left_out(error.errno) => continue,
                Err(error) => return Err(error),
            }
        } else {
            info
        };
        if info.is_file() {
            found.push((key, info));
        }
    }
    found.sort_by(|a, b| a.0.cmp(&b.0));
    Ok(found)
}

/// The upload `id`, if it is one of `bucket`'s `key`.
fn find<'a>(
    uploads: &'a HashMap<String, Upload>,
    id: &str,
    bucket: &str,
    key: &str,
) -> S3Result<&'a Upload> {
    uploads
        .get(id)
        .filter(|u| u.bucket == bucket && u.key == key)
        .ok_or_else(|| S3Error::new(S3ErrorCode::NoSuchUpload))
}

/// Joins the parts `asked` names, in order, onto a temporary sibling of the upload's target
/// and renames it into place; returns what the target now is.
async fn assemble(upload: &Upload, asked: &[CompletedPart]) -> S3Result<Stat> {
    if asked.is_empty() {
        return Err(S3Error::new(S3ErrorCode::MalformedXML));
    }
    let mut order = Vec::with_capacity(asked.len());
    let mut previous = 0;
    for part in asked {
        let number = part.part_number.unwrap_or(0);
        if number <= previous {
            return Err(S3Error::new(S3ErrorCode::InvalidPartOrder));
        }
        previous = number;
        let held = upload
            .parts
            .get(&number)
            .ok_or_else(|| S3Error::new(S3ErrorCode::InvalidPart))?;
        if let Some(tag) = &part.e_tag
            && tag.value() != held.e_tag
        {
            return Err(S3Error::new(S3ErrorCode::InvalidPart));
        }
        order.push(&held.temp);
    }
    let landing = &upload.landing;
    let (temp, out) = Temp::new(landing, upload.mode)?;
    let written = |e: io::Error| os(&e, &landing.beside(&temp.name));
    let mut out = tokio::fs::File::from_std(out);
    for part in order {
        let from = landing.reopen(part).map_err(refusal)?;
        let mut from = tokio::fs::File::from_std(from);
        tokio::io::copy(&mut from, &mut out)
            .await
            .map_err(written)?;
    }
    out.flush().await.map_err(written)?;
    let out = out.into_std().await;
    let (mode, mtime_ns) = (upload.mode, upload.mtime_ns);
    blocking(move || commit(temp, out, mode, mtime_ns)).await
}

/// What a url-encoded listing escapes in a key: all but the unreserved characters and `/`.
const KEY_ESCAPES: &AsciiSet = &NON_ALPHANUMERIC
    .remove(b'-')
    .remove(b'.')
    .remove(b'_')
    .remove(b'~')
    .remove(b'/');

/// One entry of a listing: an object, or a common prefix it rolls up into.
enum Listed {
    Object(String, Stat),
    Prefix(String),
}

impl Listed {
    fn name(&self) -> &str {
        match self {
            Listed::Object(key, _) | Listed::Prefix(key) => key,
        }
    }
}

#[async_trait::async_trait]
impl S3 for AnchorS3 {
    async fn head_bucket(
        &self,
        req: S3Request<HeadBucketInput>,
    ) -> S3Result<S3Response<HeadBucketOutput>> {
        self.index(&req.input.bucket)?;
        Ok(S3Response::new(HeadBucketOutput::default()))
    }

    async fn head_object(
        &self,
        req: S3Request<HeadObjectInput>,
    ) -> S3Result<S3Response<HeadObjectOutput>> {
        let input = req.input;
        let at = self.object(&input.bucket, &input.key)?;
        let info = self.beneath(at, Last::Referent, file_info).await?;
        Ok(S3Response::new(HeadObjectOutput {
            content_length: Some(info.size()),
            e_tag: Some(e_tag(&info)),
            last_modified: Some(last_modified(&info)),
            metadata: Some(described(&info)),
            accept_ranges: Some("bytes".into()),
            ..Default::default()
        }))
    }

    async fn get_object(
        &self,
        req: S3Request<GetObjectInput>,
    ) -> S3Result<S3Response<GetObjectOutput>> {
        let input = req.input;
        let at = self.object(&input.bucket, &input.key)?;
        let (file, info, real) = self
            .beneath(at, Last::Referent, |at| {
                at.and_then(open_read).map_err(refusal)
            })
            .await?;
        let mut file = tokio::fs::File::from_std(file);
        let size = info.size() as u64;
        let (span, content_range) = match &input.range {
            None => (0..size, None),
            Some(range) => {
                let span = range
                    .check(size)
                    .map_err(|_| S3Error::new(S3ErrorCode::InvalidRange))?;
                let content_range = format!("bytes {}-{}/{size}", span.start, span.end - 1);
                (span, Some(content_range))
            }
        };
        file.seek(io::SeekFrom::Start(span.start))
            .await
            .map_err(|e| os(&e, &real))?;
        let length = span.end - span.start;
        let body = ReaderStream::new(file.take(length));
        Ok(S3Response::new(GetObjectOutput {
            body: Some(StreamingBlob::wrap(body)),
            content_length: Some(length as i64),
            content_range,
            e_tag: Some(e_tag(&info)),
            last_modified: Some(last_modified(&info)),
            metadata: Some(described(&info)),
            accept_ranges: Some("bytes".into()),
            ..Default::default()
        }))
    }

    async fn put_object(
        &self,
        req: S3Request<PutObjectInput>,
    ) -> S3Result<S3Response<PutObjectOutput>> {
        let input = req.input;
        let mode = asked_mode(input.metadata.as_ref())?;
        let mtime_ns = asked_mtime(input.metadata.as_ref())?;
        let at = self.locate(&input.bucket, &input.key)?;
        if at.directory {
            // A "directory" object: the directory, made.
            self.beneath(at, Last::MakeDirs, move |at| {
                let at = at.map_err(refusal)?;
                if let Some(mode) = mode {
                    let mode = Mode::from_bits_truncate((mode & 0o7777) as libc::mode_t);
                    // `.` of the directory held: the directory itself, never a link.
                    fchmodat(&at.dir, ".", mode, FchmodatFlags::FollowSymlink)
                        .map_err(|errno| failed(errno, &at.real))?;
                }
                Ok(())
            })
            .await?;
            return Ok(S3Response::new(PutObjectOutput::default()));
        }
        let landing = self.prepare(at).await?;
        let (temp, file) = spool(&landing, mode, input.body).await?;
        let info = blocking(move || commit(temp, file, mode, mtime_ns)).await?;
        Ok(S3Response::new(PutObjectOutput {
            e_tag: Some(e_tag(&info)),
            ..Default::default()
        }))
    }

    async fn delete_object(
        &self,
        req: S3Request<DeleteObjectInput>,
    ) -> S3Result<S3Response<DeleteObjectOutput>> {
        let input = req.input;
        let at = self.locate(&input.bucket, &input.key)?;
        let flags = if at.directory {
            UnlinkatFlags::RemoveDir
        } else {
            UnlinkatFlags::NoRemoveDir
        };
        self.beneath(at, Last::Entry, move |at| {
            let gone = at.and_then(|at| {
                unlinkat(&at.dir, at.name.as_os_str(), flags)
                    .map_err(|errno| RemoteError::from_io(&io::Error::from(errno), Some(&at.real)))
            });
            match gone {
                Err(error) if error.errno != libc::ENOENT => Err(refusal(error)),
                _ => Ok(()),
            }
        })
        .await?;
        Ok(S3Response::new(DeleteObjectOutput::default()))
    }

    async fn list_objects_v2(
        &self,
        req: S3Request<ListObjectsV2Input>,
    ) -> S3Result<S3Response<ListObjectsV2Output>> {
        let input = req.input;
        let index = self.index(&input.bucket)?;
        let prefix = input.prefix.clone().unwrap_or_default();
        let delimiter = input.delimiter.clone().filter(|d| !d.is_empty());
        let max_keys = input.max_keys.unwrap_or(1000).clamp(0, 1000) as usize;
        let url_encoded = input
            .encoding_type
            .as_ref()
            .is_some_and(|e| e.as_str() == EncodingType::URL);
        let encode = |text: String| match url_encoded {
            true => utf8_percent_encode(&text, KEY_ESCAPES).to_string(),
            false => text,
        };
        let walked = {
            let (exports, prefix) = (Arc::clone(&self.exports), prefix.clone());
            let bucket = input.bucket.clone();
            blocking(move || {
                walk(&exports, index, &prefix).map_err(|error| match error.errno {
                    libc::ENOENT => S3Error::with_message(S3ErrorCode::NoSuchBucket, bucket),
                    _ => refusal(error),
                })
            })
            .await?
        };
        let mut listed: Vec<Listed> = Vec::new();
        for (key, info) in walked {
            let rolled = delimiter.as_deref().and_then(|d| {
                key[prefix.len()..]
                    .find(d)
                    .map(|at| key[..prefix.len() + at + d.len()].to_owned())
            });
            match rolled {
                Some(common) => {
                    if !matches!(listed.last(), Some(Listed::Prefix(p)) if *p == common) {
                        listed.push(Listed::Prefix(common));
                    }
                }
                None => listed.push(Listed::Object(key, info)),
            }
        }
        // Rolled-up prefixes and keys interleave in key order once sorted by name.
        listed.sort_by(|a, b| a.name().cmp(b.name()));
        listed.dedup_by(|a, b| a.name() == b.name());
        let marker = match (&input.continuation_token, &input.start_after) {
            (Some(token), Some(after)) => Some(token.max(after).clone()),
            (Some(token), None) => Some(token.clone()),
            (None, after) => after.clone(),
        };
        if let Some(marker) = &marker {
            listed.retain(|entry| entry.name() > marker.as_str());
        }
        let is_truncated = max_keys > 0 && listed.len() > max_keys;
        listed.truncate(max_keys);
        let next_continuation_token = is_truncated
            .then(|| listed.last().map(|e| e.name().to_owned()))
            .flatten();
        let mut contents = Vec::new();
        let mut common_prefixes = Vec::new();
        for entry in listed {
            match entry {
                Listed::Object(key, info) => contents.push(Object {
                    e_tag: Some(e_tag(&info)),
                    last_modified: Some(last_modified(&info)),
                    size: Some(info.size()),
                    key: Some(encode(key)),
                    ..Default::default()
                }),
                Listed::Prefix(prefix) => common_prefixes.push(CommonPrefix {
                    prefix: Some(encode(prefix)),
                }),
            }
        }
        Ok(S3Response::new(ListObjectsV2Output {
            key_count: Some((contents.len() + common_prefixes.len()) as i32),
            max_keys: Some(max_keys as i32),
            is_truncated: Some(is_truncated),
            contents: (!contents.is_empty()).then_some(contents),
            common_prefixes: (!common_prefixes.is_empty()).then_some(common_prefixes),
            continuation_token: input.continuation_token,
            next_continuation_token,
            delimiter: input.delimiter.map(encode),
            encoding_type: input.encoding_type,
            name: Some(input.bucket),
            prefix: input.prefix.map(encode),
            start_after: input.start_after.map(encode),
            ..Default::default()
        }))
    }

    async fn create_multipart_upload(
        &self,
        req: S3Request<CreateMultipartUploadInput>,
    ) -> S3Result<S3Response<CreateMultipartUploadOutput>> {
        let input = req.input;
        let at = self.object(&input.bucket, &input.key)?;
        let mode = asked_mode(input.metadata.as_ref())?;
        let mtime_ns = asked_mtime(input.metadata.as_ref())?;
        let landing = self.prepare(at).await?;
        let id = format!(
            "{}-{}",
            std::process::id(),
            self.next_upload.fetch_add(1, Ordering::Relaxed)
        );
        let upload = Upload {
            bucket: input.bucket.clone(),
            key: input.key.clone(),
            landing,
            mode,
            mtime_ns,
            parts: BTreeMap::new(),
        };
        self.uploads.lock().unwrap().insert(id.clone(), upload);
        Ok(S3Response::new(CreateMultipartUploadOutput {
            bucket: Some(input.bucket),
            key: Some(input.key),
            upload_id: Some(id),
            ..Default::default()
        }))
    }

    async fn upload_part(
        &self,
        req: S3Request<UploadPartInput>,
    ) -> S3Result<S3Response<UploadPartOutput>> {
        let input = req.input;
        let (landing, mode) = {
            let uploads = self.uploads.lock().unwrap();
            let upload = find(&uploads, &input.upload_id, &input.bucket, &input.key)?;
            (Arc::clone(&upload.landing), upload.mode)
        };
        let (temp, file) = spool(&landing, mode, input.body).await?;
        let size = file
            .metadata()
            .map_err(|e| os(&e, &landing.beside(&temp.name)))?
            .len();
        drop(file);
        let e_tag = format!("{:x}-{size:x}", input.part_number);
        let mut uploads = self.uploads.lock().unwrap();
        find(&uploads, &input.upload_id, &input.bucket, &input.key)?;
        let upload = uploads.get_mut(&input.upload_id).expect("found above");
        // A part sent again replaces the one before it, whose file goes.
        let part = Part {
            temp: temp.keep(),
            e_tag: e_tag.clone(),
        };
        if let Some(replaced) = upload.parts.insert(input.part_number, part) {
            upload.landing.discard(&replaced.temp);
        }
        Ok(S3Response::new(UploadPartOutput {
            e_tag: Some(ETag::Strong(e_tag)),
            ..Default::default()
        }))
    }

    async fn complete_multipart_upload(
        &self,
        req: S3Request<CompleteMultipartUploadInput>,
    ) -> S3Result<S3Response<CompleteMultipartUploadOutput>> {
        let input = req.input;
        let upload = {
            let mut uploads = self.uploads.lock().unwrap();
            find(&uploads, &input.upload_id, &input.bucket, &input.key)?;
            uploads.remove(&input.upload_id).expect("found above")
        };
        let asked = input
            .multipart_upload
            .and_then(|m| m.parts)
            .unwrap_or_default();
        match assemble(&upload, &asked).await {
            Ok(info) => Ok(S3Response::new(CompleteMultipartUploadOutput {
                bucket: Some(input.bucket),
                key: Some(input.key),
                e_tag: Some(e_tag(&info)),
                ..Default::default()
            })),
            Err(error) => {
                // A completion that failed leaves the upload as it was, to be completed again.
                self.uploads.lock().unwrap().insert(input.upload_id, upload);
                Err(error)
            }
        }
    }

    async fn abort_multipart_upload(
        &self,
        req: S3Request<AbortMultipartUploadInput>,
    ) -> S3Result<S3Response<AbortMultipartUploadOutput>> {
        let input = req.input;
        let mut uploads = self.uploads.lock().unwrap();
        find(&uploads, &input.upload_id, &input.bucket, &input.key)?;
        // Dropping the upload removes its parts.
        uploads.remove(&input.upload_id);
        Ok(S3Response::new(AbortMultipartUploadOutput::default()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buckets_are_export_indices() {
        assert_eq!(bucket_index("e0"), Some(0));
        assert_eq!(bucket_index("e12"), Some(12));
        for bad in ["e", "e01", "x0", "e-1", "E0", "e0a"] {
            assert_eq!(bucket_index(bad), None, "{bad}");
        }
    }

    #[test]
    fn landing_files_are_recognised() {
        assert!(is_landing("a.txt.hmz-12-3.tmp"));
        assert!(!is_landing("a.txt.tmp"));
        assert!(!is_landing("a.hmz-x-3.tmp"));
        assert!(!is_landing("a.hmz-12.tmp"));
    }
}
