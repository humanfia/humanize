//! A map read back in the order its keys were first put in it, which is the order it is drawn in.

#[derive(Debug, Clone)]
pub struct Listed<K, V>(Vec<(K, V)>);

impl<K, V> Default for Listed<K, V> {
    fn default() -> Self {
        Self(Vec::new())
    }
}

impl<K: PartialEq, V> Listed<K, V> {
    pub fn get(&self, key: &K) -> Option<&V> {
        self.0.iter().find(|one| one.0 == *key).map(|one| &one.1)
    }

    pub fn or_default(&mut self, key: &K) -> &mut V
    where
        K: Clone,
        V: Default,
    {
        let at = self.0.iter().position(|one| one.0 == *key);
        let at = at.unwrap_or_else(|| {
            self.0.push((key.clone(), V::default()));
            self.0.len() - 1
        });
        &mut self.0[at].1
    }

    pub fn iter(&self) -> impl Iterator<Item = (&K, &V)> {
        self.0.iter().map(|(key, value)| (key, value))
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}
