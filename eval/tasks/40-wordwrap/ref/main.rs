use std::io::{self, Read};

fn parse_width(line: &str) -> usize {
    line.trim().parse().unwrap()
}

fn fits(current: usize, word: usize, width: usize) -> bool {
    current + 1 + word <= width
}

fn words_in(line: &str) -> Vec<&str> {
    line.split(|c| c == ' ' || c == '\t')
        .filter(|word| !word.is_empty())
        .collect()
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let width = parse_width(lines.next().unwrap());
    let mut out = String::new();
    let mut current = String::new();
    let mut any_printed = false;
    let mut pending_break = false;
    for line in lines {
        let trimmed = line.trim_matches(|c| c == ' ' || c == '\t');
        if trimmed.is_empty() {
            if !current.is_empty() {
                out.push_str(&current);
                out.push('\n');
                current.clear();
                any_printed = true;
            }
            if any_printed {
                pending_break = true;
            }
            continue;
        }
        for word in words_in(trimmed) {
            if current.is_empty() {
                if pending_break {
                    out.push('\n');
                    pending_break = false;
                }
                current.push_str(word);
            } else if fits(current.len(), word.len(), width) {
                current.push(' ');
                current.push_str(word);
            } else {
                out.push_str(&current);
                out.push('\n');
                current.clear();
                current.push_str(word);
                any_printed = true;
            }
        }
    }
    if !current.is_empty() {
        out.push_str(&current);
        out.push('\n');
    }
    print!("{}", out);
}
