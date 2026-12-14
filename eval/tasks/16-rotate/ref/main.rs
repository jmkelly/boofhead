use std::io::{self, Read};

struct Grid {
    rows: usize,
    cols: usize,
    cells: Vec<Vec<i64>>,
}

fn parse_ints(line: &str) -> Vec<i64> {
    line.split_whitespace()
        .map(|field| field.parse::<i64>().unwrap())
        .collect()
}

impl Grid {
    fn parse(input: &str, rows: usize, cols: usize) -> Grid {
        let mut lines = input.lines().skip(1);
        let mut cells = Vec::with_capacity(rows);
        for _ in 0..rows {
            cells.push(parse_ints(lines.next().unwrap()));
        }
        Grid { rows, cols, cells }
    }

    fn source(&self, row: usize, column: usize, shift: usize) -> i64 {
        self.cells[row][(column + self.cols - shift) % self.cols]
    }

    fn column_sums(&self, shift: usize) -> Vec<i64> {
        let mut sums = vec![0i64; self.cols];
        for column in 0..self.cols {
            for row in 0..self.rows {
                sums[column] += self.source(row, column, shift);
            }
        }
        sums
    }
}

fn render(values: &[i64]) -> String {
    let fields: Vec<String> = values.iter().map(|value| value.to_string()).collect();
    fields.join(" ")
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let header = parse_ints(input.lines().next().unwrap());
    let rows = header[0] as usize;
    let cols = header[1] as usize;
    let shift = (header[2] as u64 % cols as u64) as usize;
    let grid = Grid::parse(&input, rows, cols);
    let mut out = String::new();
    for row in 0..rows {
        let values: Vec<i64> = (0..cols).map(|column| grid.source(row, column, shift)).collect();
        out.push_str(&render(&values));
        out.push('\n');
    }
    let sums = grid.column_sums(shift);
    out.push_str("colsum");
    for sum in &sums {
        out.push_str(&format!(" {}", sum));
    }
    out.push('\n');
    print!("{}", out);
}
