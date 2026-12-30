//! What names a flow, read as far as it can be without looking for the flow.

use crate::catalog::host;
use crate::catalog::names::{is_cut, parted, plain};
use crate::wire::pyjson;

/// What was written, quoted, without what is signed into a URL of it.
fn quoted(said: &str) -> String {
    plain(&pyjson::quoted(said))
}

/// Whether a flow is named by where it is, a path or a repository, rather than as one offered.
pub fn placed(flow: &str) -> bool {
    let said = flow.trim();
    pathed(said) || said.starts_with("git+") || said.contains('#')
}

fn pathed(said: &str) -> bool {
    said.starts_with(['.', '/', '~'])
}

fn is_plain(first: fn(char) -> bool, said: &str) -> bool {
    let rest = |one: char| one.is_ascii_alphanumeric() || "_.-".contains(one);
    said.starts_with(first) && said.chars().all(rest)
}

/// Whether an entry point may be called that.
fn is_key(said: &str) -> bool {
    is_plain(|one| one.is_ascii_alphanumeric() || one == '_', said)
}

/// Refuses what is no name of a flow, saying why.
pub fn check(flow: &str) -> Result<(), String> {
    let said = flow.trim();
    if said.is_empty() {
        return Err(format!("{} is not a flow ref", quoted(flow)));
    }
    // In a path a `#` is a letter like any other.
    if said.starts_with("git+") || said.contains('#') && !pathed(said) {
        return repository(said);
    }
    if let Some(key) = said.strip_prefix(':') {
        let why = || {
            format!(
                "{}: {} is not an entry point's key",
                quoted(flow),
                quoted(key)
            )
        };
        return is_key(key).then_some(()).ok_or_else(why);
    }
    let at = match said.rsplit_once(':') {
        Some((at, key)) if !key.contains('/') => {
            if at.is_empty() || !is_key(key) {
                return Err(format!("{} is not <flow>:<key>", quoted(flow)));
            }
            at
        }
        _ => said,
    };
    if pathed(at) {
        return Ok(());
    }
    let (verse, name) = match at.strip_prefix('@') {
        Some(rest) => rest.split_once('/').unwrap_or((rest, "")),
        None => ("official", at),
    };
    let named = is_plain(|one| one.is_ascii_alphanumeric(), verse);
    if named && !name.is_empty() && !name.starts_with('.') && !name.contains('/') {
        return Ok(());
    }
    Err(format!(
        "{} is not a flow's name, [@<flowverse>/]<flow>; a path starts with ./, / or ~",
        quoted(at)
    ))
}

/// `git+<url>[@<rev>][#<subdir>][:<key>]`.
fn repository(said: &str) -> Result<(), String> {
    let ref_ = quoted(said);
    let (url, fragment) = parted(said);
    let Some(mut url) = url.strip_prefix("git+") else {
        return Err(format!(
            "{ref_}: a ref naming a repository is git+<url>[@<rev>][#<subdir>][:<key>]"
        ));
    };
    // A key with no directory before it is told from a port by the path that follows a port.
    if fragment.is_none()
        && let Some((head, key)) = url.rsplit_once(':')
        && is_key(key)
        && head
            .split_once("://")
            .is_some_and(|(_, rest)| rest.contains('/'))
    {
        url = head;
    }
    let (scheme, rest) = url.split_once(':').unwrap_or(("", url));
    let scheme = scheme.to_ascii_lowercase();
    let (host, path) = match rest.strip_prefix("//") {
        Some(rest) => rest.split_at(rest.find(['/', '?', '#']).unwrap_or(rest.len())),
        None => ("", rest),
    };
    host::protects(&scheme).map_err(|why| format!("{ref_}: {why}"))?;
    let fetched = ["https", "ssh", "file"].contains(&scheme.as_str());
    if !fetched || host.is_empty() && scheme != "file" || is_cut(url) {
        return Err(format!(
            "{ref_}: {} is not a URL git can fetch",
            quoted(url)
        ));
    }
    let path = path.split(['?', '#']).next().unwrap_or("");
    // An `@` that starts a part of the path is that part's own.
    let rev = path
        .match_indices('@')
        .find(|(at, _)| !path[..*at].ends_with('/'));
    let path = rev.map_or(path, |(at, _)| &path[..at]);
    if path.trim_matches('/').is_empty() {
        return Err(format!("{ref_}: {} names no repository", quoted(url)));
    }
    if let Some(fragment) = fragment {
        let (within, key) = fragment
            .split_once(':')
            .map_or((fragment, None), |(at, key)| (at, Some(key)));
        let within = within.trim_matches('/');
        let parts = |one: &str| is_key(one);
        let whole = within.is_empty() || within.split('/').all(parts);
        if !whole || key.is_some_and(|key| !is_key(key)) {
            return Err(format!("{ref_}: #{fragment} is not <subdir>[:<key>]"));
        }
    }
    Ok(())
}
