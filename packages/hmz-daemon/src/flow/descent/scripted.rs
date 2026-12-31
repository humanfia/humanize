//! What is ended of a table of processes that changes as it is looked at, in a set order.

use std::cell::{Cell, RefCell};
use std::collections::HashSet;
use std::rc::Rc;
use std::time::{Duration, Instant};

use proptest::prelude::*;

use super::{Descent, ENDING, Machine, Process, State};

const OWN: i32 = 10;
const ROOT: i32 = 20;
const BESIDE: i32 = 30;
const GROUP: i32 = 10;

fn one(pid: i32, parent: i32, group: i32) -> Process {
    Process {
        pid,
        parent,
        group,
        started: pid.cast_unsigned().into(),
        state: State::Goes,
    }
}

/// How a table changes just before it is looked at, by which look that is.
type Changes = Box<dyn Fn(usize, &mut Vec<Process>)>;

/// How it changes just before one is killed.
type Meanwhile = Box<dyn Fn(&mut Vec<Process>)>;

struct Table {
    all: RefCell<Vec<Process>>,
    changes: Changes,
    meanwhile: Meanwhile,
    looks: Cell<usize>,
    now: Cell<Instant>,
    sent: RefCell<Vec<(i32, i32)>>,
    /// Which were sent one.
    known: RefCell<HashSet<(i32, u64)>>,
    /// Those a signal that stops does nothing to, and those that may not be told anything.
    deaf: Vec<i32>,
    refused: Vec<i32>,
    /// The looks at which nothing can be read.
    unread: std::ops::Range<usize>,
    /// How long each look takes.
    takes: Duration,
}

impl Table {
    /// The runner, a program it started, and another of its own beside that.
    fn new(changes: impl Fn(usize, &mut Vec<Process>) + 'static) -> Self {
        let all = [
            one(OWN, 1, GROUP),
            one(ROOT, OWN, GROUP),
            one(BESIDE, OWN, GROUP),
        ];
        Self {
            all: RefCell::new(all.to_vec()),
            changes: Box::new(changes),
            meanwhile: Box::new(|_| {}),
            looks: Cell::new(0),
            now: Cell::new(Instant::now()),
            sent: RefCell::default(),
            known: RefCell::default(),
            deaf: Vec::new(),
            refused: Vec::new(),
            unread: 0..0,
            takes: Duration::from_millis(1),
        }
    }

    fn ends(&self) {
        Descent::new(self, (OWN, GROUP), ROOT).ends();
    }

    fn pids(&self) -> Vec<i32> {
        self.all.borrow().iter().map(|one| one.pid).collect()
    }

    fn told(&self) -> HashSet<i32> {
        self.sent.borrow().iter().map(|one| one.0).collect()
    }
}

impl Machine for Table {
    fn processes(&self) -> Option<Vec<Process>> {
        self.looks.set(self.looks.get() + 1);
        self.rests(self.takes);
        (self.changes)(self.looks.get(), &mut self.all.borrow_mut());
        let is_read = !self.unread.contains(&self.looks.get());
        is_read.then(|| self.all.borrow().clone())
    }

    fn sends(&self, to: &Process, signal: i32) -> bool {
        self.sent.borrow_mut().push((to.pid, signal));
        self.known.borrow_mut().insert(to.id());
        if self.refused.contains(&to.pid) {
            return false;
        }
        let mut all = self.all.borrow_mut();
        if signal == libc::SIGKILL {
            (self.meanwhile)(&mut all);
            all.retain(|one| one.id() != to.id());
            for one in all.iter_mut().filter(|one| one.parent == to.pid) {
                one.parent = 1;
            }
        } else if !self.deaf.contains(&to.pid) {
            let its = all.iter_mut().filter(|one| one.id() == to.id());
            // One that waits stops only once it no longer does.
            let its = its.filter(|one| one.state != State::Waits);
            its.for_each(|one| one.state = State::Stopped);
        }
        true
    }

