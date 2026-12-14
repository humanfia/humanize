//! Decode a tracee's path operands and plant an answered path in its memory.

use std::os::unix::ffi::OsStrExt;

use super::{AT_FDCWD, Call, Memory, Step};
use crate::cog::statepaths::{join, normpath};
use crate::proto::json::{from_os, to_os};
use crate::sys::ARCH;

/// Where `size` bytes may be written below the tracee's stack pointer, clear of the red zone
/// (`Registers.scratch`).
pub fn scratch(sp: u64, size: usize) -> u64 {
    sp.wrapping_sub(ARCH.red_zone).wrapping_sub(size as u64)
}

/// The parent directory of `path` (`os.path.dirname`).
pub(super) fn dirname(path: &str) -> &str {
    match path.rfind('/') {
        Some(0) => "/",
        Some(cut) => path[..cut].trim_end_matches('/'),
        None => "",
    }
}

/// Writes `path` into the tracee below its stack pointer, past the `taken` bytes earlier paths
/// of this call used, and points argument `arg` at it (`_plant`). Returns the bytes it took,
/// confirmed by reading them back, or `None` where it could not be written.
pub fn plant(
    memory: &dyn Memory,
    call: &mut Call,
    taken: usize,
    arg: usize,
    path: &str,
) -> Option<usize> {
    let mut blob = to_os(path).as_bytes().to_vec();
    blob.push(0);
    let address = scratch(call.sp, taken + blob.len());
    memory.write_mem(address, &blob).ok()?;
    if memory.read_mem(address, blob.len()).ok()? != blob {
        return None;
    }
    call.set_arg(arg, address);
    Some(blob.len())
}

/// The string at `addr`, `None` for a null pointer or one that cannot be read.
pub(super) fn cstring(memory: &dyn Memory, addr: u64) -> Option<String> {
    if addr == 0 {
        return None;
    }
    memory.read_cstring(addr).ok().map(|s| from_os(&s))
}

/// What descriptor `fd` names, where it is a path (`_fd_path`).
pub(super) fn fd_path(memory: &dyn Memory, fd: i32) -> Option<String> {
    memory.fd_path(fd).ok().filter(|p| p.starts_with('/'))
}

/// The path a syscall argument names, as the tracee spelled it but with `/proc` magic links
/// followed (`_raw`): an empty path is the descriptor's own file, a relative one is joined to
/// the working directory or the descriptor's, and routing normalizes the resulting name
/// lexically. An unresolvable magic link fails the call.
pub(super) fn raw(memory: &dyn Memory, dirfd: i32, addr: u64) -> Step<Option<String>> {
    let Some(said) = cstring(memory, addr) else {
        return Ok(None);
    };
    if said.is_empty() {
        return Ok(if dirfd == AT_FDCWD {
            None
        } else {
            fd_path(memory, dirfd)
        });
    }
    let named = if said.starts_with('/') {
        said
    } else {
        let base = if dirfd == AT_FDCWD {
            Some(memory.cwd()?)
        } else {
            fd_path(memory, dirfd)
        };
        let Some(base) = base else {
            return Ok(None);
        };
        join(&base, &said)
    };
    Ok(Some(normpath(&memory.resolve_magic(&named)?)))
}
