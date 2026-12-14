use std::collections::BTreeMap;
use std::io::{self, Read};

fn parse_line(line: &str) -> (u64, usize, String) {
    let mut parts = line.split(' ');
    let secs: u64 = parts.next().unwrap().parse().unwrap();
    let level = match parts.next().unwrap() {
        "INFO" => 0,
        "WARN" => 1,
        _ => 2,
    };
    let code = parts.next().unwrap().to_string();
    (secs, level, code)
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let total: u64 = lines.next().unwrap().trim().parse().unwrap();
    let mut counts = [0u64; 3];
    let mut first = [0u64; 3];
    let mut last = [0u64; 3];
    let mut codes: BTreeMap<String, u64> = BTreeMap::new();
    let mut min = 0u64;
    let mut max = 0u64;
    let mut seen = false;
    for line in lines.take(total as usize) {
        let (secs, level, code) = parse_line(line);
        if counts[level] == 0 {
            first[level] = secs;
            last[level] = secs;
        } else {
            first[level] = first[level].min(secs);
            last[level] = last[level].max(secs);
        }
        counts[level] += 1;
        if !seen {
            min = secs;
            max = secs;
            seen = true;
        } else {
            min = min.min(secs);
            max = max.max(secs);
        }
        *codes.entry(code).or_insert(0) += 1;
    }
    let names = ["INFO", "WARN", "ERROR"];
    let mut out = String::new();
    for level in 0..3 {
        if counts[level] == 0 {
            out.push_str(&format!("{} count=0 first=- last=-\n", names[level]));
        } else {
            out.push_str(&format!(
                "{} count={} first={} last={}\n",
                names[level], counts[level], first[level], last[level]
            ));
        }
    }
    out.push_str(&format!("total={} span={}\n", total, max - min));
    let mut best = String::from("-");
    let mut best_n = 0u64;
    for (code, count) in &codes {
        if *count > best_n {
            best = code.clone();
            best_n = *count;
        }
    }
    out.push_str(&format!("top={} {}\n", best, best_n));
    print!("{}", out);
}