    fn rests(&self, long: Duration) {
        self.now.set(self.now.get() + long);
    }

    fn now(&self) -> Instant {
        self.now.get()
    }
}

/// REQ-DAEMON-050: what one starts as it is being looked for is found, since it is killed only
/// once nobody new comes.
#[test]
fn what_is_started_meanwhile_is_ended_too() {
    let table = Table::new(|look, all| {
        // Each was starting one as it was stopped.
        match look {
            2 => all.push(one(21, ROOT, GROUP)),
            3 => all.push(one(22, 21, GROUP)),
            _ => {}
        }
    });
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE]);
    let sent = table.sent.borrow();
    let first = sent.iter().position(|one| one.1 == libc::SIGKILL).unwrap();
    assert!(sent[..first].iter().all(|one| one.1 == libc::SIGSTOP));
    let killed = [22, 21, ROOT].map(|pid| (pid, libc::SIGKILL));
    assert_eq!(sent[first..], killed, "the program last");
}

/// A number given to another process is no more what it was, nor is what that one starts.
#[test]
fn a_number_given_again_is_another_process() {
    let table = Table::new(|look, all| match look {
        1 => all.push(one(21, ROOT, GROUP)),
        2 => {
            all.retain(|one| one.pid != 21);
            let mut other = one(21, OWN, GROUP);
            other.started = 1000;
            all.extend([other, one(23, 21, GROUP)]);
        }
        _ => {}
    });
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE, 21, 23]);
    let sent = table.sent.borrow();
    assert!(!sent.contains(&(21, libc::SIGKILL)) && !table.told().contains(&23));
}

/// REQ-DAEMON-050: one that waits may do so in the midst of starting another, whichever of those it
/// started before are stopped: the signal it was sent gets to it only after that. It is not killed
/// until then, as what it started would have lost its parent before it was seen.
#[test]
fn what_one_that_waits_was_starting_is_ended_too() {
    for root_waits in [true, false] {
        let waits = if root_waits { ROOT } else { 21 };
        let mut table = Table::new(move |look, all| {
            if look == 1 {
                all.extend([one(21, ROOT, GROUP), one(22, waits, GROUP)]);
                let its = all.iter_mut().find(|one| one.pid == waits);
                its.unwrap().state = State::Waits;
            }
        });
        let is_started = Cell::new(false);
        table.meanwhile = Box::new(move |all| {
            if !is_started.replace(true) {
                all.push(one(23, waits, GROUP));
                let its = all.iter_mut().find(|one| one.pid == waits);
                its.unwrap().state = State::Stopped;
            }
        });
        table.ends();
        assert_eq!(table.pids(), [OWN, BESIDE], "{waits} waits");
        assert!(table.looks.get() < 15, "it is held up");
    }
}

/// One that never comes to rest is killed after a while like one that does not stop, and what it
/// started with it: one that waits for good, as at a disk that is gone, or that is said to be
/// stopped as a thread of it goes on.
#[test]
fn one_that_never_comes_to_rest_is_killed() {
    for (restless, state) in [
        (21, State::Waits),
        (21, State::Goes),
        (ROOT, State::Waits),
        (ROOT, State::Goes),
    ] {
        let mut table = Table::new(move |look, all| {
            if look == 1 {
                all.extend([one(21, ROOT, GROUP), one(22, 21, GROUP)]);
                let its = all.iter_mut().find(|one| one.pid == restless);
                its.unwrap().state = state;
            }
        });
        table.deaf = vec![restless];
        let since = table.now();
        table.ends();
        assert_eq!(table.pids(), [OWN, BESIDE], "{restless} {state:?}");
        assert!(table.now() < since + ENDING, "it is waited for");
    }
}

