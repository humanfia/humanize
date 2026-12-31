//! REQ-DAEMON-029, REQ-DAEMON-030, REQ-DAEMON-031, asyncapi.yaml: several clients at once on one
//! epic, and on one chat. What each does is drawn from a seed, which is said where a sequence
//! fails, and which of them is first is left to the machine; what became of all of it is held to
//! what is stated.

mod chatting;
mod common;
mod hands;

use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::thread;

use hands::Lane;

/// How many sequences may fail before no other is begun.
const MOST: usize = 4;

/// Has so many sequences, from a seed on, several beside each other.
fn each(from: u64, count: u64, does: impl Fn(&mut Lane, u64) + Sync) {
    let next = AtomicU64::new(from);
    let failed = Mutex::new(Vec::new());
    let goes = || {
        let mut lane = Lane::new();
        loop {
            let seed = next.fetch_add(1, Ordering::Relaxed);
            // A few that failed say enough.
            if seed >= from + count || failed.lock().unwrap().len() >= MOST {
                return;
            }
            let went = catch_unwind(AssertUnwindSafe(|| does(&mut lane, seed)));
            if went.is_err() {
                eprintln!("--- the seed of what failed is {seed}");
                failed.lock().unwrap().push(seed);
                lane = Lane::new();
            }
        }
    };
    thread::scope(|scope| {
        for _ in 0..4 {
            scope.spawn(goes);
        }
    });
    let failed = failed.into_inner().unwrap();
    assert!(failed.is_empty(), "the seeds {failed:?} failed");
}

#[test]
fn req_daemon_030_req_daemon_031_several_clients_share_an_epic() {
    each(0, 90, Lane::epic);
}

#[test]
fn one_that_falls_behind_an_epic_comes_back() {
    each(0, 1, Lane::flood);
}

#[test]
fn req_daemon_029_req_daemon_030_an_epic_ends_with_nobody_there() {
    each(0, 4, Lane::unseen);
}

#[test]
fn req_daemon_030_several_clients_share_a_chat() {
    each(0, 24, Lane::chat);
}

#[test]
fn req_daemon_029_several_clients_carry_one_epic_on() {
    each(0, 4, Lane::resumes);
}

/// The same, a thousand times over, from a seed nobody has had.
#[test]
#[ignore = "it takes a long while"]
fn many_more_epics() {
    let from = rand::random::<u32>().into();
    eprintln!("from {from} on");
    each(from, 1000, Lane::epic);
}

#[test]
#[ignore = "it takes a long while"]
fn many_more_chats() {
    let from = rand::random::<u32>().into();
    eprintln!("from {from} on");
    each(from, 1000, Lane::chat);
}
