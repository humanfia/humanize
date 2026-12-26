//! What a sequence is drawn from: a seed, which draws the same again.

/// Draws numbers one after another (SplitMix64).
#[derive(Clone)]
pub struct Dice(u64);

impl Dice {
    pub fn new(seed: u64) -> Self {
        Self(seed)
    }

    /// Others of its own, which draw nothing of these.
    pub fn apart(&mut self) -> Self {
        Self(self.draw())
    }

    fn draw(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut said = self.0;
        said = (said ^ (said >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        said = (said ^ (said >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        said ^ (said >> 31)
    }

    /// One of the numbers from `least` up to and with `most`.
    pub fn among(&mut self, least: u64, most: u64) -> u64 {
        least + self.draw() % (most - least + 1)
    }

    /// True so many times of a hundred.
    pub fn chance(&mut self, of_hundred: u64) -> bool {
        self.among(1, 100) <= of_hundred
    }

    pub fn pick<T: Clone>(&mut self, all: &[T]) -> Option<T> {
        let last = all.len().checked_sub(1)?;
        Some(all[self.among(0, last as u64) as usize].clone())
    }

    /// One of these, each as often as its weight says.
    pub fn weighs<T: Clone>(&mut self, all: &[(u64, T)]) -> T {
        let whole: u64 = all.iter().map(|one| one.0).sum();
        let mut at = self.among(1, whole);
        for (weight, one) in all {
            if at <= *weight {
                return one.clone();
            }
            at -= weight;
        }
        unreachable!("the weights come to more")
    }
}
