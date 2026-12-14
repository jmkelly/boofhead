use std::io::{self, Read};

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
    let mut grid = vec![0u8; rows * cols];
    for r in 0..rows {
        let line = lines.next().unwrap().as_bytes();
        for c in 0..cols {
            if c < line.len() && line[c] == b'#' {
                grid[r * cols + c] = 1;
            }
        }
    }
    let commands = lines.next().unwrap_or("");
    let dr = [-1i64, 0, 1, 0];
    let dc = [0i64, 1, 0, -1];
    let dirs = ['N', 'E', 'S', 'W'];
    let mut row = 0usize;
    let mut col = 0usize;
    let mut face = 0usize;
    let mut blocked = 0u64;
    let mut seen = vec![0u8; rows * cols];
    seen[0] = 1;
    let mut visited = 1u64;
    for command in commands.bytes() {
        match command {
            b'L' => face = (face + 3) % 4,
            b'R' => face = (face + 1) % 4,
            b'F' => {
                let nr = row as i64 + dr[face];
                let nc = col as i64 + dc[face];
                if nr >= 0
                    && nc >= 0
                    && (nr as usize) < rows
                    && (nc as usize) < cols
                    && grid[nr as usize * cols + nc as usize] == 0
                {
                    row = nr as usize;
                    col = nc as usize;
                    if seen[row * cols + col] == 0 {
                        seen[row * cols + col] = 1;
                        visited += 1;
                    }
                } else {
                    blocked += 1;
                }
            }
            _ => {}
        }
    }
    println!("pos {} {} dir {}", row, col, dirs[face]);
    println!("blocked {} visited {}", blocked, visited);
}
