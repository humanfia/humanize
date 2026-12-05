//! The crate builds its gRPC code from `proto/node.proto`, which is the protocol's own
//! `protocol/coganchor/node.proto`, byte for byte.

#[test]
fn the_crate_builds_the_protocols_node_proto() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let ours = std::fs::read(root.join("proto/node.proto")).unwrap();
    let theirs = root.join("../../protocol/coganchor/node.proto");
    // A crate built apart from its repository has only its own copy.
    let Ok(theirs) = std::fs::read(theirs) else {
        return;
    };
    assert!(
        ours == theirs,
        "proto/node.proto differs from protocol/coganchor/node.proto: copy the protocol's"
    );
}
