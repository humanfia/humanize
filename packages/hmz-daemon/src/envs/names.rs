//! Where what is derived from a workdir is kept, under Humanize's state directory on the
//! machine the workdir is on.
//!
//! ```text
//! envs/<name>-<digest>/            one per workdir things are derived from
//!     clones/<id>-<digest>/        a temporary copy, kept until destroyed
//!     clones/<id>-<digest>.lock    held by the process holding the copy, on this machine
//!     scratch/<id>-<digest>/       a scratch directory, kept until destroyed
//!     worktrees/<ref>-<random>/    a worktree added with no directory of its own
//! ```
//!
//! Every name but a worktree's follows from the workdir and the id, which for what a flow asks for
//! is `<its own>/<first epic of the line>`: so a run that is resumed finds what it left, and no
//! other does.

use super::paths;

/// What everything derived is kept in.
const ENVS: &str = "envs";

/// Some text as much of a name as it can be, with anything else a `-`.
pub fn readable(text: &str, keep: usize) -> String {
    let mut said = String::new();
    let mut gap = false;
    for one in text.chars() {
        let plain = one.is_ascii_alphanumeric() || "._-".contains(one);
        if plain {
            said.push(one);
        } else if !gap {
            said.push('-');
        }
        gap = !plain;
    }
    let said = said.trim_matches(['.', '-']);
    let said = &said[..said.len().min(keep)];
    if said.is_empty() { "x" } else { said }.to_owned()
}

/// What tells two texts apart in a name: the BLAKE2b of 6 bytes of it.
pub fn digest(text: &str) -> String {
    hex::encode(blake2b6(text.as_bytes()))
}

/// Some random bytes, as hexadecimal digits.
pub fn random<const N: usize>() -> String {
    let mut bytes = [0; N];
    rand::fill(&mut bytes);
    hex::encode(bytes)
}

fn home_of(state: &str, source: &str) -> String {
    let name = match paths::name(source) {
        "" => "root",
        name => name,
    };
    let kept = format!("{}-{}", readable(name, 32), digest(source));
    paths::join(state, &format!("{ENVS}/{kept}"))
}

fn named(id: &str) -> String {
    format!("{}-{}", readable(id, 40), digest(id))
}

/// Where the temporary copy of a workdir under an id lives.
pub fn clone_dir(state: &str, source: &str, id: &str) -> String {
    format!("{}/clones/{}", home_of(state, source), named(id))
}

/// Where the scratch directory of a workdir under an id lives.
pub fn scratch_dir(state: &str, source: &str, id: &str) -> String {
    format!("{}/scratch/{}", home_of(state, source), named(id))
}

/// A fresh place for a worktree added from a workdir with no directory of its own.
pub fn worktree_dir(state: &str, source: &str, git_ref: Option<&str>) -> String {
    let readable = readable(git_ref.unwrap_or("head"), 32);
    let home = home_of(state, source);
    format!("{home}/worktrees/{readable}-{}", random::<4>())
}

/// Where the agents working on a machine keep their mirrors of it, on this one.
pub fn mirrors(state: &str, machine: &str) -> String {
    paths::join(state, &format!("{ENVS}/mirrors/{machine}"))
}

const IV: [u64; 8] = [
    0x6a09_e667_f3bc_c908,
    0xbb67_ae85_84ca_a73b,
    0x3c6e_f372_fe94_f82b,
    0xa54f_f53a_5f1d_36f1,
    0x510e_527f_ade6_82d1,
    0x9b05_688c_2b3e_6c1f,
    0x1f83_d9ab_fb41_bd6b,
    0x5be0_cd19_137e_2179,
];

const SIGMA: [[usize; 16]; 10] = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
    [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
    [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
    [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
    [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
    [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
    [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
    [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
    [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
];

/// Unkeyed BLAKE2b with a digest of 6 bytes, of RFC 7693.
fn blake2b6(data: &[u8]) -> [u8; 6] {
    let mut state = IV;
    state[0] ^= 0x0101_0000 ^ 6;
    let blocks = data.len().div_ceil(128).max(1);
    for at in 0..blocks {
        let held = &data[at * 128..data.len().min((at + 1) * 128)];
        let mut block = [0_u8; 128];
        block[..held.len()].copy_from_slice(held);
        let read = (at * 128 + held.len()) as u64;
        compress(&mut state, &block, read, at + 1 == blocks);
    }
    let mut digest = [0; 6];
    digest.copy_from_slice(&state[0].to_le_bytes()[..6]);
    digest
}

fn compress(state: &mut [u64; 8], block: &[u8; 128], read: u64, last: bool) {
    let mut words = [0_u64; 16];
    for (word, bytes) in words.iter_mut().zip(block.as_chunks::<8>().0) {
        *word = u64::from_le_bytes(*bytes);
    }
    let mut v = [0_u64; 16];
    v[..8].copy_from_slice(state);
    v[8..].copy_from_slice(&IV);
    v[12] ^= read;
    if last {
        v[14] = !v[14];
    }
    for round in 0..12 {
        let s = &SIGMA[round % 10];
        let mut mix = |a: usize, b: usize, c: usize, d: usize, at: usize| {
            v[a] = v[a].wrapping_add(v[b]).wrapping_add(words[s[at]]);
            v[d] = (v[d] ^ v[a]).rotate_right(32);
            v[c] = v[c].wrapping_add(v[d]);
            v[b] = (v[b] ^ v[c]).rotate_right(24);
            v[a] = v[a].wrapping_add(v[b]).wrapping_add(words[s[at + 1]]);
            v[d] = (v[d] ^ v[a]).rotate_right(16);
            v[c] = v[c].wrapping_add(v[d]);
            v[b] = (v[b] ^ v[c]).rotate_right(63);
        };
        mix(0, 4, 8, 12, 0);
        mix(1, 5, 9, 13, 2);
        mix(2, 6, 10, 14, 4);
        mix(3, 7, 11, 15, 6);
        mix(0, 5, 10, 15, 8);
        mix(1, 6, 11, 12, 10);
        mix(2, 7, 8, 13, 12);
        mix(3, 4, 9, 14, 14);
    }
    for at in 0..8 {
        state[at] ^= v[at] ^ v[at + 8];
    }
}
