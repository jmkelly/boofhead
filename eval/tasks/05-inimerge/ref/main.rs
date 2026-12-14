use std::collections::BTreeMap;
use std::io::{self, Read};

const SEP: char = '\x1f';

fn line_end(s: &[u8], from: usize) -> usize {
    let mut i = from;
    while i < s.len() && s[i] != b'\n' {
        i += 1;
    }
    i
}

fn trim_start(s: &[u8], mut a: usize, b: usize) -> usize {
    while a < b && (s[a] == b' ' || s[a] == b'\t') {
        a += 1;
    }
    a
}

fn trim_end(s: &[u8], a: usize, mut b: usize) -> usize {
    while b > a && (s[b - 1] == b' ' || s[b - 1] == b'\t') {
        b -= 1;
    }
    b
}

fn text(s: &[u8], a: usize, b: usize) -> String {
    String::from_utf8(s[a..b].to_vec()).unwrap()
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let mut section = String::from("global");
    let mut entries: BTreeMap<String, String> = BTreeMap::new();
    let mut at = 0;
    while at < input.len() {
        let end = line_end(&input, at);
        let a = trim_start(&input, at, end);
        let b = trim_end(&input, a, end);
        if a < b && input[a] != b';' && input[a] != b'#' {
            if input[a] == b'[' {
                let mut j = a + 1;
                while j < b && input[j] != b']' {
                    j += 1;
                }
                section = text(&input, a + 1, j);
            } else {
                let mut j = a;
                while j < b && input[j] != b'=' {
                    j += 1;
                }
                if j < b {
                    let key = text(&input, a, trim_end(&input, a, j));
                    let value = text(&input, trim_start(&input, j + 1, b), b);
                    entries.insert(format!("{}{}{}", section, SEP, key), value);
                }
            }
        }
        at = end + 1;
    }
    let mut out = String::new();
    let mut sections = 0u64;
    let mut current = String::new();
    for (full, value) in &entries {
        let (name, key) = full.split_once(SEP).unwrap();
        if name != current {
            out.push_str(&format!("[{}]\n", name));
            current = name.to_string();
            sections += 1;
        }
        out.push_str(&format!("{}={}\n", key, value));
    }
    out.push_str(&format!("sections {} keys {}\n", sections, entries.len()));
    print!("{}", out);
}
