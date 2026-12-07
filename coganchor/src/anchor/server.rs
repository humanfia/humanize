//! What every connection the anchor serves shares: what this machine can fence, asked once,
//! and stopping every exchange when the anchor is.
//!
//! Requests themselves are served as gRPC by [`crate::anchor::grpc`].

use std::panic;
use std::sync::OnceLock;

use crate::fence::Able;

/// What this machine can fence, asked once. A probe that fails says it can fence nothing,
/// rather than taking the hello down with it.
///
/// The panic hook is silenced for the probe, which is process-wide: `coganchor anchor` asks
/// before it starts a thread of its own, so no other panic can fall into that window.
pub fn fences() -> Able {
    static ABLE: OnceLock<Able> = OnceLock::new();
    *ABLE.get_or_init(|| {
        // The default hook would write the failed probe to standard error as a crash.
        let hook = panic::take_hook();
        panic::set_hook(Box::new(|_| {}));
        let able = panic::catch_unwind(crate::fence::able).unwrap_or_default();
        panic::set_hook(hook);
        able
    })
}

/// Shuts down every exchange this process serves, so that an anchor being stopped does not
/// leave commands running here.
pub fn close_all() {
    crate::anchor::grpc::close_all();
}
