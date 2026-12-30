//! Where flows and their roles are placed.

use hmz_daemon::placement::{Machine, Nous, holds_agent, holds_env, place_env};
use hmz_daemon::wire::flow::{AgentRole, Amounts, EnvRole, Mode, Permission, Preset, Tool};
use proptest::prelude::*;
use serde_json::{Value, json};

const MIXINS: [&str; 4] = [
    "CPUEnvMixin",
    "GPUEnvMixin",
    "ImageEnvMixin",
    "MemoryEnvMixin",
];

fn words(all: &[&str]) -> Vec<String> {
    all.iter().map(|one| (*one).to_owned()).collect()
}

fn role(driver: Option<&str>, capabilities: &[&str], amounts: Amounts) -> EnvRole {
    EnvRole {
        name: "work".into(),
        required: true,
        local: false,
        driver: driver.map(str::to_owned),
        capabilities: words(capabilities),
        amounts: Some(amounts),
        image: None,
        default_env: None,
    }
}

fn gpus(count: u64) -> Amounts {
    Amounts {
        gpu_count: Some(count),
        ..Amounts::default()
    }
}

fn machine(name: &str, auto: bool, has: Amounts) -> Machine {
    Machine {
        auto,
        has,
        capabilities: words(&MIXINS),
        ..Machine::saved("ssh", name, &json!({"workdir": "/srv/work"}))
    }
}

fn agent_role(harness: Option<&str>, capabilities: &[&str], tools: &[Mode]) -> AgentRole {
    let tool = |mode: &Mode| Tool {
        name: "ask".into(),
        about: String::new(),
        mode: *mode,
        takes: None,
    };
    AgentRole {
        name: "coder".into(),
        required: true,
        multiple: false,
        outworlder: false,
        harness: harness.map(str::to_owned),
        capabilities: words(capabilities),
        permission: Permission {
            preset: Preset::ReadOnly,
            network: false,
            granular: vec![],
        },
        skills: vec![],
        tools: tools.iter().map(tool).collect(),
        default_agent: None,
    }
}

fn nous(spec: &str) -> Nous {
    Nous {
        spec: spec.into(),
        harness: spec.split('/').next().unwrap().into(),
        capabilities: words(&["ForkAgentMixin"]),
        reflective: vec![Mode::Mcp, Mode::Cli],
    }
}

/// REQ-DAEMON-011: a machine short of what a role declares is refused, whoever chose it.
#[test]
fn a_machine_short_of_resources_is_refused() {
    let role = role(None, &["GPUEnvMixin"], gpus(2));
    let none = [machine("cpu-box", true, gpus(0))];
    let why = holds_env(&role, &none[0]).unwrap_err();
    assert_eq!(why.kind, "ResourceUnmet");
    let said = "work: requires 2 GPUs, but \"ssh@cpu-box/srv/work\" has 0";
    assert_eq!(why.message.replace('\'', "\""), said);
    // One never measured is not said to have none, nor taken to have enough.
    let unknown = Machine {
        has: Amounts::default(),
        ..none[0].clone()
    };
    let why = holds_env(&role, &unknown).unwrap_err();
    assert_eq!(why.kind, "ResourceUnmet");
    assert!(why.message.ends_with("was not measured for them"));
    for given in [None, Some(&none[0])] {
        assert_eq!(
            place_env(&role, &none, given, None).unwrap_err().kind,
            "ResourceUnmet"
        );
    }
}

/// REQ-DAEMON-011: another driver, or a mixin it cannot grant, is a capability missing.
#[test]
fn a_machine_without_a_capability_is_refused() {
    let given = machine("box", true, gpus(8));
    let docker = role(Some("docker"), &[], Amounts::default());
    let why = holds_env(&docker, &given).unwrap_err();
    assert_eq!(why.kind, "CapabilityMissing");
    assert_eq!(
        why.message,
        "work: requires driver docker, but 'ssh@box/srv/work' uses ssh"
    );
    let bare = Machine {
        capabilities: words(&["CPUEnvMixin"]),
        ..given
    };
    let mixed = role(None, &["ImageEnvMixin", "GPUEnvMixin"], gpus(1));
    let why = holds_env(&mixed, &bare).unwrap_err();
    assert_eq!(why.kind, "CapabilityMissing");
    assert_eq!(
        why.message,
        "work: requires GPUEnvMixin, ImageEnvMixin, which 'ssh@box/srv/work' does not support"
    );
}

