//! The fence a flow's worker is started in, as `flow.start` says it.

use std::collections::HashMap;

use serde_json::{Map, Value};

use crate::fence::policy::rules;
use crate::fence::{Fence, wrap};
use crate::node::control::{Refusal, refuse};
use crate::transport::road::TEMPORARY_VARIABLES;

/// What a fence is said by where it is drawn on this machine: rules, and what the network
/// comes to.
const DRAWN: [&str; 3] = ["rules", "online", "hosts"];

/// The fence `said` asks for around a worker that works in `cwd` and has the directory `dir` of
/// its own: rules drawn here, or a whole [`Fence`]. None where it asks for nothing to be held.
///
/// Everything it asks for is held or refused: a worker is never started in less than was said.
pub(super) fn held(
    said: &Map<String, Value>,
    dir: &str,
    cwd: Option<&str>,
) -> Result<Option<Fence>, Refusal> {
    let wrong = |why: String| refuse(-32602, format!("flow.start takes fence as a fence: {why}"));
    let own = [dir.to_owned()];
    let others: Vec<&str> = (said.keys().map(String::as_str))
        .filter(|key| !DRAWN.contains(key))
        .collect();
    if !others.is_empty() {
        if said.contains_key("rules") {
            let others = others.join(", ");
            return Err(wrong(format!("one with rules takes no {others}")));
        }
        let whole = Fence::loads(&Value::Object(said.clone()).to_string()).map_err(wrong)?;
        return Ok((!whole.open()).then(|| whole.granting(&[], &own, &[], &[])));
    }
    let drawn = match said.get("rules") {
        None => Vec::new(),
        Some(listed) => rules(listed)
            .ok_or_else(|| wrong("a fence's rules is a list of [path, access]".into()))?,
    };
    // What the network comes to is read, and refused, as a whole fence's is.
    let mut network = said.clone();
    network.remove("rules");
    let network = Fence::loads(&Value::Object(network).to_string()).map_err(wrong)?;
    if drawn.is_empty() && network.online && network.hosts.is_empty() {
        return Ok(None);
    }
    Fence::of(
        &drawn,
        network.online,
        cwd.unwrap_or(dir),
        &wrap::home(),
        "",
        &network.hosts,
        &[],
        &own,
    )
    .map(|fence| (!fence.open()).then_some(fence))
    .map_err(|why| refuse(409, format!("invalid flow fence: {why}")))
}

/// Whether a program started with `env`, or with this process's own where there is none, finds
/// this machine's directory for the user where this process does.
pub(super) fn beside(env: Option<&HashMap<String, String>>) -> bool {
    env.is_none_or(|env| {
        std::iter::once("XDG_RUNTIME_DIR")
            .chain(TEMPORARY_VARIABLES)
            .all(|name| env.get(name).map(Into::into) == std::env::var_os(name))
    })
}
