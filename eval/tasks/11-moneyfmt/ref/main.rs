use std::io::{self, Read};

fn parse_money(s: &str) -> i64 {
    let mut negative = false;
    let mut rest = s;
    if let Some(stripped) = rest.strip_prefix('-') {
        negative = true;
        rest = stripped;
    }
    let (whole, fraction) = match rest.split_once('.') {
        Some((whole, fraction)) => (whole, fraction),
        None => (rest, ""),
    };
    let mut cents: i64 = whole.parse::<i64>().unwrap() * 100;
    let digits = fraction.as_bytes();
    if !digits.is_empty() {
        cents += i64::from(digits[0] - b'0') * 10;
    }
    if digits.len() > 1 {
        cents += i64::from(digits[1] - b'0');
    }
    if negative {
        -cents
    } else {
        cents
    }
}

fn format_money(cents: i64) -> String {
    let mut out = String::new();
    let mut value = cents.unsigned_abs();
    if cents < 0 {
        out.push('-');
    }
    let dollars = value / 100;
    let rest = value % 100;
    value = dollars;
    let mut groups = vec![value % 1000];
    value /= 1000;
    while value > 0 {
        groups.push(value % 1000);
        value /= 1000;
    }
    groups.reverse();
    for (index, part) in groups.iter().enumerate() {
        if index == 0 {
            out.push_str(&part.to_string());
        } else {
            out.push_str(&format!("{:03}", part));
        }
        if index + 1 < groups.len() {
            out.push(',');
        }
    }
    out.push_str(&format!(".{:02}", rest));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: u64 = lines.next().unwrap().trim().parse().unwrap();
    let mut total: i64 = 0;
    let mut negative = 0u64;
    let mut zero = 0u64;
    let mut positive = 0u64;
    let mut max: i64 = 0;
    let mut min: i64 = 0;
    for (index, line) in lines.take(count as usize).enumerate() {
        let amount = parse_money(line.trim());
        total += amount;
        if amount < 0 {
            negative += 1;
        } else if amount == 0 {
            zero += 1;
        } else {
            positive += 1;
        }
        if index == 0 || amount > max {
            max = amount;
        }
        if index == 0 || amount < min {
            min = amount;
        }
    }
    let mut out = String::new();
    out.push_str(&format!("total {}\n", format_money(total)));
    out.push_str(&format!(
        "count {} negative {} zero {} positive {}\n",
        count, negative, zero, positive
    ));
    if count == 0 {
        out.push_str("max - min -\nmean -\n");
    } else {
        let magnitude = total.abs();
        let n = count as i64;
        let mut mean = magnitude / n;
        if (magnitude % n) * 2 >= n {
            mean += 1;
        }
        if total < 0 {
            mean = -mean;
        }
        out.push_str(&format!(
            "max {} min {}\n",
            format_money(max),
            format_money(min)
        ));
        out.push_str(&format!("mean {}\n", format_money(mean)));
    }
    print!("{}", out);
}
