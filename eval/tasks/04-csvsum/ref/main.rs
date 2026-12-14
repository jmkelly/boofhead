use std::collections::BTreeMap;
use std::io::{self, Read};

fn line_end(s: &[u8], from: usize) -> usize {
    let mut i = from;
    while i < s.len() && s[i] != b'\n' {
        i += 1;
    }
    i
}

fn parse_row(s: &[u8], start: usize) -> (String, i64, usize) {
    let end = line_end(s, start);
    let mut id: Vec<u8> = Vec::new();
    let mut i = start;
    if i < end && s[i] == b'"' {
        i += 1;
        while i < end {
            if s[i] == b'"' {
                if i + 1 < end && s[i + 1] == b'"' {
                    id.push(b'"');
                    i += 2;
                } else {
                    i += 1;
                    break;
                }
            } else {
                id.push(s[i]);
                i += 1;
            }
        }
    } else {
        while i < end && s[i] != b',' {
            id.push(s[i]);
            i += 1;
        }
    }
    while i < end && s[i] != b',' {
        i += 1;
    }
    let amount_text = std::str::from_utf8(&s[i + 1..end]).unwrap();
    let amount = amount_text.parse::<i64>().unwrap();
    let id = String::from_utf8(id).unwrap();
    (id, amount, end + 1)
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let mut sums: BTreeMap<String, i64> = BTreeMap::new();
    let mut at = if input.is_empty() { 0 } else { line_end(&input, 0) + 1 };
    while at < input.len() {
        let (id, amount, next) = parse_row(&input, at);
        *sums.entry(id).or_insert(0) += amount;
        at = next;
    }
    let mut out = String::new();
    let mut total: i64 = 0;
    for (id, sum) in &sums {
        out.push_str(&format!("{} {}\n", id, sum));
        total += sum;
    }
    out.push_str(&format!("total {}\n", total));
    print!("{}", out);
}
