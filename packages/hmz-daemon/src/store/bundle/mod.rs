//! One run as one file somebody else can read, a gzipped tar without a credential in it, and
//! read back in as an epic of this machine.

mod export;
mod import;
mod manifest;
mod scrub;
mod staging;
mod strikes;
#[cfg(test)]
mod tests;

pub use export::{Laying, bundle, laid_out};
pub use import::{imported, placed, whole};
pub use scrub::{REDACTED, plain};
pub use staging::Refused;
pub use strikes::Strikes;

/// What a bundle's name ends in.
pub const EXTENSION: &str = ".hmzepic";
/// What one is sent as.
pub const TYPE: &str = "application/vnd.hmz.epic+gzip";
