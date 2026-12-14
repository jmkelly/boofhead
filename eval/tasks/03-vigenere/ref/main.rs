use std::io::{self, Read, Write};

struct Cipher {
    encrypt: bool,
    key: Vec<u8>,
}

impl Cipher {
    fn new(mode: &[u8], key: &[u8]) -> Cipher {
        Cipher {
            encrypt: mode == b"enc",
            key: key.to_vec(),
        }
    }

    fn is_letter(b: u8) -> bool {
        b.is_ascii_alphabetic()
    }

    fn turn(&self, b: u8, position: usize) -> u8 {
        let base = if b.is_ascii_uppercase() { b'A' } else { b'a' };
        let shift = u64::from(self.key[position % self.key.len()] - b'a');
        let x = u64::from(b - base);
        let y = if self.encrypt {
            (x + shift) % 26
        } else {
            (x + 26 - shift) % 26
        };
        base + y as u8
    }

    fn run(&self, payload: &[u8]) -> Vec<u8> {
        let mut out: Vec<u8> = Vec::with_capacity(payload.len());
        let mut position = 0usize;
        for &b in payload {
            if Self::is_letter(b) && !self.key.is_empty() {
                out.push(self.turn(b, position));
                position += 1;
            } else {
                out.push(b);
            }
        }
        out
    }
}

fn line_end(s: &[u8], from: usize) -> usize {
    let mut i = from;
    while i < s.len() && s[i] != b'\n' {
        i += 1;
    }
    i
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let first = line_end(&input, 0);
    let second = line_end(&input, first + 1);
    let cipher = Cipher::new(&input[..first], &input[first + 1..second]);
    let out = cipher.run(&input[second + 1..]);
    let stdout = io::stdout();
    let mut handle = stdout.lock();
    handle.write_all(&out).unwrap();
    handle.flush().unwrap();
}