/// REQ-DAEMON-050: however long each look takes, as on a machine with too much to do, one is killed
/// only once it was stopped, since what it started after a look would have lost its parent.
#[test]
fn none_is_left_where_a_look_takes_longer_than_all_of_it_may() {
    for seconds in [1, 2, 3, 10] {
        let mut table = Table::new(|look, all| {
            let is_going = |one: &Process| one.pid == ROOT && one.state == State::Goes;
            if all.iter().any(is_going) {
                all.push(one(20 + i32::try_from(look).unwrap(), ROOT, GROUP));
            }
        });
        table.meanwhile = Box::new(|all| {
            let is_going = |one: &Process| one.pid == ROOT && one.state == State::Goes;
            if all.iter().any(is_going) && !all.iter().any(|one| one.pid == 29) {
                all.push(one(29, ROOT, GROUP));
            }
        });
        table.takes = Duration::from_secs(seconds);
        table.ends();
        assert_eq!(table.pids(), [OWN, BESIDE], "{seconds} s");
    }
}

/// One that may not be told anything and goes on starting others keeps this no longer than so many
/// looks take, after which all that was seen is killed.
#[test]
fn one_that_starts_others_for_good_is_let_be() {
    let mut table = Table::new(|look, all| {
        if look == 1 {
            all.push(one(21, ROOT, GROUP));
        }
        all.push(one(100 + i32::try_from(look).unwrap(), 21, GROUP));
    });
    table.refused = vec![21];
    table.takes = Duration::from_millis(100);
    table.ends();
    let looks = table.looks.get();
    assert!(looks < 200, "{looks}");
    let left = table.pids();
    assert!(
        left.starts_with(&[OWN, BESIDE, 21]) && left.len() <= 4,
        "{left:?}"
    );
}

/// What a parent that ended left is still what was seen of it before.
#[test]
fn what_loses_its_parent_once_it_was_seen_is_ended() {
    let table = Table::new(|look, all| match look {
        1 => all.extend([one(21, ROOT, GROUP), one(22, 21, GROUP)]),
        2 => {
            all.retain(|one| one.pid != 21);
            all.iter_mut().find(|one| one.pid == 22).unwrap().parent = 1;
        }
        _ => {}
    });
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE]);
}

/// What left both groups is told nothing, and what it started before that is ended.
#[test]
fn what_is_in_another_group_is_let_be() {
    let table = Table::new(|look, all| {
        if look == 1 {
            all.extend([one(21, ROOT, 21), one(22, 21, 21), one(23, 21, GROUP)]);
        }
    });
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE, 21, 22]);
    assert_eq!(table.told(), HashSet::from([ROOT, 23]));
}

/// One that never stops is killed all the same after a while, and one that may not be told
/// anything keeps none of the others there.
#[test]
fn one_that_does_not_stop_is_killed() {
    let more = |look: usize, all: &mut Vec<Process>| {
        if look == 1 {
            all.extend([one(21, ROOT, GROUP), one(22, ROOT, GROUP)]);
        }
    };
    let mut table = Table::new(more);
    table.deaf = vec![21];
    let since = table.now();
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE]);
    assert!(table.now() < since + ENDING, "it is waited for");

    let mut table = Table::new(more);
    table.refused = vec![21];
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE, 21]);
    assert!(table.looks.get() < 10, "it is not waited for");
}

/// Nobody is taken to have ended as nothing can be read for a while; and where that lasts, what was
/// stopped by then is killed all the same, and nobody left standing.
#[test]
fn what_cannot_be_read_is_not_over() {
    for unread in [1..4, 2..5, 3..1200, 3..usize::MAX] {
        let mut table = Table::new(|_, _| {});
        table.unread = unread.clone();
        table.ends();
        assert_eq!(table.pids(), [OWN, BESIDE], "{unread:?}");
    }
}

