//! The files of the machine [`super::fake`] stands in for.

use std::collections::{BTreeMap, HashMap};

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};

use crate::seam::Failure;

#[derive(Debug, Clone)]
enum Node {
    Dir,
    File(Vec<u8>),
    Link(String),
}

struct Held {
    node: Node,
    mode: u32,
    /// The nanosecond it was last changed at, counting from the first change.
    mtime_ns: i64,
}

/// Everything a machine holds, by its path there.
pub struct Files {
    held: BTreeMap<String, Held>,
    /// What is written of each path and not landed yet.
    pending: HashMap<String, Vec<u8>>,
    changes: i64,
}

impl Default for Files {
    fn default() -> Self {
        let mut made = Self {
            held: BTreeMap::new(),
            pending: HashMap::new(),
            changes: 0,
        };
        made.lands("/", Node::Dir, 0o755);
        made
    }
}

/// What an operating system refuses with.
pub fn bad(errno: i32, path: &str) -> Failure {
    let said = nix::errno::Errno::from_raw(errno).desc();
    Failure {
        code: Some(409),
        ..Failure::new("EnvError", said)
    }
    .with("errno", errno.into())
    .with("strerror", said.into())
    .with("filename", path.into())
}

fn above(path: &str) -> &str {
    match path.rfind('/') {
        None | Some(0) => "/",
        Some(at) => &path[..at],
    }
}

fn beneath<'a>(path: &'a str, dir: &str) -> Option<&'a str> {
    let rest = path.strip_prefix(dir.trim_end_matches('/'))?;
    rest.strip_prefix('/').filter(|rest| !rest.is_empty())
}

impl Files {
    fn lands(&mut self, path: &str, node: Node, mode: u32) {
        self.changes += 1;
        let mtime_ns = self.changes;
        let held = Held {
            node,
            mode,
            mtime_ns,
        };
        self.held.insert(path.to_owned(), held);
    }

    pub fn puts(&mut self, path: &str, data: &[u8]) {
        self.makes(above(path));
        self.lands(path, Node::File(data.to_vec()), 0o644);
    }

    pub fn makes(&mut self, path: &str) {
        if !self.held.contains_key(path) {
            self.makes(above(path));
            self.lands(path, Node::Dir, 0o755);
        }
    }

    pub fn holds(&self, path: &str) -> Option<Vec<u8>> {
        match &self.held.get(self.followed(path).ok()?)?.node {
            Node::File(data) => Some(data.clone()),
            _ => None,
        }
    }

    /// Where a path leads once the links at its end are followed.
    fn followed<'a>(&'a self, path: &'a str) -> Result<&'a str, Failure> {
        let mut at = path;
        for _ in 0..8 {
            match self.held.get(at).map(|one| &one.node) {
                Some(Node::Link(to)) => at = to,
                _ => return Ok(at),
            }
        }
        Err(bad(libc::ELOOP, path))
    }

    fn at(&self, path: &str) -> Result<&Held, Failure> {
        self.held.get(path).ok_or_else(|| bad(libc::ENOENT, path))
    }

    fn told(&self, path: &str) -> Result<Value, Failure> {
        let held = self.at(path)?;
        let (kind, size) = match &held.node {
            Node::Dir => ("dir", 0),
            Node::File(data) => ("file", data.len()),
            Node::Link(to) => ("link", to.len()),
        };
        let mut said = json!({
            "kind": kind, "size": size, "mode": held.mode, "mtime_ns": held.mtime_ns,
        });
        if let Node::Link(to) = &held.node {
            said["target"] = to.as_str().into();
        }
        Ok(said)
    }

    fn within(&self, dir: &str) -> Vec<String> {
        let within = self.held.keys().filter_map(|one| beneath(one, dir));
        let names = within.filter(|one| !one.contains('/'));
        names.map(str::to_owned).collect()
    }

