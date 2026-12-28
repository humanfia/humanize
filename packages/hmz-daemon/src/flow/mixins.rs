//! The mixins of the flow API, by the names its classes have and those a harness's package gives.

use std::collections::BTreeSet;

/// What a session may have, as a harness driver's manifest names it, and its class.
const AGENTS: [(&str, &str); 11] = [
    ("fork-in-place", FORK_IN_PLACE),
    ("fork", FORK),
    (
        "blocking-pre-tool-use-hook",
        "BlockingPreToolUseHookAgentMixin",
    ),
    ("goal-command", GOAL),
    ("loop-command", LOOP),
    ("memory", MEMORY),
    ("steering", STEERING),
    ("permission-request-hook", PERMISSION_REQUEST),
    ("subagent-start-hook", SUBAGENT_START),
    ("subagent-stop-hook", SUBAGENT_STOP),
    ("ask-user-hook", ASK_USER),
];

pub const FORK_IN_PLACE: &str = "ForkInPlaceAgentMixin";
pub const FORK: &str = "ForkAgentMixin";
pub const GOAL: &str = "GoalCommandAgentMixin";
pub const LOOP: &str = "LoopCommandAgentMixin";
pub const MEMORY: &str = "MemoryAgentMixin";
pub const STEERING: &str = "SteeringAgentMixin";
pub const PERMISSION_REQUEST: &str = "PermissionRequestHookAgentMixin";
pub const SUBAGENT_START: &str = "SubagentStartHookAgentMixin";
pub const SUBAGENT_STOP: &str = "SubagentStopHookAgentMixin";
pub const ASK_USER: &str = "AskUserHookAgentMixin";

pub const SHELL: &str = "ShellEnvMixin";
pub const BASH: &str = "BashEnvMixin";
pub const FILES: &str = "FilesEnvMixin";
pub const SUBDIR: &str = "SubdirEnvMixin";
pub const GIT: &str = "GitEnvMixin";
pub const GIT_WORKTREE: &str = "GitWorktreeEnvMixin";
pub const TEMPORARY_CLONE: &str = "TemporaryClonedDirEnvMixin";
pub const SCRATCH: &str = "ScratchDirEnvMixin";
pub const REWINDABLE: &str = "RewindableEnvMixin";

/// What is granted: the mixins by their classes' names.
pub type Granted = BTreeSet<String>;

/// The mixins a role declares, each with those it brings, less what grants nothing: an amount of
/// a machine, and the interface alone of one that is implemented by another.
pub fn declared(said: &[String]) -> Granted {
    let mut all = Granted::new();
    for one in said {
        let brings: &[&str] = match one.as_str() {
            FORK => &[FORK_IN_PLACE],
            BASH => &[SHELL],
            GIT_WORKTREE => &[GIT, SUBDIR],
            TEMPORARY_CLONE | SCRATCH => &[SUBDIR],
            REWINDABLE | "CPUEnvMixin" | "MemoryEnvMixin" | "GPUEnvMixin" | "ImageEnvMixin" => {
                continue;
            }
            _ => &[],
        };
        all.insert(one.clone());
        all.extend(brings.iter().map(|one| (*one).to_owned()));
    }
    all
}

/// The mixins of a harness, closed under what each brings.
pub fn served(manifest: &BTreeSet<String>) -> Granted {
    let named = AGENTS.iter().filter(|one| manifest.contains(one.0));
    let mut all: Granted = named.map(|one| one.1.to_owned()).collect();
    if all.contains(FORK) {
        all.insert(FORK_IN_PLACE.to_owned());
    }
    all
}

/// The mixins of one set another lacks, as they are said.
pub fn lacking(asked: &Granted, had: &Granted) -> Option<String> {
    let lacking: Vec<&str> = asked.difference(had).map(String::as_str).collect();
    (!lacking.is_empty()).then(|| lacking.join(", "))
}

/// The program of the machine's a mixin of an environment is served with.
pub fn tool(mixin: &str) -> Option<&'static str> {
    match mixin {
        GIT | GIT_WORKTREE => Some("git"),
        BASH => Some("bash"),
        _ => None,
    }
}
