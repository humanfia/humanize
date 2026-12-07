//! File content between nodes as S3, served over this anchor's exports.
//!
//! Requests are path-style and unsigned: the carrier the HTTP/2 connection runs on is already
//! authenticated, so [`s3s`] runs with no `S3Auth`. Bucket `eN` is the `N`th export in the
//! order the [`ExportTable`] holds them (the order a hello lists them), and a key is a path
//! below that export. Every key is resolved through the table, so the export list stays this
//! machine's authorisation boundary: a key that climbs out of its bucket is `AccessDenied`.
//!
//! Content lands as the anchor's `write` does: on a sibling `<real>.hmz-<pid>-<n>.tmp` renamed
//! over the target, a symbolic link at the target followed, missing parents made, and the mode
//! taken from `x-amz-meta-mode` (the decimal `st_mode`) or else kept from the file it replaces.
//! A multipart upload keeps each part on a temporary sibling of its own until it completes; an
//! aborted upload, or one still open when the connection goes, leaves the target untouched.
//! `HeadObject` and `GetObject` report `x-amz-meta-mode` and `x-amz-meta-mtime-ns` (decimal),
//! and an error the operating system gave carries its errno in the header `x-errno`.

use std::collections::{BTreeMap, HashMap};
use std::fs as stdfs;
use std::io;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, UNIX_EPOCH};

use bytes::Bytes;
use futures_util::StreamExt;
use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
use s3s::dto::*;
use s3s::service::{S3Service, S3ServiceBuilder};
use s3s::validation::NameValidation;
use s3s::{S3, S3Error, S3ErrorCode, S3Request, S3Response, S3Result};
use tokio::fs;
use tokio::io::{AsyncReadExt, AsyncSeekExt, AsyncWriteExt};
use tokio_util::io::ReaderStream;

use crate::anchor::ExportTable;
use crate::anchor::exports::normalise;
use crate::anchor::fsops::{landing, parent_of, sibling_temp};
use crate::proto::json::from_os;
use crate::proto::{RemoteError, path_within};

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
    exports: ExportTable,
    uploads: Mutex<HashMap<String, Upload>>,
    next_upload: AtomicU64,
}

/// A multipart upload: where it lands, and the parts sent so far, each on a temporary file.
struct Upload {
    bucket: String,
    key: String,
    real: PathBuf,
    mode: Option<u32>,
    parts: BTreeMap<i32, Part>,
}

struct Part {
    temp: PathBuf,
    e_tag: String,
}

impl Drop for Upload {
    /// An upload forgotten (completed, aborted, or left open as the connection went) leaves
    /// no part behind.
    fn drop(&mut self) {
        for part in self.parts.values() {
            let _ = stdfs::remove_file(&part.temp);
        }
    }
}

/// A temporary file that is removed unless it was renamed into place.
struct Temp {
    path: PathBuf,
    kept: bool,
}

impl Temp {
    fn new(path: PathBuf) -> Temp {
        Temp { path, kept: false }
    }

    /// Gives the file up: whoever holds the path now removes it.
    fn keep(mut self) -> PathBuf {
        self.kept = true;
        std::mem::take(&mut self.path)
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        if !self.kept {
            let _ = stdfs::remove_file(&self.path);
        }
    }
}

impl AnchorS3 {
    pub fn new(exports: ExportTable) -> AnchorS3 {
        AnchorS3 {
            exports,
            uploads: Mutex::new(HashMap::new()),
            next_upload: AtomicU64::new(0),
        }
    }

    /// The virtual path of the export bucket `name` stands for.
    fn bucket(&self, name: &str) -> S3Result<&str> {
        bucket_index(name)
            .and_then(|i| self.exports.exports().get(i))
            .map(|e| e.virtual_path.as_str())
            .ok_or_else(|| S3Error::with_message(S3ErrorCode::NoSuchBucket, name.to_owned()))
    }

    /// The real path `key` names in bucket `bucket`, resolved through the export table.
    fn locate(&self, bucket: &str, key: &str) -> S3Result<PathBuf> {
        let root = self.bucket(bucket)?;
        let joined = format!("{}/{key}", root.trim_end_matches('/'));
        let path =
            normalise(&joined).map_err(|why| refusal(RemoteError::new(libc::EINVAL, why)))?;
        // A key names something below its bucket, never the bucket's own directory.
        if path_within(&path, root, self.exports.fold_case()).is_none_or(|b| b.is_empty()) {
            return Err(refusal(
                RemoteError::new(libc::EACCES, "key is outside its bucket").with_filename(key),
            ));
        }
        self.exports.resolve(&path).map_err(refusal)
    }

    /// The real directory of bucket `bucket`.
    fn root(&self, bucket: &str) -> S3Result<PathBuf> {
        let root = self.bucket(bucket)?;
        self.exports.resolve(root).map_err(refusal)
    }

    /// Where a write of `key` lands, with the directories above it made.
    async fn prepare(&self, bucket: &str, key: &str) -> S3Result<PathBuf> {
        let real = landing(self.locate(bucket, key)?);
        let parent = parent_of(&real);
        fs::create_dir_all(&parent)
            .await
            .map_err(|e| os(&e, &parent))?;
        Ok(real)
    }
}

