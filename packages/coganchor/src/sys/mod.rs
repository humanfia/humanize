//! The Linux facilities the cog's supervisor stands on.
//!
//! x86-64 and aarch64 only; any other architecture fails to build rather than ship an
//! untested register map.

pub mod procfs;
pub mod ptrace;
pub mod syscalls;
pub mod trap;

pub use syscalls::{ARCH, Arch};
