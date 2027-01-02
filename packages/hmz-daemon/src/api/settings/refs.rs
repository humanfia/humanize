//! What names a flow whose set-up a directory keeps: a path or an id, read without looking for it.

use crate::flow_names::finding;

/// Refuses what is no path or id of a flow, saying why.
pub fn check(flow: &str) -> Result<(), String> {
    finding::read(flow).map(drop).map_err(|why| why.message)
}
