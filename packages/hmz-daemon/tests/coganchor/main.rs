//! Black-box tests of the client of the coganchor controller, against `protocol/coganchor`:
//! the real program in a home of its own ([`machines`]), and a controller that a test writes
//! ([`session`], [`given_up`]). What a harness driver has the daemon start by the real one is held
//! to `protocol/harnessdriver` in [`programs`].

#[path = "../common/mod.rs"]
mod common;
mod far;
mod given_up;
mod machines;
mod programs;
mod session;

use common::processes;
