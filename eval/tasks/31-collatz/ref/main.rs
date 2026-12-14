use std::io::{self, Read};

struct Result {
    steps: u64,
    peak: u64,
}

struct Best {
    n: u64,
    steps: u64,
    peak: u64,
}

impl Best {
    fn new() -> Best {
        Best {
            n: 0,
            steps: 0,
            peak: 0,
        }
    }

    fn offer(&mut self, n: u64, steps: u64, peak: u64) {
        if steps > self.steps || (steps == self.steps && (self.n == 0 || n < self.n)) {
            self.n = n;
            self.steps = steps;
            self.peak = peak;
        }
    }
}

fn trajectory(mut n: u64) -> Result {
    let mut steps = 0u64;
    let mut peak = n;
    while n != 1 {
        if n % 2 == 0 {
            n /= 2;
        } else {
            n = 3 * n + 1;
        }
        peak = peak.max(n);
        steps += 1;
    }
    Result { steps, peak }
}

fn read_numbers(input: &str, count: usize) -> Vec<u64> {
    input
        .lines()
        .skip(1)
        .take(count)
        .map(|line| line.trim().parse().unwrap())
        .collect()
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let count: usize = input.lines().next().unwrap().trim().parse().unwrap();
    let numbers = read_numbers(&input, count);
    let mut out = String::new();
    let mut best = Best::new();
    for n in numbers {
        let result = trajectory(n);
        out.push_str(&format!("{} {} {}\n", n, result.steps, result.peak));
        best.offer(n, result.steps, result.peak);
    }
    out.push_str(&format!(
        "longest {} {} {}\n",
        best.n, best.steps, best.peak
    ));
    print!("{}", out);
}
