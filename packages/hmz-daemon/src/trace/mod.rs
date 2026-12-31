//! Traces and timelines of a run, and what is sampled while it goes.
//!
//! A run's sessions are read out of the logs their CLIs keep, by the drivers of those CLIs, and
//! drawn beside the programs it started and where its flow was. [`chrome`] draws them as a Chrome
//! trace, and [`timeline`] as an Exomyth timeline.

pub mod chrome;
pub mod collector;
mod digest;
pub mod drivers;
#[cfg(test)]
mod golden;
pub mod noted;
pub mod own;
pub mod packing;
pub mod processes;
pub mod profile;
pub mod record;
pub mod runs;
pub mod sampler;
pub mod text;
pub mod timeline;
pub mod when;
