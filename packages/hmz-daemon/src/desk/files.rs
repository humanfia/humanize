//! The files of an environment, listed, read in chunks, written, moved and removed.

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::OwnedMutexGuard;

use super::{
    Answered, Desk, Env, PATIENCE, data, decoded, encoded, int, is_under, joined, members, named,
    no, normal, path,
};
use crate::seam::Failure;
use crate::seam::env::{Entry, EntryKind};
use crate::session::lock;

/// The most of a file one `env.read` answers, in bytes.
const MOST: usize = 1 << 20;
/// How much of the files read is kept, in bytes, for reading the same one again in chunks: a
/// file larger than that is read where it is.
const KEPT: usize = 128 << 20;
/// How many etags of files too large to keep are.
const ETAGS: usize = 64;
/// How many links are followed from a path to the file it is read as, as many as Linux follows.
const HOPS: usize = 40;

const RANGE: &str = include_str!("range.sh");

/// Which file, and as it stood: the environment's id, the path, when it changed and its size.
#[derive(Clone, PartialEq)]
struct Key {
    env: String,
    path: String,
    mtime: u64,
    size: u64,
}

impl Key {
    fn of(env: &Env, path: &str, found: &Entry) -> Self {
        Self {
            env: env.id.clone(),
            path: path.to_owned(),
            mtime: found.mtime.to_bits(),
            size: found.size,
        }
    }
}

/// A file's bytes and its etag.
type Whole = (Arc<Vec<u8>>, String);

/// The files read lately, the oldest first.
#[derive(Default)]
pub(super) struct Kept(Mutex<Held>);

#[derive(Default)]
struct Held {
    files: VecDeque<(Key, Whole)>,
    size: usize,
    /// The etag of each file too large to keep.
    etags: VecDeque<(Key, String)>,
}

impl Held {
    fn drops(&mut self, gone: impl Fn(&Key) -> bool) {
        self.files.retain(|one| !gone(&one.0));
        self.size = self.files.iter().map(|one| one.1.0.len()).sum();
    }
}

impl Kept {
    fn get(&self, key: &Key) -> Option<Whole> {
        let mut held = lock(&self.0);
        let at = held.files.iter().position(|one| one.0 == *key)?;
        let hit = held.files.remove(at)?;
        let whole = hit.1.clone();
        held.files.push_back(hit);
        Some(whole)
    }

    fn keep(&self, key: Key, whole: Whole) {
        let mut held = lock(&self.0);
        held.drops(|one| one.env == key.env && one.path == key.path);
        if whole.0.len() > KEPT {
            return;
        }
        held.size += whole.0.len();
        held.files.push_back((key, whole));
        while held.size > KEPT {
            let gone = held.files.pop_front().expect("something is kept");
            held.size -= gone.1.0.len();
        }
    }

    /// Lets go of a path, and of what is under it.
    fn forget(&self, env: &Env, path: &str) {
        lock(&self.0).drops(|one| one.env == env.id && is_under(&one.path, path));
    }

    /// Lets go of what is kept of an environment.
    pub fn drops(&self, env: &str) {
        let mut held = lock(&self.0);
        held.drops(|one| one.env == env);
        held.etags.retain(|one| one.0.env != env);
    }

    fn etag(&self, key: &Key) -> Option<String> {
        let held = lock(&self.0);
        let found = held.etags.iter().find(|one| one.0 == *key);
        found.map(|one| one.1.clone())
    }

    fn keep_etag(&self, key: Key, etag: String) {
        let mut held = lock(&self.0);
        held.etags.push_back((key, etag));
        if held.etags.len() > ETAGS {
            held.etags.pop_front();
        }
    }
}

fn entry(one: &Entry) -> Map<String, Value> {
    let mut said = members(json!({
        "name": one.name, "kind": one.kind.as_str(), "size": one.size, "mtime": one.mtime,
    }));
    if let Some(target) = &one.target {
        said.insert("target".into(), json!(target));
    }
    said
}

/// What a path is refused with where nothing is there: in the words it was said in.
fn missing(path: &str) -> impl Fn(Failure) -> Failure {
    move |why| match why.kind.as_str() {
        "EnvFileNotFound" => Failure {
            kind: why.kind,
            ..no(format!("No such file: {path}"))
        },
        _ => why,
    }
}

async fn etag_of(data: Arc<Vec<u8>>) -> String {
    let digest = tokio::task::spawn_blocking(move || Sha256::digest(data.as_slice()));
    hex::encode(digest.await.expect("hashing does not fail"))
}