/// An S3 error for what this machine refused, its errno in `x-errno`.
fn refusal(error: RemoteError) -> S3Error {
    let code = match error.errno {
        libc::ENOENT | libc::ENOTDIR | libc::EISDIR => S3ErrorCode::NoSuchKey,
        libc::EACCES | libc::EPERM => S3ErrorCode::AccessDenied,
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

/// An `io::Error` about `path` as an S3 error.
fn os(error: &io::Error, path: &Path) -> S3Error {
    refusal(RemoteError::from_io(
        error,
        Some(&from_os(path.as_os_str())),
    ))
}

fn mtime_ns(info: &stdfs::Metadata) -> i64 {
    info.mtime() * 1_000_000_000 + info.mtime_nsec()
}

/// A validator that changes whenever the file is replaced or rewritten.
fn e_tag(info: &stdfs::Metadata) -> ETag {
    ETag::Strong(format!(
        "{:x}-{:x}-{:x}",
        info.ino(),
        info.len(),
        mtime_ns(info)
    ))
}

fn last_modified(info: &stdfs::Metadata) -> Timestamp {
    let ns = mtime_ns(info);
    let when = if ns >= 0 {
        UNIX_EPOCH + Duration::from_nanos(ns as u64)
    } else {
        UNIX_EPOCH - Duration::from_nanos(ns.unsigned_abs())
    };
    Timestamp::from(when)
}

/// The `x-amz-meta-*` a file is described by.
fn described(info: &stdfs::Metadata) -> Metadata {
    let mut meta = Metadata::new();
    meta.insert("mode".into(), info.mode().to_string());
    meta.insert("mtime-ns".into(), mtime_ns(info).to_string());
    meta
}

/// The mode `x-amz-meta-mode` asks for, if any.
fn asked_mode(meta: Option<&Metadata>) -> S3Result<Option<u32>> {
    let Some(text) = meta.and_then(|m| m.get("mode")) else {
        return Ok(None);
    };
    text.parse::<u32>().map(Some).map_err(|_| {
        S3Error::with_message(
            S3ErrorCode::InvalidArgument,
            format!("x-amz-meta-mode must be a decimal mode, got {text:?}"),
        )
    })
}

/// A file that is a file (a link followed), else `NoSuchKey`.
async fn file_info(real: &Path) -> S3Result<stdfs::Metadata> {
    let info = fs::metadata(real).await.map_err(|e| os(&e, real))?;
    if info.is_dir() {
        return Err(refusal(
            RemoteError::new(libc::EISDIR, "Is a directory")
                .with_filename(from_os(real.as_os_str())),
        ));
    }
    Ok(info)
}

/// Writes `body` to a fresh temporary sibling of `real`.
async fn spool(real: &Path, body: Option<StreamingBlob>) -> S3Result<Temp> {
    let temp = Temp::new(sibling_temp(real));
    let mut file = fs::File::create(&temp.path)
        .await
        .map_err(|e| os(&e, &temp.path))?;
    if let Some(mut body) = body {
        while let Some(chunk) = body.next().await {
            let chunk: Bytes = chunk
                .map_err(|e| S3Error::with_message(S3ErrorCode::IncompleteBody, e.to_string()))?;
            file.write_all(&chunk)
                .await
                .map_err(|e| os(&e, &temp.path))?;
        }
    }
    file.flush().await.map_err(|e| os(&e, &temp.path))?;
    Ok(temp)
}

/// Gives `temp` the mode asked for (else that of the file it replaces) and renames it over
/// `real`; returns what `real` now is.
async fn commit(temp: Temp, real: &Path, mode: Option<u32>) -> S3Result<stdfs::Metadata> {
    let mode = match mode {
        Some(mode) => Some(mode),
        None => fs::metadata(real).await.ok().map(|i| i.mode()),
    };
    if let Some(mode) = mode {
        fs::set_permissions(&temp.path, stdfs::Permissions::from_mode(mode & 0o7777))
            .await
            .map_err(|e| os(&e, &temp.path))?;
    }
    fs::rename(&temp.path, real)
        .await
        .map_err(|e| os(&e, &temp.path))?;
    temp.keep();
    fs::metadata(real).await.map_err(|e| os(&e, real))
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

/// Every file below `root` whose key could start with `prefix`, keyed by its path below
/// `root`. A directory is walked, never listed; a link to a directory is neither.
fn walk(root: &Path, prefix: &str) -> io::Result<Vec<(String, stdfs::Metadata)>> {
    let mut found = Vec::new();
    let mut pending = vec![(root.to_path_buf(), String::new())];
    while let Some((dir, above)) = pending.pop() {
        let entries = match stdfs::read_dir(&dir) {
            Ok(entries) => entries,
            // What vanished or cannot be read below the bucket is left out, not fatal.
            Err(_) if dir != root => continue,
            Err(e) => return Err(e),
        };
        for entry in entries {
            let Ok(entry) = entry else { continue };
            let Ok(name) = entry.file_name().into_string() else {
                continue;
            };
            let key = format!("{above}{name}");
            let Ok(kind) = entry.file_type() else {
                continue;
            };
            if kind.is_dir() {
                let below = format!("{key}/");
                if below.starts_with(prefix) || prefix.starts_with(&below) {
                    pending.push((entry.path(), below));
                }
                continue;
            }
            if !key.starts_with(prefix) || is_landing(&name) {
                continue;
            }
            match stdfs::metadata(entry.path()) {
                Ok(info) if info.is_file() => found.push((key, info)),
                _ => {}
            }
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
async fn assemble(upload: &Upload, asked: &[CompletedPart]) -> S3Result<stdfs::Metadata> {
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
    let temp = Temp::new(sibling_temp(&upload.real));
    let mut out = fs::File::create(&temp.path)
        .await
        .map_err(|e| os(&e, &temp.path))?;
    for part in order {
        let mut from = fs::File::open(part).await.map_err(|e| os(&e, part))?;
        tokio::io::copy(&mut from, &mut out)
            .await
            .map_err(|e| os(&e, &temp.path))?;
    }
    out.flush().await.map_err(|e| os(&e, &temp.path))?;
    drop(out);
    commit(temp, &upload.real, upload.mode).await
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
    Object(String, stdfs::Metadata),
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
        self.bucket(&req.input.bucket)?;
        Ok(S3Response::new(HeadBucketOutput::default()))
    }

    async fn head_object(
        &self,
        req: S3Request<HeadObjectInput>,
    ) -> S3Result<S3Response<HeadObjectOutput>> {
        let real = self.locate(&req.input.bucket, &req.input.key)?;
        let info = file_info(&real).await?;
        Ok(S3Response::new(HeadObjectOutput {
            content_length: Some(info.len() as i64),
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
        let real = self.locate(&input.bucket, &input.key)?;
        let mut file = fs::File::open(&real).await.map_err(|e| os(&e, &real))?;
        let info = file.metadata().await.map_err(|e| os(&e, &real))?;
        if info.is_dir() {
            return Err(refusal(
                RemoteError::new(libc::EISDIR, "Is a directory").with_filename(&input.key),
            ));
        }
        let size = info.len();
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
        if input.key.ends_with('/') {
            // A "directory" object: the directory, made.
            let real = self.locate(&input.bucket, &input.key)?;
            fs::create_dir_all(&real).await.map_err(|e| os(&e, &real))?;
            if let Some(mode) = mode {
                fs::set_permissions(&real, stdfs::Permissions::from_mode(mode & 0o7777))
                    .await
                    .map_err(|e| os(&e, &real))?;
            }
            return Ok(S3Response::new(PutObjectOutput::default()));
        }
        let real = self.prepare(&input.bucket, &input.key).await?;
        let temp = spool(&real, input.body).await?;
        let info = commit(temp, &real, mode).await?;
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
        let real = self.locate(&input.bucket, &input.key)?;
        let gone = if input.key.ends_with('/') {
            fs::remove_dir(&real).await
        } else {
            fs::remove_file(&real).await
        };
        match gone {
            Ok(()) => {}
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(os(&e, &real)),
        }
        Ok(S3Response::new(DeleteObjectOutput::default()))
    }

    async fn list_objects_v2(
        &self,
        req: S3Request<ListObjectsV2Input>,
    ) -> S3Result<S3Response<ListObjectsV2Output>> {
        let input = req.input;
        let root = self.root(&input.bucket)?;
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
            let (from, prefix) = (root.clone(), prefix.clone());
            tokio::task::spawn_blocking(move || walk(&from, &prefix))
                .await
                .map_err(|e| S3Error::with_message(S3ErrorCode::InternalError, e.to_string()))?
                .map_err(|e| match e.kind() {
                    io::ErrorKind::NotFound => {
                        S3Error::with_message(S3ErrorCode::NoSuchBucket, input.bucket.clone())
                    }
                    _ => os(&e, &root),
                })?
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
                    size: Some(info.len() as i64),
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
        let mode = asked_mode(input.metadata.as_ref())?;
        let real = self.prepare(&input.bucket, &input.key).await?;
        let id = format!(
            "{}-{}",
            std::process::id(),
            self.next_upload.fetch_add(1, Ordering::Relaxed)
        );
        let upload = Upload {
            bucket: input.bucket.clone(),
            key: input.key.clone(),
            real,
            mode,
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
        let real = {
            let uploads = self.uploads.lock().unwrap();
            find(&uploads, &input.upload_id, &input.bucket, &input.key)?
                .real
                .clone()
        };
        let temp = spool(&real, input.body).await?;
        let size = fs::metadata(&temp.path)
            .await
            .map_err(|e| os(&e, &temp.path))?
            .len();
        let e_tag = format!("{:x}-{size:x}", input.part_number);
        let mut uploads = self.uploads.lock().unwrap();
        find(&uploads, &input.upload_id, &input.bucket, &input.key)?;
        let upload = uploads.get_mut(&input.upload_id).expect("found above");
        // A part sent again replaces the one before it; dropping that one removes its file.
        upload.parts.insert(
            input.part_number,
            Part {
                temp: temp.keep(),
                e_tag: e_tag.clone(),
            },
        );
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
