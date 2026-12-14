use std::io::{self, Read};

fn parse_ints(line: &str) -> Vec<i64> {
    line.split_whitespace()
        .map(|field| field.parse::<i64>().unwrap())
        .collect()
}

fn parse_matrix(lines: &mut std::str::Lines, rows: usize) -> Vec<Vec<i64>> {
    let mut matrix = Vec::with_capacity(rows);
    for _ in 0..rows {
        matrix.push(parse_ints(lines.next().unwrap()));
    }
    matrix
}

fn multiply(a: &[Vec<i64>], b: &[Vec<i64>], rows: usize, inner: usize, cols: usize) -> Vec<Vec<i64>> {
    let mut product = vec![vec![0i64; cols]; rows];
    for i in 0..rows {
        for j in 0..cols {
            let mut value = 0i64;
            for t in 0..inner {
                value += a[i][t] * b[t][j];
            }
            product[i][j] = value;
        }
    }
    product
}

fn report(product: &[Vec<i64>]) -> String {
    let mut out = String::new();
    let mut largest: Option<i64> = None;
    let mut total = 0i64;
    for row in product {
        for (index, value) in row.iter().enumerate() {
            if index > 0 {
                out.push(' ');
            }
            out.push_str(&value.to_string());
            total += value;
            largest = Some(match largest {
                Some(current) if current >= *value => current,
                _ => *value,
            });
        }
        out.push('\n');
    }
    out.push_str(&format!("max {} sum {}\n", largest.unwrap(), total));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let header = parse_ints(lines.next().unwrap());
    let rows = header[0] as usize;
    let inner = header[1] as usize;
    let cols = header[2] as usize;
    let a = parse_matrix(&mut lines, rows);
    let b = parse_matrix(&mut lines, inner);
    let product = multiply(&a, &b, rows, inner, cols);
    print!("{}", report(&product));
}
