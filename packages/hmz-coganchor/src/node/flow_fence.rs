//! The fence a flow's worker is started in, as `flow.start` says it.

use std::path::{Path, PathBuf};

use serde_json::{Map, Value};

use crate::fence::policy::rules;
use crate::fence::seatbelt::realpath;
use crate::fence::{Fence, wrap};
use crate::node::control::{Refusal, refuse};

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
    // Named here as it resolves: one named by a link is not among what every fence is kept out of.
    // Nor is anything in it granted but the worker's own: a grant opens what is kept out above it,
    // and one of a directory the worker is started in comes with a write around it.
    let apart = |mut fence: Fence| {
        let Some(machine) = Path::new(dir).ancestors().nth(2) else {
            return fence;
        };
        let granted = |one: &String| {
            let one = PathBuf::from(realpath(one));
            !one.starts_with(machine) || one.starts_with(dir)
        };
        fence.read.retain(granted);
        fence.write.retain(granted);
        fence.deny.push(machine.to_string_lossy().into_owned());
        fence
    };
    let others: Vec<&str> = (said.keys().map(String::as_str))
        .filter(|key| !DRAWN.contains(key))
        .collect();
    if !others.is_empty() {
        if said.contains_key("rules") {
            let others = others.join(", ");
            return Err(wrong(format!("one with rules takes no {others}")));
        }
        let whole = Fence::loads(&Value::Object(said.clone()).to_string()).map_err(wrong)?;
        return Ok((!whole.open()).then(|| apart(whole.granting(&[], &own, &[], &[]))));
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
    .map(|fence| (!fence.open()).then(|| apart(fence)))
    .map_err(|why| refuse(409, format!("invalid flow fence: {why}")))
}
