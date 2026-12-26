//! What is watched across runs: spending, progress and the notices sent of them.
//!
//! [`following`] works out how one run stands from the messages its host sends, and is what an
//! epic subscription that asked for `figures` is told by. [`notices`] looks at every host of this
//! machine, and says what is news.

pub mod bill;
pub mod following;
pub mod graph;
mod logs;
pub mod notices;
pub mod said;
pub mod tally;
