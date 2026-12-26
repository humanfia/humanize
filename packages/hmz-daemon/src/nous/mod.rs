//! Virtual nous: the routes a turn may take, and which one it takes next.
//!
//! A concrete nous is a harness, an account, a model and an effort; a virtual one is a name for
//! a graph of others. Each is tried again as it says, and then goes on to its `then`.

pub mod answers;
pub mod book;
pub mod graph;
pub mod names;
pub mod reading;
pub mod routes;
pub mod scan;
pub mod seen;
#[cfg(test)]
mod tests;
mod turn;
pub mod walk;
