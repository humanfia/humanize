//! What a run's profiles hold: the programs its agents ran, and where its flow was.

use std::collections::HashMap;
use std::fs;
use std::path::Path;

use crate::wire::flow::Sample;
use serde_json::Value;

/// The programs a run started, a line as each is first seen and another as it goes.
pub const PROFILE: &str = "profile.jsonl";
/// Where the run's flow was, a line to each stretch.
pub const FLOW_PROFILE: &str = "flow-profile.jsonl";

/// How far apart the end of one sample and the start of the next may be, in seconds, and the two
/// be one stretch: what adding up epoch seconds is out by, and far less than an interval.
const JOINED: f64 = 1e-5;

/// One thread of a program, in epoch seconds.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Thread {
    pub tid: i64,
    pub began: f64,
    pub ended: f64,
    /// Seconds of processor time it had used, of the user's and the system's.
    pub cpu: f64,
}

/// One program a run ran, as it was sampled.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Program {
    pub pid: i64,
    pub ppid: i64,
    pub name: String,
    pub argv: Vec<String>,
    /// As the operating system says it, until its profile is read whole.
    pub began: f64,
    /// When it was first sampled, or 0 for one that does not say.
    pub seen: f64,
    pub ended: f64,
    /// By their ids, and none where the platform says none.
    pub threads: Vec<Thread>,
}

impl Program {
    pub fn label(&self) -> String {
        format!("{} · {}", self.name, self.pid)
    }

    /// Its threads, or the one of a program whose threads are not known.
    pub fn tracks(&self) -> Vec<Thread> {
        if !self.threads.is_empty() {
            return self.threads.clone();
        }
        vec![Thread {
            tid: self.pid,
            began: self.began,
            ended: self.ended,
            cpu: 0.0,
        }]
    }