/// REQ-DAEMON-012: the flow's default comes first among those opted in, then the first there is.
#[test]
fn a_role_given_none_falls_to_a_machine_opted_in() {
    let mut role = role(None, &["GPUEnvMixin"], gpus(2));
    let all = [
        machine("prod", false, gpus(8)),
        machine("gpu-a", true, gpus(4)),
        machine("wanted", true, gpus(2)),
    ];
    for (default, chosen, spec) in [
        (None, "gpu-a", "ssh@gpu-a/srv/work"),
        (Some("ssh@wanted/srv/work"), "wanted", "ssh@wanted/srv/work"),
        (
            Some("ssh@wanted/elsewhere"),
            "wanted",
            "ssh@wanted/elsewhere",
        ),
        (Some("wanted"), "wanted", "ssh@wanted/srv/work"),
        (Some("ssh:wanted"), "wanted", "ssh@wanted/srv/work"),
        (Some("ssh"), "gpu-a", "ssh@gpu-a/srv/work"),
        (Some("prod"), "gpu-a", "ssh@gpu-a/srv/work"),
        (Some("nowhere"), "gpu-a", "ssh@gpu-a/srv/work"),
        // An `@` of a workdir is the workdir's.
        (
            Some("ssh@gpu-a/x/b@wanted"),
            "gpu-a",
            "ssh@gpu-a/x/b@wanted",
        ),
        (Some("ssh/x@wanted/y"), "gpu-a", "ssh@gpu-a/srv/work"),
    ] {
        role.default_env = default.map(str::to_owned);
        let found = place_env(&role, &all, None, None).unwrap();
        assert_eq!((found.selected.name.as_str(), found.layer), (chosen, 2));
        assert_eq!(found.spec, spec, "{default:?}");
    }
}

/// REQ-DAEMON-012, REQ-ENVDRV-008: one whose driver does not say what of a machine it serves is
/// gone to by a role that declares any of it only where somebody, or the flow, names it.
#[test]
fn a_machine_that_does_not_say_what_it_serves_is_gone_to_where_it_is_named() {
    let mut role = role(None, &["GPUEnvMixin"], gpus(2));
    let silent = |name: &str| Machine {
        capabilities: vec![],
        unsaid: true,
        ..machine(name, true, gpus(8))
    };
    let all = [silent("silent"), machine("says", true, gpus(4))];
    let chosen = |role: &EnvRole, all: &[Machine], given: Option<&Machine>| {
        let found = place_env(role, all, given, None);
        found
            .map(|one| one.selected.name.clone())
            .map_err(|why| why.kind)
    };
    assert_eq!(chosen(&role, &all, None), Ok("says".to_owned()));
    let missing = Err("CapabilityMissing".to_owned());
    assert_eq!(chosen(&role, &all[..1], None), missing);
    assert_eq!(chosen(&role, &all, Some(&all[0])), Ok("silent".to_owned()));
    role.default_env = Some("ssh@silent".into());
    assert_eq!(chosen(&role, &all, None), Ok("silent".to_owned()));
    // What it was asked for of anything else is held to as ever.
    role.capabilities.push("TapeEnvMixin".into());
    assert_eq!(chosen(&role, &all, Some(&all[0])), missing);
    role.capabilities.clear();
    role.default_env = None;
    assert_eq!(chosen(&role, &all, None), Ok("silent".to_owned()));
}

/// REQ-DAEMON-012: a machine nobody opted in is passed over, and nothing else is `ResourceUnmet`.
#[test]
fn a_role_given_none_never_falls_to_a_machine_not_opted_in() {
    let mut role = role(None, &["GPUEnvMixin"], gpus(2));
    role.default_env = Some("ssh@prod-box/srv/work".into());
    let all = [machine("prod-box", false, gpus(8))];
    let why = place_env(&role, &all, None, None).unwrap_err();
    assert_eq!(why.kind, "ResourceUnmet");
    assert_eq!(
        why.message,
        "work: no opt-in (auto=True) machine available for auto-selection"
    );
}

