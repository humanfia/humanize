//! Black-box tests of the client of the coganchor controller, against `protocol/coganchor`:
//! the real program in a home of its own ([`machines`]), and a controller that a test writes
//! ([`session`], [`given_up`]).

#[path = "../common/mod.rs"]
mod common;
mod far;
mod given_up;
mod machines;
mod session;

use common::processes;