    fn read(said: &Value) -> Option<Self> {
        let text = |one: &Value| one.as_str().map(str::to_owned);
        let began = said["began"].as_f64()?;
        let or = |name: &str, other: f64| {
            let held = said[name].as_f64().filter(|one| *one != 0.0);
            held.unwrap_or(other)
        };
        let threads = said["threads"].as_array().into_iter().flatten();
        let threads = threads.filter_map(|one| match one.as_array()?.as_slice() {
            [tid, began, ended, cpu] => Some(Thread {
                tid: tid.as_i64()?,
                began: began.as_f64()?,
                ended: ended.as_f64()?,
                cpu: cpu.as_f64()?,
            }),
            _ => None,
        });
        Some(Self {
            pid: said["pid"].as_i64()?,
            ppid: said["ppid"].as_i64().unwrap_or(0),
            name: text(&said["name"]).unwrap_or_default(),
            argv: said["argv"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(text)
                .collect(),
            began,
            seen: or("seen", 0.0),
            ended: or("ended", began),
            threads: threads.collect(),
        })
    }
}

/// Every object of a file of JSON lines, less whatever is not one: nothing where there is none.
fn lines(at: &Path) -> Vec<Value> {
    let data = fs::read(at).unwrap_or_default();
    let held = data.split(|one| *one == b'\n');
    let held = held.filter_map(|line| serde_json::from_slice(line).ok());
    held.filter(Value::is_object).collect()
}

/// The programs of an epic, by when they started: the last line of each is what is read.
pub fn programs(epic: &Path) -> Vec<Program> {
    let mut held: Vec<Program> = Vec::new();
    let mut known = HashMap::new();
    for one in lines(&epic.join(PROFILE)).iter().filter_map(Program::read) {
        let at = *known
            .entry((one.pid, one.began.to_bits()))
            .or_insert(held.len());
        if at < held.len() {
            held[at] = one;
        } else {
            held.push(one);
        }
    }
    held.sort_by(|one, other| {
        let by = one.began.total_cmp(&other.began);
        by.then(one.pid.cmp(&other.pid))
    });
    lined_up(held)
}

/// The same programs, timed by the clock rather than from when the machine booted.
///
/// The system works a start out from a boot time that is an estimate, half a second out at
/// times, but out alike for all. A program is seen within a sample of starting, so the smallest
/// gap of a profile between the two is how far out it is.
fn lined_up(mut held: Vec<Program>) -> Vec<Program> {
    let seen = held.iter().filter(|one| one.seen != 0.0);
    let Some(by) = seen.map(|one| one.seen - one.began).reduce(f64::min) else {
        return held;
    };
    for one in held.iter_mut().filter(|one| one.seen != 0.0) {
        one.began = (one.began + by.max(0.0)).min(one.ended);
    }
    held
}

/// Where the flow of an epic was, in order: nothing where that was not profiled.
pub fn samples(epic: &Path) -> Vec<Sample> {
    let held = lines(&epic.join(FLOW_PROFILE)).into_iter();
    let read = |one| serde_json::from_value(one).ok();
    let mut held: Vec<Sample> = held.filter_map(read).collect();
    held.sort_by(|one, other| one.t.total_cmp(&other.t));
    held
}

/// Whether a sample starting at `t` goes on from another, with nothing between.
pub fn joined(one: &Sample, t: f64) -> bool {
    (one.t + one.dt - t).abs() <= JOINED
}

/// One frame a flow was in, for as long as it stayed there, in epoch seconds.
#[derive(Debug, Clone, PartialEq)]
pub struct Frame {
    /// `function file:line`.
    pub name: String,
    pub began: f64,
    pub ended: f64,
    /// How many frames are outside it.
    pub depth: usize,
}

/// The frames some samples were in, each before those nested in it: a frame of one sample and
/// of the next, under the same frames, is one across both.
pub fn frames(held: &[Sample]) -> Vec<Frame> {
    let mut frames: Vec<Frame> = Vec::new();
    let mut open: Vec<usize> = Vec::new();
    let mut last: Option<&Sample> = None;
    for one in held {
        if last.is_some_and(|last| !joined(last, one.t)) {
            open.clear();
        }
        // Up to where this one starts, exactly: a frame left here must not overlap the next by
        // what the floats are out by, or it would not nest.
        for at in &open {
            frames[*at].ended = one.t;
        }
        last = Some(one);
        let shared = open.iter().zip(&one.stack);
        let shared = shared.take_while(|(at, name)| frames[**at].name == **name);
        open.truncate(shared.count());
        for depth in open.len()..one.stack.len() {
            open.push(frames.len());
            frames.push(Frame {
                name: one.stack[depth].clone(),
                began: one.t,
                ended: one.t,
                depth,
            });
        }
        for at in &open {
            frames[*at].ended = one.t + one.dt;
        }
    }
    frames
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    fn sample(t: f64, dt: f64, stack: &[&str]) -> Sample {
        let stack = stack.iter().map(|one| (*one).to_owned()).collect();
        Sample { t, dt, stack }
    }

    fn wrote(epic: &Path, name: &str, lines: &[Value], more: &str) {
        let lines: String = lines.iter().map(|one| format!("{one}\n")).collect();
        fs::write(epic.join(name), lines + more).unwrap();
    }

    #[test]
    fn the_last_line_of_a_program_is_what_is_read() {
        let epic = tempfile::tempdir().unwrap();
        assert!(programs(epic.path()).is_empty());
        let ran = |event, pid, began: f64, ended: f64| {
            json!({"event": event, "pid": pid, "ppid": 1, "name": "make", "argv": ["make", "all"],
                "began": began, "seen": began + 0.5, "ended": ended,
                "threads": [[pid, began, ended, 0.25], [1, 2]]})
        };
        let lines = [
            ran("ran", 9, 20.0, 20.5),
            ran("ran", 7, 10.0, 10.5),
            ran("left", 9, 20.0, 30.0),
            json!([1]),
            json!({"pid": 5}),
            json!({"pid": 4, "began": 40.0}),
        ];
        wrote(epic.path(), PROFILE, &lines, "{\"pid\": 1, \"beg");
        let held = programs(epic.path());
        assert_eq!(held.len(), 3);
        assert_eq!(held[0].label(), "make · 7");
        assert_eq!((held[0].began, held[0].ended), (10.5, 10.5));
        assert_eq!((held[1].began, held[1].ended), (20.5, 30.0));
        // One that says no more than when it began ended then.
        assert_eq!((held[2].began, held[2].ended), (40.0, 40.0));
        let thread = Thread {
            tid: 9,
            began: 20.0,
            ended: 30.0,
            cpu: 0.25,
        };
        assert_eq!(held[1].threads, [thread]);
    }

    #[test]
    fn starts_are_moved_by_the_smallest_gap() {
        let one = |pid, began, seen| Program {
            pid,
            began,
            seen,
            ended: 100.0,
            ..Program::default()
        };
        let starts = |held: Vec<Program>| -> Vec<f64> {
            lined_up(held).iter().map(|one| one.began).collect()
        };
        let held = vec![one(1, 10.0, 10.75), one(2, 20.0, 20.5), one(3, 30.0, 0.0)];
        assert_eq!(starts(held), [10.5, 20.5, 30.0]);
        // Seen before it started is a clock that went back: nothing to correct by.
        assert_eq!(starts(vec![one(1, 10.0, 9.0)]), [10.0]);
        assert_eq!(starts(vec![one(1, 10.0, 0.0)]), [10.0]);
        // Nor is any moved past its own end, which for one never said to have ended is where it
        // began.
        let short = Program {
            ended: 20.25,
            ..one(2, 20.0, 20.5)
        };
        assert_eq!(starts(vec![one(1, 10.0, 10.75), short]), [10.5, 20.25]);
        let epic = tempfile::tempdir().unwrap();
        let line = json!({"pid": 1, "began": 10.0, "seen": 10.5});
        wrote(epic.path(), PROFILE, &[line], "");
        let held = programs(epic.path());
        assert_eq!((held[0].began, held[0].ended), (10.0, 10.0));
    }

    #[test]
    fn a_frame_shared_by_samples_running_is_one() {
        let held = [
            sample(0.0, 1.0, &["main", "read"]),
            sample(1.0, 1.0, &["main", "read", "json"]),
            sample(2.0, 1.0, &["main", "wait"]),
            sample(5.0, 1.0, &["main"]),
        ];
        let said = frames(&held);
        let said: Vec<_> = said
            .iter()
            .map(|one| (one.name.as_str(), one.began, one.ended, one.depth))
            .collect();
        assert_eq!(
            said,
            [
                ("main", 0.0, 3.0, 0),
                ("read", 0.0, 2.0, 1),
                ("json", 1.0, 2.0, 2),
                ("wait", 2.0, 3.0, 1),
                ("main", 5.0, 6.0, 0),
            ]
        );
    }

    #[test]
    fn samples_are_read_in_order_and_a_torn_line_is_none() {
        let epic = tempfile::tempdir().unwrap();
        assert!(samples(epic.path()).is_empty());
        let lines = [
            json!({"t": 2.0, "dt": 0.5, "stack": ["b"]}),
            json!({"t": 1.0, "dt": 0.5, "stack": ["a"]}),
            json!({"t": 1.0}),
        ];
        wrote(epic.path(), FLOW_PROFILE, &lines, "{\"t\"");
        let expected = [sample(1.0, 0.5, &["a"]), sample(2.0, 0.5, &["b"])];
        assert_eq!(samples(epic.path()), expected);
    }
}
