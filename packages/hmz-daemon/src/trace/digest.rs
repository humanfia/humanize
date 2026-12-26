//! BLAKE2b (RFC 7693) with no key, which a timeline's `layout` is.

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

const BLOCK: usize = 128;

fn mix(v: &mut [u64; 16], [a, b, c, d]: [usize; 4], x: u64, y: u64) {
    v[a] = v[a].wrapping_add(v[b]).wrapping_add(x);
    v[d] = (v[d] ^ v[a]).rotate_right(32);
    v[c] = v[c].wrapping_add(v[d]);
    v[b] = (v[b] ^ v[c]).rotate_right(24);
    v[a] = v[a].wrapping_add(v[b]).wrapping_add(y);
    v[d] = (v[d] ^ v[a]).rotate_right(16);
    v[c] = v[c].wrapping_add(v[d]);
    v[b] = (v[b] ^ v[c]).rotate_right(63);
}

fn compress(state: &mut [u64; 8], block: &[u8], hashed: u128, last: bool) {
    let mut words = [0_u64; 16];
    for (word, bytes) in words.iter_mut().zip(block.chunks(8)) {
        let mut whole = [0; 8];
        whole[..bytes.len()].copy_from_slice(bytes);
        *word = u64::from_le_bytes(whole);
    }
    let mut v = [0; 16];
    v[..8].copy_from_slice(state);
    v[8..].copy_from_slice(&IV);
    v[12] ^= hashed as u64;
    v[13] ^= (hashed >> 64) as u64;
    if last {
        v[14] = !v[14];
    }
    for round in 0..12 {
        let s = &SIGMA[round % 10];
        for at in 0..4 {
            let column = [at, at + 4, at + 8, at + 12];
            mix(&mut v, column, words[s[2 * at]], words[s[2 * at + 1]]);
        }
        for at in 0..4 {
            let diagonal = [at, 4 + (at + 1) % 4, 8 + (at + 2) % 4, 12 + (at + 3) % 4];
            mix(&mut v, diagonal, words[s[8 + 2 * at]], words[s[9 + 2 * at]]);
        }
    }
    for at in 0..8 {
        state[at] ^= v[at] ^ v[at + 8];
    }
}

/// The digest of `size` bytes, at most 64, in hexadecimal.
pub fn blake2b(data: &[u8], size: usize) -> String {
    let mut state = IV;
    state[0] ^= 0x0101_0000 ^ size as u64;
    // The last block is the last of the data, a whole one too, and is compressed as the last.
    let last = data.len().saturating_sub(1) / BLOCK * BLOCK;
    for at in (0..last).step_by(BLOCK) {
        let hashed = (at + BLOCK) as u128;
        compress(&mut state, &data[at..at + BLOCK], hashed, false);
    }
    compress(&mut state, &data[last..], data.len() as u128, true);
    let bytes: Vec<u8> = state.iter().flat_map(|one| one.to_le_bytes()).collect();
    hex::encode(&bytes[..size])
}

#[cfg(test)]
mod tests {
    use super::blake2b;

    /// What `hashlib.blake2b((bytes(range(256)) * 2)[:n], digest_size=8)` gave.
    #[test]
    fn digests_are_those_of_blake2b() {
        let data: Vec<u8> = (0..=255).chain(0..=255).collect();
        for (length, digest) in DIGESTS {
            assert_eq!(blake2b(&data[..*length], 8), *digest, "of {length} bytes");
        }
        let abc = "ba80a53f981c4d0d6a2797b69f12f6e94c212f14685ac4b74b12bb6fdbffa2d1";
        assert_eq!(blake2b(b"abc", 64)[..64], *abc);
    }

    const DIGESTS: &[(usize, &str)] = &[
        (0, "e4a6a0577479b2b4"),
        (1, "94f6d9cdd1ea8248"),
        (8, "df1d951c82837e75"),
        (127, "68005651c301c41e"),
        (128, "c2d13df1b6617e82"),
        (129, "f667e47a6d5350a6"),
        (255, "88a24b1024ba2314"),
        (256, "2b2cedfed655ad3f"),
        (257, "2210e66ecf77af81"),
        (512, "e4ac345f5aeb2a0e"),
    ];
}