    /// Carries out one of the `fs.*` methods, its paths the machine's own.
    pub fn does(&mut self, does: &str, params: &Value) -> Result<Value, Failure> {
        let text = |name: &str| params[name].as_str().unwrap_or_default().to_owned();
        let path = text("path");
        let mode = params["mode"].as_u64().map(|mode| mode as u32 & 0o7777);
        match does {
            "stat" => return self.told(&path),
            "listdir" => return self.lists(&path),
            "read" => return self.reads(&path, params),
            "write" => return self.writes(&path, mode, params),
            "mkdir" => {
                let parents = params["parents"] == true;
                match self.held.get(&path).map(|one| &one.node) {
                    Some(Node::Dir) if parents => {}
                    Some(_) => return Err(bad(libc::EEXIST, &path)),
                    None if parents => self.makes(&path),
                    None => {
                        self.at(above(&path))?;
                        self.lands(&path, Node::Dir, mode.unwrap_or(0o755));
                    }
                }
            }
            "rmdir" | "unlink" => {
                let dir = matches!(self.at(&path)?.node, Node::Dir);
                match (does, dir) {
                    ("rmdir", false) => return Err(bad(libc::ENOTDIR, &path)),
                    ("unlink", true) => return Err(bad(libc::EISDIR, &path)),
                    _ if !self.within(&path).is_empty() => {
                        return Err(bad(libc::ENOTEMPTY, &path));
                    }
                    _ => self.held.remove(&path),
                };
            }
            "rename" => {
                let (from, to) = (text("src"), text("dst"));
                self.at(&from)?;
                if params["replace"] == false && self.held.contains_key(&to) {
                    return Err(bad(libc::EEXIST, &to));
                }
                let all: Vec<_> = self.held.keys().cloned().collect();
                for one in all {
                    let moved = match beneath(&one, &from) {
                        Some(rest) => format!("{to}/{rest}"),
                        None if one == from => to.clone(),
                        None => continue,
                    };
                    if let Some(held) = self.held.remove(&one) {
                        self.held.insert(moved, held);
                    }
                }
            }
            "symlink" => {
                if self.held.contains_key(&path) {
                    return Err(bad(libc::EEXIST, &path));
                }
                self.lands(&path, Node::Link(text("target")), 0o777);
            }
            "chmod" => {
                self.at(&path)?;
                if let (Some(held), Some(mode)) = (self.held.get_mut(&path), mode) {
                    held.mode = mode;
                }
            }
            _ => return Err(bad(libc::ENOSYS, &path)),
        }
        Ok(json!({}))
    }

    fn lists(&self, path: &str) -> Result<Value, Failure> {
        let held = self.at(path)?;
        if !matches!(held.node, Node::Dir) {
            return Err(bad(libc::ENOTDIR, path));
        }
        let entry = |name: String| {
            let mut said = self.told(&format!("{}/{name}", path.trim_end_matches('/')))?;
            said["name"] = name.into();
            Ok(said)
        };
        let entries: Result<Vec<_>, Failure> = self.within(path).into_iter().map(entry).collect();
        Ok(json!({ "entries": entries?, "mode": held.mode, "mtime_ns": held.mtime_ns }))
    }

    fn reads(&self, path: &str, params: &Value) -> Result<Value, Failure> {
        let at = self.at(self.followed(path)?)?;
        let Node::File(data) = &at.node else {
            return Err(bad(libc::EISDIR, path));
        };
        let number = |name: &str| params[name].as_u64().map(|one| one as usize);
        let from = number("offset").unwrap_or(0).min(data.len());
        let length = number("length").unwrap_or(super::CHUNK).min(super::CHUNK);
        let to = data.len().min(from + length);
        Ok(json!({
            "data": STANDARD.encode(&data[from..to]), "eof": to == data.len(),
            "size": data.len(), "mode": at.mode, "mtime_ns": at.mtime_ns,
        }))
    }

    fn writes(&mut self, path: &str, mode: Option<u32>, params: &Value) -> Result<Value, Failure> {
        let some = params["data"].as_str().unwrap_or_default();
        let some = STANDARD.decode(some).unwrap_or_default();
        let offset = params["offset"].as_u64().unwrap_or_default() as usize;
        let mut whole = self.pending.remove(path).unwrap_or_default();
        whole.truncate(if offset == 0 { 0 } else { whole.len() });
        if whole.len() != offset {
            let why = format!("Write at {}.", whole.len());
            return Err(Failure {
                code: Some(409),
                ..Failure::new("EnvError", why)
            });
        }
        whole.extend(some);
        let size = whole.len();
        if params["eof"] == false {
            self.pending.insert(path.to_owned(), whole);
            return Ok(json!({ "size": size }));
        }
        let to = self.followed(path)?.to_owned();
        let before = self.held.get(&to);
        if before.is_some_and(|one| matches!(one.node, Node::Dir)) {
            return Err(bad(libc::EISDIR, path));
        }
        let mode = mode.or(before.map(|one| one.mode)).unwrap_or(0o644);
        self.makes(above(&to));
        self.lands(&to, Node::File(whole), mode);
        Ok(json!({ "size": size }))
    }
}
