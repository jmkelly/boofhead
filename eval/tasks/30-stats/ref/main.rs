use std::io::{self, Read};

fn show_mean(sum: i64, count: u64) -> String {
    let negative = sum < 0;
    let magnitude = sum.abs();
    let scaled = magnitude * 1000;
    let n = count as i64;
    let mut value = scaled / n;
    if (scaled % n) * 2 >= n {
        value += 1;
    }
    let sign = if negative { "-" } else { "" };
    format!("{}{}.{:03}", sign, value / 1000, value % 1000)
}

fn show_median(values: &[i64]) -> String {
    let n = values.len();
    if n % 2 == 1 {
        return values[n / 2].to_string();
    }
    let sum = values[n / 2 - 1] + values[n / 2];
    if sum % 2 == 0 {
        (sum / 2).to_string()
    } else if sum < 0 {
        format!("-{}.5", -sum / 2)
    } else {
        format!("{}.5", sum / 2)
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut values: Vec<i64> = Vec::with_capacity(count);
    for _ in 0..count {
        values.push(lines.next().unwrap().trim().parse().unwrap());
    }
    let sum: i64 = values.iter().sum();
    let min = *values.iter().min().unwrap();
    let max = *values.iter().max().unwrap();
    values.sort();
    let median = show_median(&values);
    let mut mode = values[0];
    let mut frequency = 0u64;
    let mut run = 0u64;
    for (index, value) in values.iter().enumerate() {
        run += 1;
        if index + 1 == values.len() || values[index + 1] != *value {
            if run > frequency {
                frequency = run;
                mode = *value;
            }
            run = 0;
        }
    }
    let mut out = String::new();
    out.push_str(&format!(
        "count {} sum {} min {} max {}\n",
        values.len(),
        sum,
        min,
        max
    ));
    out.push_str(&format!("mean {}\n", show_mean(sum, values.len() as u64)));
    out.push_str(&format!("median {}\n", median));
    out.push_str(&format!("mode {} {}\n", mode, frequency));
    print!("{}", out);
}
