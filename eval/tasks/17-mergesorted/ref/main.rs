use std::io::{self, Read};

fn parse_ints(line: &str) -> Vec<i64> {
    line.split_whitespace()
        .map(|field| field.parse::<i64>().unwrap())
        .collect()
}

fn read_lists(input: &str) -> (Vec<i64>, Vec<i64>) {
    let lines: Vec<&str> = input.lines().collect();
    (parse_ints(lines[1]), parse_ints(lines[3]))
}

fn merge(left: &[i64], right: &[i64]) -> (Vec<i64>, u64) {
    let mut union: Vec<i64> = Vec::new();
    let mut i = 0;
    let mut j = 0;
    let mut common = 0u64;
    while i < left.len() || j < right.len() {
        if i < left.len() && j < right.len() && left[i] == right[j] {
            common += 1;
            union.push(left[i]);
            i += 1;
            j += 1;
        } else if j >= right.len() || (i < left.len() && left[i] < right[j]) {
            union.push(left[i]);
            i += 1;
        } else {
            union.push(right[j]);
            j += 1;
        }
    }
    (union, common)
}

fn render(values: &[i64]) -> String {
    let fields: Vec<String> = values.iter().map(|value| value.to_string()).collect();
    fields.join(" ")
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let (left, right) = read_lists(&input);
    let (union, common) = merge(&left, &right);
    let mut out = String::new();
    if union.is_empty() {
        out.push_str("empty\n");
    } else {
        out.push_str(&render(&union));
        out.push('\n');
    }
    out.push_str(&format!(
        "union {} intersection {} left {} right {}\n",
        union.len(),
        common,
        left.len(),
        right.len()
    ));
    print!("{}", out);
}
