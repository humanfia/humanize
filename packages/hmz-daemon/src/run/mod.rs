//! Starting an epic: what it is given checked against what its flow declares, the epic it picks up
//! found, and what is to run handed to what runs it.

pub mod admission;
pub mod asked;
pub mod budget;
pub mod drivers;
pub mod duration;
pub mod ending;
pub mod epic;
pub mod figures;
pub mod grounds;
pub mod holding;
pub mod items;
pub mod parts;
pub mod readied;
pub mod remembering;
pub mod resuming;
pub mod roles;
pub mod routes;
pub mod setting;
pub mod specs;
pub mod starting;

#[cfg(test)]
mod admitted;
#[cfg(test)]
mod ahead;
#[cfg(test)]
mod bench;
#[cfg(test)]
mod checking;
#[cfg(test)]
pub mod doubles;
#[cfg(test)]
mod hosted;
#[cfg(test)]
mod placed;
#[cfg(test)]
mod priced;
#[cfg(test)]
mod remembered;
#[cfg(test)]
mod resumed;
#[cfg(test)]
mod spelled;
#[cfg(test)]
pub(crate) mod stage;
#[cfg(test)]
mod stopping;
#[cfg(test)]
pub(crate) mod unrecorded;
pub mod waking;
