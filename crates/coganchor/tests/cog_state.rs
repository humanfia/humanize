//! A cog on an edge whose server side it is (coganchor.md §4.1.3, §5.5.6): `Node`, and S3 on
//! the directories its program keeps its state in under `--native`, each a bucket of its own in
//! the order its options give them.

use std::time::Duration;

use clap::Parser as _;
use coganchor::cli::{Cli, Mode};
use coganchor::client::RemoteClient;
use coganchor::node::edges::{Delivered, Role, Side, Way};
use tokio::sync::oneshot;

#[test]
fn a_cog_serves_its_state_directories_by_s3() {
    let root = std::env::temp_dir().join(format!("hmz.cogstate.{}", std::process::id()));
    let (project, tell) = (root.join("project"), root.join("tell"));
    std::fs::create_dir_all(&project).unwrap();
    std::fs::create_dir_all(&tell).unwrap();
    let (project, tell) = (
        project.canonicalize().unwrap(),
        tell.canonicalize().unwrap(),
    );
    std::fs::write(project.join("kept"), b"from the project").unwrap();
    std::fs::write(tell.join("told"), b"from tell").unwrap();
    let cli = Cli::try_parse_from([
        "coganchor".to_owned(),
        "cog".into(),
        "--control".into(),
        "stdio".into(),
        "--native".into(),
        format!("--project=p={}", project.display()),
        format!("--tell={}", tell.display()),
        "--".into(),
        "true".into(),
    ])
    .unwrap();
    let Mode::Cog(args) = cli.mode else {
        panic!("not a cog")
    };
    let state = coganchor::cog::turn::state_dirs(&args).unwrap();
    assert!(state.is_some());

    let runtime = tokio::runtime::Runtime::new().unwrap();
    let (ours, theirs) = tokio::io::duplex(1 << 20);
    let (ready, _readied) = oneshot::channel();
    runtime.spawn(coganchor::cog::turn::deliver(
        Delivered {
            edge: "e1".into(),
            role: Role::Cog,
            side: Side::Server,
            way: Way::Unix,
            carrier: Box::new(theirs),
            exports: None,
            ready,
        },
        state,
    ));
    let _entered = runtime.enter();
    let client = RemoteClient::with_timeout(move || Ok(ours), Duration::from_secs(10));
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
    let _ = std::fs::remove_dir_all(&root);
}