/// One chunk of a file.
struct Chunk {
    part: Vec<u8>,
    etag: String,
    size: u64,
    mtime: f64,
}

/// The directory a path is in, as a link in it is told from.
fn above(path: &str) -> &str {
    match path.rsplit_once('/') {
        Some(("", _)) => "/",
        Some((above, _)) => above,
        None => "",
    }
}

impl Env {
    /// A path as an absolute one, the home it is under asked of its machine.
    async fn whereabouts(&self, path: &str) -> Result<String, Failure> {
        let at = named(self.driver.workdir(), path);
        let Some(rest) = at.strip_prefix('~').filter(|_| self.has("shell")) else {
            return Ok(normal(&at));
        };
        let known = lock(&self.home).clone();
        let home = match known {
            Some(home) => home,
            None => {
                let ran = self.runs(r#"printf %s "$HOME""#, &[]).await?;
                if !ran.stdout.starts_with('/') {
                    return Ok(normal(&at));
                }
                lock(&self.home).insert(ran.stdout).clone()
            }
        };
        Ok(normal(&format!("{home}{rest}")))
    }

    async fn looks_at(&self, path: &str, at: &str) -> Result<Entry, Failure> {
        let found = self.on(self.driver.stat(at), PATIENCE).await;
        found.map_err(missing(path))
    }

    /// The entry of the file a path is read and written as: where a link leads.
    async fn file(&self, path: &str) -> Result<Entry, Failure> {
        let mut at = named(self.driver.workdir(), path);
        let mut found = self.looks_at(path, &at).await?;
        for _ in 0..HOPS {
            let Some(target) = found
                .target
                .clone()
                .filter(|_| found.kind == EntryKind::Link)
            else {
                break;
            };
            at = joined(above(&at), &target);
            found = self.looks_at(path, &at).await?;
        }
        Ok(found)
    }

    /// Waits for whoever is writing a file to be done, and has it to itself until let go of. Two
    /// names that a link makes one file are two here.
    async fn writes(&self, at: &str) -> Result<OwnedMutexGuard<()>, Failure> {
        let file = {
            let mut writing = lock(&self.writing);
            writing.retain(|_, one| one.strong_count() > 0);
            let held = writing.entry(normal(at)).or_default();
            held.upgrade().unwrap_or_else(|| {
                let made = Arc::default();
                *held = Arc::downgrade(&made);
                made
            })
        };
        self.on(async { Ok(file.lock_owned().await) }, PATIENCE)
            .await
    }

    /// One chunk of a file too large to keep, read where it is, with its etag the once.
    async fn ranged(
        &self,
        kept: &Kept,
        path: &str,
        found: &Entry,
        offset: usize,
        length: usize,
    ) -> Result<Chunk, Failure> {
        if !self.has("shell") {
            return Err(no(format!("{path} is too large to read here")));
        }
        let at = named(self.driver.workdir(), path);
        let key = Key::of(self, &at, found);
        let known = kept.etag(&key);
        let (from, most) = (offset.to_string(), length.to_string());
        let asks = if known.is_some() { "0" } else { "1" };
        let ran = self.runs(RANGE, &[&at, &from, &most, asks]).await?;
        let unread = || match ran.stderr.trim() {
            "" => no(format!("{path} could not be read")),
            why => no(why),
        };
        let (etag, part) = ran.stdout.split_once(".\n").ok_or_else(unread)?;
        let etag = match known {
            Some(etag) => etag,
            None if etag.trim().len() == 64 => {
                kept.keep_etag(key, etag.trim().to_owned());
                etag.trim().to_owned()
            }
            None => return Err(unread()),
        };
        let part: String = part.split_ascii_whitespace().collect();
        Ok(Chunk {
            part: decoded(&part).ok_or_else(unread)?,
            etag,
            size: found.size,
            mtime: found.mtime,
        })
    }

    /// One chunk of a file, read whole once for all of them while it stays as it is.
    async fn chunk(
        &self,
        kept: &Kept,
        path: &str,
        offset: usize,
        length: usize,
    ) -> Result<Chunk, Failure> {
        let found = self.file(path).await?;
        if found.kind == EntryKind::Dir {
            return Err(no(format!("{path} is a directory")));
        }
        if found.size > KEPT as u64 {
            return self.ranged(kept, path, &found, offset, length).await;
        }
        let at = named(self.driver.workdir(), path);
        let key = Key::of(self, &at, &found);
        let (data, etag) = match kept.get(&key) {
            Some(whole) => whole,
            None => {
                let read = self.on(self.driver.read(&at), PATIENCE).await;
                let data = Arc::new(read.map_err(missing(path))?);
                let whole = (data.clone(), etag_of(data.clone()).await);
                if data.len() as u64 == found.size {
                    kept.keep(key, whole.clone());
                }
                whole
            }
        };
        let from = offset.min(data.len());
        Ok(Chunk {
            part: data[from..from.saturating_add(length).min(data.len())].to_vec(),
            etag,
            size: data.len() as u64,
            mtime: found.mtime,
        })
    }
}

impl Desk {
    pub(super) async fn list(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let at = named(env.driver.workdir(), path);
        let found = env.on(env.driver.list(&at), PATIENCE).await;
        let mut found = found.map_err(missing(path))?;
        found.sort_by(|a, b| {
            let is_file = |one: &Entry| one.kind != EntryKind::Dir;
            (is_file(a), &a.name).cmp(&(is_file(b), &b.name))
        });
        let entries: Vec<_> = found.iter().map(entry).collect();
        let whole = env.whereabouts(path).await?;
        Ok(members(json!({"path": whole, "entries": entries})))
    }

