//! What a node was started to serve, the one thing `--cap` names.

/// The one capability of a node, which it is started with and nothing it is told later changes.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, clap::ValueEnum)]
pub enum Capability {
    /// The machine's files, commands and TCP connections, under exports: an anchor.
    Work,
    /// Turns: a cog.
    Harness,
    /// Flow workers.
    Flow,
    /// Nothing but the edges between other nodes that pass through it.
    Relay,
}

impl Capability {
    /// As `--cap`, `node.hello` and the files of the machine directory name it.
    pub fn name(self) -> &'static str {
        match self {
            Capability::Work => "work",
            Capability::Harness => "harness",
            Capability::Flow => "flow",
            Capability::Relay => "relay",
        }
    }

    /// The socket of the shared node of it, in the machine directory.
    pub fn socket(self) -> String {
        format!("{}.sock", self.name())
    }

    /// The record of that node, beside its socket; `<cap>.json.lock` is its lock.
    pub fn record(self) -> String {
        format!("{}.json", self.name())
    }

    /// Whether a node of it serves `method`, beside what every node does (`node.*`, `link.*`).
    pub fn serves(self, method: &str) -> bool {
        let kinds: &[&str] = match self {
            Capability::Work => &["scope.", "fs.", "exec.", "tunnel."],
            Capability::Harness => &["turn.", "home.", "state."],
            Capability::Flow => &["flow."],
            Capability::Relay => &[],
        };
        kinds.iter().any(|kind| method.starts_with(kind))
    }
}
