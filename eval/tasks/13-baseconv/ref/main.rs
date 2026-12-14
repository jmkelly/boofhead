use std::io::{self, Read};

fn digit_char(d: u64) -> char {
    if d < 10 {
        (b'0' + d as u8) as char
    } else {
        (b'a' + (d - 10) as u8) as char
    }
}

fn format_base(mut value: u64, base: u64) -> String {
    if value == 0 {
        return String::from("0");
    }
    let mut digits: Vec<u8> = Vec::new();
    while value > 0 {
        digits.push(digit_char(value % base) as u8);
        value /= base;
    }
    digits.reverse();
    String::from_utf8(digits).unwrap()
}

fn digit_value(ch: char) -> Option<u64> {
    match ch {
        '0'..='9' => Some(ch as u64 - '0' as u64),
        'a'..='z' => Some(ch as u64 - 'a' as u64 + 10),
        _ => None,
    }
}

fn parse_base(value: &str, base: u64) -> Option<u64> {
    let mut acc = 0u64;
    for ch in value.chars() {
        let digit = digit_value(ch)?;
        if digit >= base {
            return None;
        }
        acc = acc * base + digit;
    }
    Some(acc)
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut out = String::new();
    for _ in 0..count {
        let line = lines.next().unwrap();
        let mut parts = line.split(' ');
        let value = parts.next().unwrap();
        let from: u64 = parts.next().unwrap().parse().unwrap();
        let to: u64 = parts.next().unwrap().parse().unwrap();
        match parse_base(value, from) {
            Some(n) => out.push_str(&format!("{}\n", format_base(n, to))),
            None => out.push_str("invalid\n"),
        }
    }
    print!("{}", out);
}
