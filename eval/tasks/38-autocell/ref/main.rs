use std::io::{self, Read};

fn parse_header(line: &str) -> (u64, usize, u64) {
    let fields: Vec<u64> = line
        .split(' ')
        .map(|field| field.parse::<u64>().unwrap())
        .collect();
    (fields[0], fields[1] as usize, fields[2])
}

fn initial_row(line: &str, width: usize) -> Vec<u8> {
    let bytes = line.as_bytes();
    let mut row = vec![0u8; width];
    for c in 0..width {
        if c < bytes.len() && bytes[c] == b'#' {
            row[c] = 1;
        }
    }
    row
}

fn step(rule: u64, row: &[u8]) -> Vec<u8> {
    let width = row.len();
    let mut next = vec![0u8; width];
    for j in 0..width {
        let left = if j > 0 { row[j - 1] } else { 0 };
        let right = if j + 1 < width { row[j + 1] } else { 0 };
        let index = u64::from(left) * 4 + u64::from(row[j]) * 2 + u64::from(right);
        next[j] = ((rule >> index) & 1) as u8;
    }
    next
}

fn alive(row: &[u8]) -> u64 {
    row.iter().map(|cell| u64::from(*cell)).sum()
}

fn render(row: &[u8]) -> String {
    let mut out = String::new();
    for cell in row {
        out.push(if *cell == 1 { '#' } else { '.' });
    }
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let (rule, width, generations) = parse_header(lines.next().unwrap());
    let mut row = initial_row(lines.next().unwrap(), width);
    let mut out = String::new();
    for generation in 0..=generations {
        out.push_str(&render(&row));
        out.push('\n');
        if generation == generations {
            out.push_str(&format!("alive {} rule {}\n", alive(&row), rule));
        }
        row = step(rule, &row);
    }
    print!("{}", out);
}
