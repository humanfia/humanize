//! The crate builds its gRPC code from `proto/node.proto`, which is the protocol's own
//! `prot/coganchor/node.proto`, byte for byte.

#[test]
fn the_crate_builds_the_protocols_node_proto() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let ours = std::fs::read(root.join("proto/node.proto")).unwrap();
    // The crate is built inside its repository, whose `prot/` holds the protocol's copy.
    let theirs = std::fs::read(root.join("../../prot/coganchor/node.proto"))
        .expect("prot/coganchor/node.proto is read from the repository");
    assert!(
        ours == theirs,
        "proto/node.proto differs from prot/coganchor/node.proto: copy the protocol's"
    );
}
