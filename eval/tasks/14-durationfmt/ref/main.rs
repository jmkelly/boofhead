use std::io::{self, Read};

fn format_duration(secs: u64) -> String {
    let days = secs / 86400;
    let rem = secs % 86400;
    let hours = rem / 3600;
    let minutes = (rem % 3600) / 60;
    let seconds = rem % 60;
    if days > 0 {
        format!("{}d {:02}:{:02}:{:02}", days, hours, minutes, seconds)
    } else {
        format!("{:02}:{:02}:{:02}", hours, minutes, seconds)
    }
}

fn two_at(s: &[u8], at: usize) -> u64 {
    u64::from(s[at] - b'0') * 10 + u64::from(s[at + 1] - b'0')
}

fn parse_duration(s: &[u8]) -> u64 {
    let mut days = 0u64;
    let mut time_at = 0usize;
    let mut i = 0usize;
    while i < s.len() && s[i] != b' ' {
        if s[i] == b'd' {
            time_at = i + 2;
            break;
        }
        i += 1;
    }
    if time_at > 0 {
        let text = std::str::from_utf8(&s[..time_at - 2]).unwrap();
        days = text.parse().unwrap();
    }
    let hours = two_at(s, time_at);
    let minutes = two_at(s, time_at + 3);
    let seconds = two_at(s, time_at + 6);
    days * 86400 + hours * 3600 + minutes * 60 + seconds
}

fn parse_seconds(text: &str) -> u64 {
    text.parse().unwrap()
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let mode = lines.next().unwrap().trim().to_string();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut out = String::new();
    for _ in 0..count {
        let line = lines.next().unwrap().trim();
        let text = if mode == "fmt" {
            format_duration(parse_seconds(line))
        } else {
            format!("{}", parse_duration(line.as_bytes()))
        };
        out.push_str(&text);
        out.push('\n');
    }
    print!("{}", out);
}
