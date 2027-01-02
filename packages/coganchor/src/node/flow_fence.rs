//! The fence a flow's worker is started in, as `flow.start` says it.

use std::path::Path;

use serde_json::{Map, Value};

use crate::fence::judged::Judged;
use crate::fence::policy::rules;
use crate::fence::seatbelt::realpath;
use crate::fence::{Fence, wrap};
use crate::node::control::{Refusal, refuse};

/// What a fence is said by where it is drawn on this machine: rules, and what the network
/// comes to.
const DRAWN: [&str; 3] = ["rules", "online", "hosts"];

/// The fence `said` asks for around a worker that works in `cwd` and has the directory `dir` of
/// its own, by the name `socket` is given in too, in `machine`, the machine directory as this node
/// was given it: rules drawn here, or a whole [`Fence`]. None where it asks for nothing to be held.
///
/// Everything it asks for is held or refused: a worker is never started in less than was said.
pub(super) fn held(
    said: &Map<String, Value>,
    dir: &str,
    socket: &Path,
    machine: &Path,
    cwd: Option<&str>,
) -> Result<Option<Fence>, Refusal> {
    let wrong = |why: String| refuse(-32602, format!("flow.start takes fence as a fence: {why}"));
    let own = [dir.to_owned()];
    // Only read by that name: a link anybody could have made is followed by no fence to write.
    let named: Vec<String> = (socket.parent().into_iter())
        .map(|named| named.to_string_lossy().into_owned())
        .filter(|named| named != dir)
        .collect();
    // Nothing in the machine directory is granted but the worker's own: a grant opens what is kept
    // out above it, and one of a directory the worker is started in comes with a write around it.
    // Kept private, it is held apart as every store of Humanize's is, with the way to it: by the
    // name it was given where the worker is to go by that, which is no way in from outside to a
    // store of that name alone.
    let apart = |mut fence: Fence| {
        // Judged before a link of it is followed and again after, as the system judges it.
        let led = |path: &str| Judged::of(&realpath(Judged::of(path).at()));
        let (is, own) = (led(&machine.to_string_lossy()), Judged::of(dir));
        let within = is.at().to_owned();
        let granted = |one: &String| {
            let one = led(one);
            !one.is_under(&is) || one.is_granted_by(&own)
        };
        fence.read.retain(granted);
        fence.write.retain(granted);
        fence.keep.retain(granted);
        fence.private.push(if named.is_empty() {
            within
        } else {
            machine.to_string_lossy().into_owned()
        });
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
        return Ok((!whole.open()).then(|| apart(whole.granting(&named, &own, &[], &[]))));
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
    .map(|fence| (!fence.open()).then(|| apart(fence.granting(&named, &[], &[], &[]))))
    .map_err(|why| refuse(409, format!("invalid flow fence: {why}")))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fence::judged::told::{VOLUME, tree};

    // REQ-COGANCHOR-011: nothing else in the machine directory is granted by any name of it.
    #[test]
    fn nothing_beside_its_own_is_granted_to_a_worker_by_any_name() {
        let here = tempfile::tempdir().unwrap();
        let (_tree, root, _put) = tree(here.path(), Some(true), &["hmz/tmp/one", "hmz/homes/two"]);
        let (own, machine) = (format!("{root}/hmz/tmp/one"), format!("{root}/hmz"));
        for other in ["hmz", "HMZ", "HMZ/homes", "hmz/Homes/two", "hmz/TMP"] {
            for other in [format!("{root}/{other}"), format!("{VOLUME}{root}/{other}")] {
                for access in ["read", "write"] {
                    let said = serde_json::json!({"rules": [["/usr", "read"], [other, access]]});
                    let socket = Path::new(&own).join("s");
                    let machine = Path::new(&machine);
                    let held = held(said.as_object().unwrap(), &own, &socket, machine, None);
                    let held = held.unwrap_or_else(|_| panic!("refused")).unwrap();
                    let granted = [&held.read[..], &held.write[..]].concat();
                    assert!(!granted.contains(&other), "{other}: {granted:?}");
                    assert!(held.write.contains(&own));
                }
            }
        }
    }

    // REQ-COGANCHOR-011, of a socket the worker is given by the name of a link: that name is read
    // and kept private, so that whatever holds the fence has the link there.
    #[test]
    fn a_socket_named_through_a_link_is_granted_by_that_name() {
        let root = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(root.path()).unwrap();
        let own = root.join("long/hmz/tmp/one");
        std::fs::create_dir_all(&own).unwrap();
        std::os::unix::fs::symlink(root.join("long"), root.join("run")).unwrap();
        let (own, machine) = (own.to_str().unwrap(), root.join("run/hmz"));
        let said = serde_json::json!({"rules": [[machine, "read"], ["/usr", "read"]]});
        let text = |one: &Path| one.to_string_lossy().into_owned();

        for at in [Path::new(own), &machine.join("tmp/one")] {
            let linked = at != Path::new(own);
            let held = held(
                said.as_object().unwrap(),
                own,
                &at.join("s"),
                &machine,
                None,
            );
            let held = held.unwrap_or_else(|_| panic!("refused")).unwrap();
            assert!(held.write.contains(&own.to_owned()));
            assert_eq!(held.read.contains(&text(&machine.join("tmp/one"))), linked);
            assert!(!held.read.contains(&text(&machine)), "{:?}", held.read);
            let kept = if linked {
                machine.clone()
            } else {
                root.join("long/hmz")
            };
            assert_eq!(held.private, [text(&kept)]);
        }
    }
}
