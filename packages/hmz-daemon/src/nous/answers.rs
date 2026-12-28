//! What a turn that failed is owed, by the kind of failure and by how its nous waits.

/// Every way of waiting between tries, with what each is, plainest first.
pub const POLICIES: [(&str, &str); 6] = [
    ("none", "try again at once, with no wait at all"),
    ("constant", "the same wait every time: 1s, 1s, 1s"),
    ("linear", "one second longer each time: 1s, 2s, 3s"),
    ("exponential", "twice as long each time: 1s, 2s, 4s, 8s"),
    (
        "exponential-jitter",
        "exponential, each wait anywhere up to it -- for agents failing at once",
    ),
    ("fibonacci", "the Fibonacci sequence: 1s, 1s, 2s, 3s, 5s"),
];

/// Every way a balance node picks, with what each picks, the default first.
pub const STRATEGIES: [(&str, &str); 6] = [
    ("shuffle", "at random, each as often as its weight says"),
    (
        "round-robin",
        "each in turn, each as often as its weight says",
    ),
    ("least-busy", "the one taking the fewest turns right now"),
    (
        "latency",
        "the one whose turns have answered fastest lately",
    ),
    (
        "usage",
        "the one that has spent the fewest tokens in the last minute",
    ),
    ("cost", "the one whose model is cheapest per token"),
];

/// Every class a failure is of.
pub const FAULTS: [&str; 12] = [
    "contended",
    "spent",
    "throttled",
    "refused",
    "unlisted",
    "retired",
    "missing",
    "sandboxed",
    "unmirrored",
    "fenced",
    "killed",
    "dropped",
];

/// The longest any one wait may be, in seconds.
const CEILING: f64 = 60.0;
/// How far a backoff is worked out before it is past the ceiling anyway.
const CLIMBED: i64 = 64;

/// What a turn is owed after one kind of failure.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Answer {
    /// The fewest more goes at a concrete nous, whatever it says.
    pub tries: i64,
    /// Whether no other go is taken, whatever the nous says.
    pub held: bool,
    /// Whether another go waits a second at least, whatever the nous says.
    pub paced: bool,
    /// The shortest another go may wait, in seconds.
    pub least: f64,
}

/// What a failure of a class is owed, or of none: nothing but what its nous says.
pub fn answers(fault: &str) -> Answer {
    let (tries, held, paced, least) = match fault {
        // Only a wait answers a service that says there were too many requests.
        "throttled" | "spent" => (1, false, false, CEILING / 2.0),
        // No other go could come out of these differently.
        "refused" | "unlisted" | "retired" | "missing" | "unmirrored" | "fenced" | "sandboxed" => {
            (0, true, false, 0.0)
        }
        // Another turn holds the store both share, for a moment.
        "contended" => (3, false, true, 0.0),
        "dropped" => (1, false, false, 0.0),
        "killed" => (1, false, true, 0.0),
        _ => (0, false, false, 0.0),
    };
    Answer {
        tries,
        held,
        paced,
        least,
    }
}

pub fn is_policy(name: &str) -> bool {
    POLICIES.iter().any(|one| one.0 == name)
}

/// How long to wait before a try, in seconds, `attempt` counting the first as 1. `draw` gives a
/// number from 0 up to 1, for the policy that waits at random.
pub fn waits(policy: &str, attempt: i64, draw: impl FnOnce() -> f64) -> f64 {
    let over = (attempt - 1).clamp(0, CLIMBED);
    if over == 0 {
        return 0.0;
    }
    let doubled = || 2f64.powi(i32::try_from(over).unwrap_or(i32::MAX) - 1);
    let held = match policy {
        "none" => 0.0,
        "constant" => 1.0,
        "linear" => over as f64,
        "exponential" => doubled(),
        "fibonacci" => {
            (1..over)
                .fold((0.0, 1.0), |(was, now), _| (now, was + now))
                .1
        }
        _ => doubled() * draw(),
    };
    held.min(CEILING)
}

/// How long to wait before a nous that says `policy` is tried again after a failure.
pub fn owed(answer: &Answer, policy: &str, attempt: i64, draw: impl FnOnce() -> f64) -> f64 {
    let paced = if answer.paced && attempt > 1 {
        1.0
    } else {
        0.0
    };
    waits(policy, attempt, draw).max(paced).max(answer.least)
}
