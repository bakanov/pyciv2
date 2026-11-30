use std::cell::{Cell, RefCell};
use std::io::Read;
use std::rc::Rc;

use crate::Result;

#[derive(Clone, PartialEq)]
pub struct Random {
    state: Rc<RefCell<[u32; 624]>>,
    index: Rc<Cell<usize>>,
}

impl Random {
    fn new(keys: &[u32]) -> Self {
        let mut state = [0u32; 624];
        state[0] = 19650218;
        for index in 1..624 {
            state[index] = 1812433253u32
                .wrapping_mul(state[index - 1] ^ (state[index - 1] >> 30))
                .wrapping_add(index as u32);
        }
        let mut index = 1usize;
        let mut key_index = 0usize;
        for _ in 0..624 {
            state[index] = (state[index]
                ^ ((state[index - 1] ^ (state[index - 1] >> 30)).wrapping_mul(1664525)))
            .wrapping_add(keys[key_index])
            .wrapping_add(key_index as u32);
            key_index += 1;
            if key_index == keys.len() {
                key_index = 0;
            }
            index += 1;
            if index == 624 {
                state[0] = state[623];
                index = 1;
            }
        }
        for _ in 0..623 {
            state[index] = (state[index]
                ^ ((state[index - 1] ^ (state[index - 1] >> 30)).wrapping_mul(1566083941)))
            .wrapping_sub(index as u32);
            index += 1;
            if index == 624 {
                state[0] = state[623];
                index = 1;
            }
        }
        state[0] = 0x80000000;
        Self {
            state: Rc::new(RefCell::new(state)),
            index: Rc::new(Cell::new(624)),
        }
    }

    fn next_u32(&self) -> u32 {
        if self.index.get() == 624 {
            let mut state = self.state.borrow_mut();
            let previous = *state;
            for index in 0..624 {
                let value =
                    (previous[index] & 0x80000000) | (previous[(index + 1) % 624] & 0x7fffffff);
                let other = if index < 227 {
                    previous[index + 397]
                } else {
                    state[index - 227]
                };
                state[index] = other ^ (value >> 1) ^ if value & 1 == 1 { 0x9908b0df } else { 0 };
            }
            self.index.set(0);
        }
        let index = self.index.get();
        let mut value = self.state.borrow()[index];
        self.index.set(index + 1);
        value ^= value >> 11;
        value ^= (value << 7) & 0x9d2c5680;
        value ^= (value << 15) & 0xefc60000;
        value ^ (value >> 18)
    }

    fn below(&self, upper: i64) -> i64 {
        if upper <= 1 {
            return 0;
        }
        let bits = 64 - (upper as u64).leading_zeros();
        let mask = if bits == 64 {
            u64::MAX
        } else {
            (1u64 << bits) - 1
        };
        loop {
            let value = if bits <= 32 {
                (self.next_u32() >> (32 - bits)) as u64
            } else {
                let low = self.next_u32() as u64;
                let high = (self.next_u32() >> (64 - bits)) as u64;
                (low | (high << 32)) & mask
            };
            if value < upper as u64 {
                return value as i64;
            }
        }
    }
}

pub fn random_new(seed: i64) -> Random {
    let seed = seed.unsigned_abs();
    let keys = if seed == 0 {
        vec![0]
    } else if seed <= u32::MAX as u64 {
        vec![seed as u32]
    } else {
        vec![seed as u32, (seed >> 32) as u32]
    };
    Random::new(&keys)
}

pub fn random_default() -> Result<Random> {
    let mut bytes = [0u8; 8];
    std::fs::File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(random_new(i64::from_le_bytes(bytes) & i64::MAX))
}

pub fn random_random(random: &Random) -> f64 {
    let left = (random.next_u32() >> 5) as u64;
    let right = (random.next_u32() >> 6) as u64;
    ((left << 26) + right) as f64 / 9007199254740992.0
}

pub fn random_randrange(random: &Random, start: i64, stop: i64) -> Result<i64> {
    let width = stop
        .checked_sub(start)
        .ok_or("empty range for randrange()")?;
    if width <= 0 {
        return Err("empty range for randrange()".into());
    }
    Ok(start + random.below(width))
}

pub fn random_getstate(random: &Random) -> (i64, Vec<i64>, Option<f64>) {
    let mut values = random.state.borrow().map(|value| value as i64).to_vec();
    values.push(random.index.get() as i64);
    (3, values, None)
}

pub fn random_setstate(random: &Random, state: &(i64, Vec<i64>, Option<f64>)) -> Result<()> {
    let (version, values, _gaussian) = state;
    if *version != 3 || values.len() != 625 || !(0..=624).contains(&values[624]) {
        return Err("invalid random state".into());
    }
    let mut state = [0u32; 624];
    for (index, value) in values[..624].iter().enumerate() {
        state[index] = u32::try_from(*value).map_err(|_| "invalid random state")?;
    }
    *random.state.borrow_mut() = state;
    random.index.set(values[624] as usize);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn randrange_matches_python_sequence() {
        let random = random_new(0);
        let values = (0..20)
            .map(|_| random_randrange(&random, 90, 110).unwrap())
            .collect::<Vec<_>>();
        assert_eq!(
            values,
            [
                102, 103, 91, 98, 106, 105, 102, 99, 105, 101, 108, 96, 106, 94, 99, 94, 93, 109,
                98, 107
            ]
        );
    }

    #[test]
    fn randrange_matches_python_power_of_two_and_wide_boundaries() {
        let small = random_new(0);
        assert_eq!((0..12).map(|_| small.below(4)).collect::<Vec<_>>(), vec![3, 3, 0, 2, 3, 3, 2, 3, 2, 1, 1, 2]);
        let wide = random_new(0);
        assert_eq!((0..4).map(|_| wide.below(1i64 << 40)).collect::<Vec<_>>(),
            vec![849735321549, 87705687125, 1067347797602, 788025983492]);
    }

    #[test]
    fn state_round_trip_preserves_sequence() {
        let random = random_new(0);
        for _ in 0..136 {
            random.next_u32();
        }
        let state = random_getstate(&random);
        let restored = random_new(999);
        random_setstate(&restored, &state).unwrap();
        assert_eq!(random_getstate(&restored), random_getstate(&random));
        assert_eq!(random_random(&restored), random_random(&random));
        assert_eq!(random_randrange(&restored, 0, 100).unwrap(), random_randrange(&random, 0, 100).unwrap());
        assert!(random_setstate(&restored, &(2, vec![0; 625], None)).is_err());
    }

    #[test]
    fn clones_share_python_random_state() {
        let random = random_new(7);
        let alias = random.clone();
        assert!(Rc::ptr_eq(&random.state, &alias.state));
        assert!(Rc::ptr_eq(&random.index, &alias.index));
        let control = random_new(7);
        assert_eq!(random_random(&alias), random_random(&control));
        assert_eq!(random.index.get(), control.index.get());
        assert_eq!(random_random(&random), random_random(&control));
        assert_eq!(random.index.get(), control.index.get());
    }
}
