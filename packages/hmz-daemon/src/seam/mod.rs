//! What the parts of the daemon and its runners know of each other.
//!
//! Every trait here stands between two parts written apart: whoever calls one names the trait,
//! and [`fake`] has a double of each to test against. A change here is a change to every part.
//!
//! - [`failure`]: what stops a turn, a call or a run, as the flow API names it.
//! - [`money`]: what is spent, and what may be.
//! - [`agent`]: one coding agent and its conversations.
//! - [`env`]: one working directory on one machine.
//! - [`spot`]: where a session works, and how that is reached.
//! - [`flow`]: a flow found by a name, what it declares, and what runs one.
//! - [`run`]: a flow or a chat a host drives, and whoever is outside it.
//! - [`record`]: what a run writes down as it happens.
//! - [`reach`]: what opens agents and environments, and what they are kept and charged by.

pub mod agent;
pub mod env;
pub mod failure;
#[cfg(any(test, feature = "fakes"))]
pub mod fake;
pub mod flow;
pub mod money;
pub mod reach;
pub mod record;
pub mod run;
pub mod spot;

pub use failure::Failure;
