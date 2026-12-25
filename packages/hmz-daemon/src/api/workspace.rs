//! The `workspace` and `slot` of a call, as this daemon knows them.

use std::path::{Path, PathBuf};

use super::Ask;
use crate::rpc::RpcError;

/// A path as it was said, `~` expanded: refused where it is not absolute.
pub fn absolute(said: &str) -> Result<PathBuf, RpcError> {
    let at = match said.strip_prefix('~') {
        Some(rest) if rest.is_empty() || rest.starts_with('/') => std::env::home_dir()
            .ok_or_else(|| RpcError::bad_request("There is no home directory."))?
            .join(rest.trim_start_matches('/')),
        _ => PathBuf::from(said),
    };
    if at.is_absolute() {
        return Ok(at);
    }
    let why = format!("Say the workspace as a whole path, not {said}.");
    Err(RpcError::bad_request(why))
}

/// A path with every link followed, and what of it is not there kept as it was said.
pub fn resolved(at: &Path) -> String {
    let mut missing = Vec::new();
    let mut here = at;
    let there = loop {
        if let Ok(there) = here.canonicalize() {
            break there;
        }
        match (here.parent(), here.file_name()) {
            (Some(above), Some(name)) => {
                missing.push(name);
                here = above;
            }
            _ => break here.to_owned(),
        }
    };
    let whole = missing.iter().rev().fold(there, |at, name| at.join(name));
    whole.to_string_lossy().into_owned()
}

/// The `workspace` a call names. `gone` where one no longer there may still be named, as the
/// workspace of a host already held may.
pub fn named(ask: &Ask, gone: bool) -> Result<String, RpcError> {
    let at = absolute(ask.text("workspace"))?;
    if !gone && !at.is_dir() {
        let nofolder = ask.app.places.state.join("nofolder");
        if at.parent() != Some(nofolder.as_path()) {
            let why = format!("There is no directory {}.", at.display());
            return Err(RpcError::not_found(why));
        }
        // Whoever cleans this machine took it: a folderless workspace is made again.
        crate::places::ensure_private_dir(&at)
            .map_err(|why| RpcError::new(503, why.to_string()))?;
    }
    Ok(resolved(&at))
}

/// The slot a call names; `chat:` and `exec:` alone too where `new`, for a new one.
pub fn slot(said: Option<&str>, new: bool) -> Result<String, RpcError> {
    let said = said.unwrap_or("");
    let held = said.split_once(':').is_some_and(|(kind, name)| {
        matches!(kind, "chat" | "ai" | "exec")
            && (1..=32).contains(&name.len())
            && name
                .bytes()
                .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
    });
    if said.is_empty() || held || new && matches!(said, "chat:" | "exec:") {
        return Ok(said.to_owned());
    }
    Err(RpcError::bad_request(format!("{said} is not a slot.")))
}
