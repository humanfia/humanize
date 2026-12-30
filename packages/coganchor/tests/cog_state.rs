//! A cog on an edge whose server side it is: `Node`, and S3 on
//! the directories a turn's program keeps its state in under `--native`, each a bucket of its
//! own in the order the turn's options give them, to the requests of the scope it was offered
//! for alone.

use coganchor::client::{Edge, RemoteClient};
use coganchor::node::edges::{Delivered, Role, Scopes, Side, Way};
use tokio::sync::oneshot;

#[path = "common/alone.rs"]
mod alone;

#[test]
fn a_cog_serves_its_state_directories_by_s3() {
    let root = std::env::temp_dir().join(format!("hmz.cogstate.{}", std::process::id()));
    // `tell` is the longer path, so the cog's lookup tries it first: its bucket is still the
    // one of its place among the options.
    let (project, tell) = (root.join("p"), root.join("tell"));
    std::fs::create_dir_all(&project).unwrap();
    std::fs::create_dir_all(&tell).unwrap();
    let (project, tell) = (
        project.canonicalize().unwrap(),
        tell.canonicalize().unwrap(),
    );
    std::fs::write(project.join("kept"), b"from the project").unwrap();
    std::fs::write(tell.join("told"), b"from tell").unwrap();
    let options = serde_json::json!({
        "native": true,
        "project": [format!("p={}", project.display())],
        "tell": tell.display().to_string(),
    });
    let args = coganchor::cog::options::of(
        "state.offer",
        options.as_object().unwrap(),
        &["true".into()],
    )
    .unwrap();
    let state = coganchor::cog::turn::state_dirs(&args).unwrap();
    assert!(state.is_some());
    let scopes = Scopes::default();
    assert!(scopes.open("s1", state));

    let runtime = tokio::runtime::Runtime::new().unwrap();
    let (ours, theirs) = tokio::io::duplex(1 << 20);
    let (ready, _readied) = oneshot::channel();
    runtime.spawn(coganchor::cog::turn::serve_state(
        Delivered {
            edge: "e1".into(),
            role: Role::Cog,
            side: Side::Server,
            way: Way::Unix,
            carrier: Box::new(theirs),
            scopes: scopes.clone(),
            ready,
        },
        scopes,
    ));
    let edge = runtime.block_on(Edge::connect(ours)).unwrap();
    let _entered = runtime.enter();
    // A scope the cog serves nothing in is refused.
    let elsewhere = RemoteClient::over(runtime.handle().clone(), edge.scoped("s2"));
    let refused = elsewhere.start().unwrap_err();
    assert_eq!(refused.errno, libc::EPIPE, "{refused:?}");
    let client = RemoteClient::over(runtime.handle().clone(), edge.scoped("s1"));
    let hello = client.start().unwrap();
    assert_eq!(hello["role"], "cog");
    let (kept, _) = client
        .read_file(&format!("{}/kept", project.display()))
        .unwrap();
    assert_eq!(kept, b"from the project");
    let (told, _) = client
        .read_file(&format!("{}/told", tell.display()))
        .unwrap();
    assert_eq!(told, b"from tell");
    client.close();
    // Pulled into directories given in the same order, each file lands in its own.
    let into = [root.join("into-p"), root.join("into-tell")];
    let pulled = runtime.block_on(coganchor::client::pull_state(&edge.scoped("s1"), &into));
    assert_eq!(pulled.unwrap(), 2);
    assert_eq!(
        std::fs::read(into[0].join("kept")).unwrap(),
        b"from the project"
    );
    assert_eq!(std::fs::read(into[1].join("told")).unwrap(), b"from tell");
    let _ = std::fs::remove_dir_all(&root);
}
