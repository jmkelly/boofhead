use std::io::{self, Read};

fn neighbours(cells: &[u8], rows: usize, cols: usize, r: usize, c: usize) -> u64 {
    let mut count = 0u64;
    for dr in -1i64..=1 {
        for dc in -1i64..=1 {
            if dr == 0 && dc == 0 {
                continue;
            }
            let nr = r as i64 + dr;
            let nc = c as i64 + dc;
            if nr >= 0 && nc >= 0 && (nr as usize) < rows && (nc as usize) < cols {
                if cells[nr as usize * cols + nc as usize] == 1 {
                    count += 1;
                }
            }
        }
    }
    count
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let header: Vec<u64> = lines
        .next()
        .unwrap()
        .split(' ')
        .map(|field| field.parse::<u64>().unwrap())
        .collect();
    let rows = header[0] as usize;
    let cols = header[1] as usize;
    let generations = header[2];
    let mut cur = vec![0u8; rows * cols];
    for r in 0..rows {
        let line = lines.next().unwrap().as_bytes();
        for c in 0..cols {
            if c < line.len() && line[c] == b'#' {
                cur[r * cols + c] = 1;
            }
        }
    }
    let mut next = vec![0u8; rows * cols];
    for _ in 0..generations {
        for r in 0..rows {
            for c in 0..cols {
                let live = neighbours(&cur, rows, cols, r, c);
                let alive = if cur[r * cols + c] == 1 {
                    live == 2 || live == 3
                } else {
                    live == 3
                };
                next[r * cols + c] = if alive { 1 } else { 0 };
            }
        }
        std::mem::swap(&mut cur, &mut next);
    }
    let mut out = String::new();
    let mut population = 0u64;
    for r in 0..rows {
        for c in 0..cols {
            if cur[r * cols + c] == 1 {
                out.push('#');
                population += 1;
            } else {
                out.push('.');
            }
        }
        out.push('\n');
    }
    out.push_str(&format!("population {}\n", population));
    print!("{}", out);
}