/// One stopped before by a person holds nothing up; one that waits for what it started
/// to become a program is as good as stopped once that is.
#[test]
fn one_that_stands_already_is_waited_for_no_longer() {
    let table = Table::new(|look, all| {
        if look == 1 {
            let (mut stopped, mut waits) = (one(21, ROOT, GROUP), one(22, ROOT, GROUP));
            (stopped.state, waits.state) = (State::Stopped, State::Waits);
            all.extend([stopped, waits, one(23, 22, GROUP)]);
        }
        // Once what it waits for has gone, it goes no further than to where the signal gets to it.
        let is_held = all.iter().any(|one| one.pid == 23);
        if let Some(waits) = all.iter_mut().find(|one| one.pid == 22 && !is_held) {
            waits.state = State::Stopped;
        }
    });
    table.ends();
    assert_eq!(table.pids(), [OWN, BESIDE]);
    assert!(table.looks.get() < 10, "it is held up");
}

/// The next number of a sequence that a seed sets.
fn drawn(seed: &Cell<u64>, below: u64) -> u64 {
    let next = seed.get().wrapping_mul(6_364_136_223_846_793_005);
    seed.set(next.wrapping_add(1_442_695_040_888_963_407));
    (seed.get() >> 33) % below
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(400))]

    /// REQ-DAEMON-050: whatever starts others, and whenever, none of them is left in the group;
    /// and nothing else is told anything.
    #[test]
    fn none_is_left_whatever_is_started_when(
        seed: u64,
        before in 1_usize..30,
        takes in prop_oneof![Just(1_u64), 1_u64..5000],
    ) {
        let started = Rc::new(Cell::new(1000));
        // One that waits ends that by starting another, at a look or as one is killed.
        let later = (Cell::new(seed), started.clone());
        let goes_on = Rc::new(move |all: &mut Vec<Process>, is_last: bool| {
            let (seed, started) = &later;
            for at in 0..all.len() {
                if all[at].state == State::Waits && (is_last || drawn(seed, 6) == 0) {
                    all[at].state = State::Goes;
                    started.set(started.get() + 1);
                    let next = all.iter().map(|one| one.pid).max().unwrap() + 1;
                    let new = one(next, all[at].pid, all[at].group);
                    all.push(Process { started: started.get(), ..new });
                }
            }
        });
        let meanwhile = goes_on.clone();
        let mut table = Table::new(move |look, all| {
            let seed = Cell::new(seed ^ (look as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15));
            let mut next = all.iter().map(|one| one.pid).max().unwrap().max(100);
            let times = if look == 1 { before } else { 1 };
            for _ in 0..times {
                for at in all.clone() {
                    // Not for ever, as what starts two each time outruns whoever stops them.
                    let is_going = at.state == State::Goes && at.pid != OWN;
                    if !is_going || look > 40 || drawn(&seed, 3) > 0 || all.len() > 300 {
                        continue;
                    }
                    if drawn(&seed, 3) == 0 {
                        let its = all.iter_mut().find(|one| one.id() == at.id());
                        its.unwrap().state = State::Waits;
                        continue;
                    }
                    next += 1;
                    let group = if drawn(&seed, 5) == 0 { next } else { at.group };
                    // Its number may be that of one that is there no more, and not when it started.
                    started.set(started.get() + 1);
                    all.push(Process { started: started.get(), ..one(next, at.pid, group) });
                }
            }
            // None waits for longer than forty of the shortest looks take.
            goes_on(all, look > 40 || takes > 40);
        });
        table.meanwhile = Box::new(move |all| meanwhile(all, false));
        table.takes = Duration::from_millis(takes);
        table.ends();
        let all = table.all.borrow();
        let mut beside = HashSet::from([OWN, BESIDE]);
        for one in all.iter() {
            // By who started it, as the table lists parents first.
            if beside.contains(&one.parent) {
                beside.insert(one.pid);
            }
        }
        let left: Vec<_> = all.iter().filter(|one| !beside.contains(&one.pid)).collect();
        prop_assert!(left.iter().all(|one| one.group != GROUP), "{left:?}");
        let known = table.known.borrow();
        let told: Vec<_> = all.iter().filter(|one| known.contains(&one.id())).collect();
        prop_assert!(told.is_empty(), "{told:?}");
    }
}