/// REQ-DAEMON-012, REQ-FLOW-009: a flow given no `flow_env` runs on this machine where nothing opted
/// in will do, if this machine will, and a `LocalEnv` role is wherever the flow runs.
#[test]
fn a_flow_given_no_environment_runs_here() {
    let here = Machine {
        driver: "local".into(),
        spec: "local/srv/work".into(),
        has: gpus(0),
        ..Machine::default()
    };
    let (prod, gpu) = (
        machine("prod-box", false, gpus(8)),
        machine("gpu-box", true, gpus(8)),
    );
    let chosen = |role: &EnvRole, all: &[Machine], here: Option<&Machine>| {
        let found = place_env(role, all, None, here);
        found
            .map(|one| (one.spec, one.layer))
            .map_err(|why| why.kind)
    };
    let mut any = role(None, &[], Amounts::default());
    let local = Ok(("local/srv/work".to_owned(), 2));
    let remote = Ok(("ssh@gpu-box/srv/work".to_owned(), 2));
    let alone = [prod.clone()];
    let both = [prod.clone(), gpu.clone()];
    assert_eq!(chosen(&any, &alone, Some(&here)), local);
    assert_eq!(chosen(&any, &both, Some(&here)), remote);
    any.default_env = Some("local".into());
    assert_eq!(chosen(&any, &both, Some(&here)), local);
    let unmet = Err("ResourceUnmet".to_owned());
    assert_eq!(chosen(&any, &alone, None), unmet);
    // A saved machine nobody opted in is not fallen to by being called this one.
    assert_eq!(chosen(&any, &[], Some(&prod)), unmet);
    let needs = role(None, &[], gpus(2));
    assert_eq!(chosen(&needs, &alone, Some(&here)), unmet);
    let flows_own = EnvRole {
        local: true,
        ..needs
    };
    assert_eq!(chosen(&flows_own, &both, Some(&here)), unmet);
    assert_eq!(
        chosen(&flows_own, &both, Some(&prod)),
        Ok(("ssh@prod-box/srv/work".into(), 2))
    );
    assert_eq!(chosen(&flows_own, &both, None), unmet);
}

/// REQ-DAEMON-013: one given is taken though not opted in, and refused with nothing in its place.
#[test]
fn a_machine_given_is_taken_or_refused() {
    let role = role(None, &["GPUEnvMixin"], gpus(2));
    let (prod, small) = (
        machine("prod-box", false, gpus(4)),
        machine("small", true, gpus(0)),
    );
    let eligible = [machine("eligible", true, gpus(8))];
    let found = place_env(&role, &eligible, Some(&prod), None).unwrap();
    assert_eq!((found.selected, found.layer), (&prod, 3));
    let why = place_env(&role, &eligible, Some(&small), None).unwrap_err();
    assert_eq!(why.kind, "ResourceUnmet");
}

/// REQ-DAEMON-011: an agent of another harness than its role is bound to, or without a mixin the role
/// declares, is refused.
#[test]
fn an_agent_that_is_not_what_its_role_declares_is_refused() {
    let role = agent_role(Some("claude"), &["ForkAgentMixin"], &[]);
    let said = |one: &Nous| holds_agent(&role, one).map_err(|why| why.kind);
    let bare = Nous {
        capabilities: vec![],
        ..nous("claude/sonnet")
    };
    let missing = Err("CapabilityMissing".to_owned());
    assert_eq!(said(&nous("claude/sonnet")), Ok(()));
    assert_eq!(said(&nous("codex/gpt-5")), missing);
    assert_eq!(said(&bare), missing);
}

/// REQ-DAEMON-011: an agent whose harness takes no tool of a mode the role declares is refused.
#[test]
fn an_agent_that_takes_no_such_tool_is_refused() {
    let one = |takes: &[Mode]| Nous {
        reflective: takes.to_vec(),
        ..nous("raw/x")
    };
    let said = |tools: &[Mode], takes: &[Mode]| {
        let held = holds_agent(&agent_role(None, &[], tools), &one(takes));
        held.map_err(|why| (why.kind, why.message))
    };
    let missing = |why: &str| Err(("CapabilityMissing".to_owned(), why.to_owned()));
    assert_eq!(
        said(&[Mode::Mcp, Mode::Cli], &[Mode::Mcp, Mode::Cli]),
        Ok(())
    );
    assert_eq!(
        said(&[Mode::Mcp], &[Mode::Cli]),
        missing(
            "coder: declares mcp-mode tools, which raw cannot be handed; declare them mode='cli'"
        )
    );
    assert_eq!(
        said(&[Mode::Mcp], &[]),
        missing("coder: declares mcp-mode tools, which raw cannot be handed")
    );
    assert_eq!(
        said(&[Mode::Cli], &[Mode::Mcp]),
        missing("coder: declares cli-mode tools, and raw has no shell to run them")
    );
}

