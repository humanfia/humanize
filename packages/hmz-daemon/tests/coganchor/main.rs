//! Black-box tests of the client of the coganchor controller, against `protocol/coganchor`:
//! the real program in a home of its own ([`machines`]), and a controller that a test writes
//! ([`session`], [`given_up`]).

mod far;
mod given_up;
mod machines;
#[path = "../common/processes.rs"]
#[allow(dead_code)]
mod processes;
mod session;
