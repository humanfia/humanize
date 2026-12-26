//! BLAKE2b, by which a fetched source names the directory it is kept in.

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

/// The digest of `said` that is `size` bytes long, from 1 to 64, in hexadecimal.
pub fn blake2b(said: &[u8], size: usize) -> String {
    let mut held = IV;
    held[0] ^= 0x0101_0000 ^ size as u64;
    let blocks = said.len().div_ceil(128).max(1);
    for at in 0..blocks {
        let last = at + 1 == blocks;
        let end = if last { said.len() } else { (at + 1) * 128 };
        let mut block = [0u8; 128];
        block[..end - at * 128].copy_from_slice(&said[at * 128..end]);
        compress(&mut held, &block, end as u128, last);
    }
    let whole: Vec<u8> = held.iter().flat_map(|one| one.to_le_bytes()).collect();
    hex::encode(&whole[..size])
}

fn compress(held: &mut [u64; 8], block: &[u8; 128], counted: u128, last: bool) {
    let mut words = [0u64; 16];
    for (word, bytes) in words.iter_mut().zip(block.chunks_exact(8)) {
        *word = u64::from_le_bytes(bytes.try_into().expect("eight bytes"));
    }
    let mut state = [0u64; 16];
    state[..8].copy_from_slice(held);
    state[8..].copy_from_slice(&IV);
    state[12] ^= counted as u64;
    state[13] ^= (counted >> 64) as u64;
    if last {
        state[14] = !state[14];
    }
    for round in 0..12 {
        let order = &SIGMA[round % 10];
        let mut mix = |a: usize, b: usize, c: usize, d: usize, at: usize| {
            state[a] = state[a]
                .wrapping_add(state[b])
                .wrapping_add(words[order[at]]);
            state[d] = (state[d] ^ state[a]).rotate_right(32);
            state[c] = state[c].wrapping_add(state[d]);
            state[b] = (state[b] ^ state[c]).rotate_right(24);
            state[a] = state[a]
                .wrapping_add(state[b])
                .wrapping_add(words[order[at + 1]]);
            state[d] = (state[d] ^ state[a]).rotate_right(16);
            state[c] = state[c].wrapping_add(state[d]);
            state[b] = (state[b] ^ state[c]).rotate_right(63);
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
    for (at, one) in held.iter_mut().enumerate() {
        *one ^= state[at] ^ state[at + 8];
    }
}

#[cfg(test)]
mod tests {
    use super::blake2b;

    /// As `hashlib.blake2b(said, digest_size=size)` says them.
    #[test]
    fn digests_are_the_ones_the_standard_gives() {
        let long: Vec<u8> = (0..=255u8).collect();
        for (said, size, digest) in [
            (&b""[..], 8, "e4a6a0577479b2b4"),
            (b"abc", 16, "cf4ab791c62b8d2b2109c90275287816"),
            (&long[..128], 16, "a74787004ef589e31149183900d0294a"),
            (&long[..129], 8, "f667e47a6d5350a6"),
            (&long, 16, "c2472c0ac37a8dbdb25f05ada0d82643"),
        ] {
            assert_eq!(blake2b(said, size), digest, "{} bytes", said.len());
        }
    }
}