fn amounts() -> impl Strategy<Value = Amounts> {
    let one = || prop::option::of(0_u64..4);
    (one(), one(), one(), one()).prop_map(|(cpu_count, memory, gpu_count, gpu_memory)| Amounts {
        cpu_count,
        memory,
        gpu_count,
        gpu_memory,
    })
}

fn mixins() -> impl Strategy<Value = Vec<String>> {
    prop::sample::subsequence(MIXINS.to_vec(), 0..=4).prop_map(|all| words(&all))
}

/// Whatever somebody may have written after `auto =`, or nothing at all.
fn auto() -> impl Strategy<Value = Option<Value>> {
    prop_oneof![
        2 => Just(Some(json!(true))),
        2 => Just(None),
        1 => Just(Some(json!(false))),
        1 => Just(Some(Value::Null)),
        1 => any::<i64>().prop_map(|one| Some(json!(one))),
        1 => prop_oneof![Just("true"), Just("True"), Just("yes"), Just("1")]
            .prop_map(|one| Some(json!(one))),
        1 => Just(Some(json!([true]))),
        1 => Just(Some(json!({"auto": true}))),
    ]
}

/// A saved machine, the entry it was read from beside it.
fn saved() -> impl Strategy<Value = (Option<Value>, Machine)> {
    let driver = prop::sample::select(vec!["ssh", "docker"]);
    (driver, "[a-c]", auto(), amounts(), mixins()).prop_map(|(driver, name, auto, has, can)| {
        let mut entry = json!({"workdir": "/srv/work"});
        if let Some(auto) = &auto {
            entry["auto"] = auto.clone();
        }
        let read = Machine::saved(driver, &name, &entry);
        let machine = Machine {
            has,
            capabilities: can,
            ..read
        };
        (auto, machine)
    })
}

fn any_role() -> impl Strategy<Value = EnvRole> {
    let driver = prop::option::of(prop::sample::select(vec!["ssh", "docker"]));
    let default = prop::option::of("(ssh|docker)(@[a-c](/srv/work|/else)?)?|[a-c]");
    (driver, mixins(), amounts(), default).prop_map(|(driver, wants, asks, default_env)| {
        let wants: Vec<&str> = wants.iter().map(String::as_str).collect();
        EnvRole {
            default_env,
            ..role(driver, &wants, asks)
        }
    })
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(512))]

    /// INV-DAEMON-004: an entry is opted in by the boolean `true` and by nothing else.
    #[test]
    fn a_machine_is_opted_in_by_true_alone((auto, machine) in saved()) {
        prop_assert_eq!(machine.auto, auto == Some(json!(true)));
    }

    /// INV-DAEMON-005: a role given none falls to nothing but a machine opted in that holds all
    /// the role declares, and is refused where there is none.
    #[test]
    fn nothing_is_fallen_to_but_a_machine_opted_in(
        role in any_role(),
        all in prop::collection::vec(saved(), 0..6),
        (_, called_here) in saved(),
        is_said in any::<bool>(),
    ) {
        let machines: Vec<Machine> = all.iter().map(|one| one.1.clone()).collect();
        let eligible = all.iter().any(|(auto, one)| {
            *auto == Some(json!(true)) && holds_env(&role, one).is_ok()
        });
        let here = is_said.then_some(&called_here);
        match place_env(&role, &machines, None, here) {
            Ok(found) => {
                let at = machines.iter().position(|one| std::ptr::eq(one, found.selected));
                prop_assert_eq!(&all[at.unwrap()].0, &Some(json!(true)));
                prop_assert!(holds_env(&role, found.selected).is_ok());
                prop_assert_eq!(found.layer, 2);
            }
            Err(why) => {
                prop_assert!(!eligible, "{}", why.message);
                prop_assert!(["ResourceUnmet", "CapabilityMissing"].contains(&why.kind.as_str()));
            }
        }
    }

    /// REQ-DAEMON-013: one given is the answer or the refusal, whatever else there is.
    #[test]
    fn one_given_is_never_replaced(
        role in any_role(),
        (_, given) in saved(),
        all in prop::collection::vec(saved(), 0..4),
    ) {
        let machines: Vec<Machine> = all.into_iter().map(|one| one.1).collect();
        match place_env(&role, &machines, Some(&given), None) {
            Ok(found) => prop_assert!(std::ptr::eq(found.selected, &given) && found.layer == 3),
            Err(why) => prop_assert_eq!(Err(why), holds_env(&role, &given)),
        }
    }
}