    pub(super) async fn stat(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let at = named(env.driver.workdir(), path);
        let found = env.looks_at(path, &at).await?;
        let mut answer = members(json!({"path": env.whereabouts(path).await?}));
        answer.extend(entry(&found));
        Ok(answer)
    }

    pub(super) async fn read(&self, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let offset = int(said, "offset", 0)?.max(0) as usize;
        let length = int(said, "length", MOST as i64)?.clamp(0, MOST as i64) as usize;
        let chunk = env.chunk(&self.files, path, offset, length).await?;
        Ok(members(json!({
            "data": encoded(&chunk.part), "size": chunk.size, "mtime": chunk.mtime,
            "etag": chunk.etag,
            "eof": offset.saturating_add(chunk.part.len()) as u64 >= chunk.size,
        })))
    }

    pub(super) async fn write(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let data = Arc::new(data(said)?);
        let at = named(env.driver.workdir(), path);
        let _alone = env.writes(&at).await?;
        if let Some(expected) = said.get("if_match").filter(|one| !one.is_null()) {
            let etag = match env.chunk(&self.files, path, 0, 0).await {
                Ok(chunk) => chunk.etag,
                Err(why) if why.kind == "EnvFileNotFound" => String::new(),
                Err(why) => return Err(why),
            };
            if *expected != json!(etag) {
                return Err(no(format!("{path} changed since you read it.")));
            }
        }
        env.on(env.driver.write(&at, &data), PATIENCE).await?;
        let found = env.file(path).await?;
        let etag = etag_of(data.clone()).await;
        let (size, mtime) = (data.len() as u64, found.mtime);
        let key = Key {
            size,
            ..Key::of(&env, &at, &found)
        };
        self.files.keep(key, (data, etag.clone()));
        self.used(&env, by, "wrote", Some(path));
        Ok(members(json!({"etag": etag, "size": size, "mtime": mtime})))
    }

    pub(super) async fn mkdir(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let at = named(env.driver.workdir(), path);
        env.on(env.driver.mkdir(&at), PATIENCE).await?;
        self.used(&env, by, "made", Some(path));
        Ok(Map::new())
    }

    pub(super) async fn rename(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let to = said.get("to").and_then(Value::as_str).unwrap_or("");
        if to.is_empty() {
            return Err(no("where to rename it to is said"));
        }
        let workdir = env.driver.workdir();
        let (from, to) = (named(workdir, path), named(workdir, to));
        let moved = env.on(env.driver.rename(&from, &to), PATIENCE).await;
        moved.map_err(missing(path))?;
        self.files.forget(&env, &from);
        self.files.forget(&env, &to);
        self.used(&env, by, "renamed", Some(path));
        Ok(Map::new())
    }

    pub(super) async fn remove(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        env.needs("files")?;
        let path = path(said)?;
        let at = named(env.driver.workdir(), path);
        let gone = env.on(env.driver.remove(&at), PATIENCE).await;
        gone.map_err(missing(path))?;
        self.files.forget(&env, &at);
        self.used(&env, by, "removed", Some(path));
        Ok(Map::new())
    }
}
