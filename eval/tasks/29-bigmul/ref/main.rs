use std::io::{self, Read};

fn parse_digits(s: &str) -> Vec<u32> {
    s.bytes().rev().map(|b| u32::from(b - b'0')).collect()
}

fn multiply(a: &[u32], b: &[u32]) -> Vec<u32> {
    let mut out = vec![0u32; a.len() + b.len() + 1];
    for (i, left) in a.iter().enumerate() {
        for (j, right) in b.iter().enumerate() {
            out[i + j] += left * right;
        }
    }
    let mut carry = 0u64;
    for cell in out.iter_mut() {
        let value = u64::from(*cell) + carry;
        *cell = (value % 10) as u32;
        carry = value / 10;
    }
    out
}

fn show(digits: &[u32]) -> String {
    let mut top = digits.len();
    while top > 0 && digits[top - 1] == 0 {
        top -= 1;
    }
    if top == 0 {
        return String::from("0");
    }
    let mut out = String::new();
    for digit in digits[..top].iter().rev() {
        out.push(char::from(b'0' + *digit as u8));
    }
    out
}

fn read_count(input: &str) -> usize {
    input.lines().next().unwrap().trim().parse().unwrap()
}

fn read_pair(line: &str) -> (&str, &str) {
    let mut fields = line.split(' ');
    (fields.next().unwrap(), fields.next().unwrap())
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let count = read_count(&input);
    let mut lines = input.lines().skip(1);
    let mut out = String::new();
    for _ in 0..count {
        let (left, right) = read_pair(lines.next().unwrap());
        let a = parse_digits(left);
        let b = parse_digits(right);
        out.push_str(&show(&multiply(&a, &b)));
        out.push('\n');
    }
    print!("{}", out);
}
