//! Paths on any machine, as text: no disk is looked at.

/// The parts of a path: `/` first where it is absolute, and no `.`.
fn parts(path: &str) -> impl Iterator<Item = &str> {
    let root = path.starts_with('/').then_some("/");
    let within = path.split('/').filter(|one| !matches!(*one, "" | "."));
    root.into_iter().chain(within)
}

fn spelled<'a>(parts: impl IntoIterator<Item = &'a str>) -> String {
    let mut said = String::new();
    for one in parts {
        if !said.is_empty() && !said.ends_with('/') {
            said.push('/');
        }
        said.push_str(one);
    }
    if said.is_empty() {
        said.push('.');
    }
    said
}

/// A path with no `.` in it and no slash twice, its `..` left.
pub fn pure(path: &str) -> String {
    spelled(parts(path))
}

/// A path with its `.` and `..` taken out, as written rather than as a disk has it.
pub fn normal(path: &str) -> String {
    let mut kept: Vec<&str> = Vec::new();
    for one in parts(path) {
        match kept.last() {
            _ if one != ".." => kept.push(one),
            Some(&"/") => {}
            Some(&"..") | None => kept.push(one),
            Some(_) => {
                kept.pop();
            }
        }
    }
    spelled(kept)
}

/// A path under another, or the path itself where it is absolute.
pub fn join(base: &str, path: &str) -> String {
    if path.starts_with('/') {
        return pure(path);
    }
    spelled(parts(base).chain(parts(path)))
}

/// Whether a path names its place whole: absolute, or `~/...`.
pub fn is_whole(path: &str) -> bool {
    path.starts_with('/') || under_home(path).is_some()
}

/// What follows the `~` of a path under a home directory: "" for the home itself.
pub fn under_home(path: &str) -> Option<String> {
    let mut parts = parts(path);
    (parts.next() == Some("~")).then(|| parts.collect::<Vec<_>>().join("/"))
}

/// What follows `root` in a path under it, "" for `root` itself; None for a path that is not.
pub fn relative(path: &str, root: &str) -> Option<String> {
    let mut parts = parts(path);
    for one in self::parts(root) {
        if parts.next() != Some(one) {
            return None;
        }
    }
    Some(parts.collect::<Vec<_>>().join("/"))
}

pub fn is_under(path: &str, root: &str) -> bool {
    relative(path, root).is_some()
}

/// The last part of a path, or "" for `/` and `.`.
pub fn name(path: &str) -> &str {
    parts(path).filter(|one| *one != "/").last().unwrap_or("")
}

/// The directory a path is in.
pub fn parent(path: &str) -> String {
    let mut parts: Vec<&str> = parts(path).collect();
    if parts != ["/"] {
        parts.pop();
    }
    spelled(parts)
}

/// The one spelling of a path that a Mac, which has `/etc`, `/tmp` and `/var` under `/private`
/// too, and any other machine can both be held to.
pub fn key(path: &str) -> &str {
    let Some(rest) = path.strip_prefix("/private") else {
        return path;
    };
    let aliased = ["/etc", "/tmp", "/var"].iter().any(|one| {
        let after = rest.strip_prefix(one);
        after.is_some_and(|after| after.is_empty() || after.starts_with('/'))
    });
    if aliased { rest } else { path }
}

/// A workdir with its `.` and `..` taken out, so that one place has one name; or why it is none.
pub fn tidy(workdir: &str) -> Result<String, String> {
    if let Some(within) = under_home(workdir) {
        let within = normal(&within);
        if within == ".." || within.starts_with("../") {
            let workdir = pure(workdir);
            return Err(format!(
                "{workdir} climbs out of the home directory it is under"
            ));
        }
        return Ok(join("~", &within));
    }
    if !workdir.starts_with('/') {
        let workdir = pure(workdir);
        return Err(format!("{workdir} is neither absolute nor under ~"));
    }
    Ok(normal(workdir))
}
