//! `hmz-daemon`: Pure Rust single-executable Humanize daemon & pure-protocol plugin supervisor.
// `lifecycle::logs` instead: that panics where the log cannot be written.
#![deny(clippy::print_stderr)]

pub mod accounts;
pub mod aichan;
pub mod api;
pub mod backup;
pub mod catalog;
pub mod catalogue;
pub mod chat;
pub mod coganchor;
pub mod commands;
pub mod desk;
pub mod envs;
pub mod epic;
pub mod flow;
pub mod flow_ids;
pub mod flow_names;
pub mod flow_refs;
pub mod going;
pub mod harness;
pub mod host;
pub mod hosts;
pub mod ingress;
pub mod lifecycle;
pub mod nous;
pub mod placement;
pub mod places;
pub mod plugins;
pub mod reach;
pub mod rpc;
pub mod run;
pub mod runner;
pub mod runner_link;
pub mod seam;
pub mod server;
pub mod session;
pub mod store;
#[cfg(all(target_os = "linux", any(test, target_env = "musl")))]
mod strerror;
pub mod trace;
pub mod users;
mod walking;
pub mod watch;
pub mod wire;
#[cfg(test)]
mod worked;
mod yaml;
