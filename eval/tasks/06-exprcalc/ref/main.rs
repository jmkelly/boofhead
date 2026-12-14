use std::io::{self, Read};

struct Parser<'a> {
    s: &'a [u8],
    i: usize,
}

impl<'a> Parser<'a> {
    fn new(s: &'a [u8]) -> Parser<'a> {
        Parser { s, i: 0 }
    }

    fn peek(&self) -> u8 {
        self.s[self.i]
    }

    fn skip(&mut self) {
        while self.i < self.s.len() && (self.s[self.i] == b' ' || self.s[self.i] == b'\t') {
            self.i += 1;
        }
    }

    fn parse_int(&mut self) -> i64 {
        self.skip();
        let start = self.i;
        while self.i < self.s.len() && self.s[self.i].is_ascii_digit() {
            self.i += 1;
        }
        let digits = std::str::from_utf8(&self.s[start..self.i]).unwrap();
        digits.parse::<i64>().unwrap()
    }

    fn parse_primary(&mut self) -> i64 {
        self.skip();
        if self.i < self.s.len() && self.peek() == b'(' {
            self.i += 1;
            let value = self.parse_expr();
            self.skip();
            self.i += 1;
            return value;
        }
        self.parse_int()
    }

    fn parse_unary(&mut self) -> i64 {
        self.skip();
        if self.i < self.s.len() && self.peek() == b'-' {
            self.i += 1;
            return -self.parse_unary();
        }
        self.parse_primary()
    }

    fn parse_term(&mut self) -> i64 {
        let mut value = self.parse_unary();
        loop {
            self.skip();
            if self.i >= self.s.len() {
                break;
            }
            let op = self.peek();
            if op != b'*' && op != b'/' && op != b'%' {
                break;
            }
            self.i += 1;
            let right = self.parse_unary();
            value = match op {
                b'*' => value * right,
                b'/' => value / right,
                _ => value % right,
            };
        }
        value
    }

    fn parse_expr(&mut self) -> i64 {
        let mut value = self.parse_term();
        loop {
            self.skip();
            if self.i >= self.s.len() {
                break;
            }
            let op = self.peek();
            if op != b'+' && op != b'-' {
                break;
            }
            self.i += 1;
            let right = self.parse_term();
            value = if op == b'+' { value + right } else { value - right };
        }
        value
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut out = String::new();
    for _ in 0..count {
        let line = lines.next().unwrap();
        let mut parser = Parser::new(line.as_bytes());
        out.push_str(&format!("{}\n", parser.parse_expr()));
    }
    print!("{}", out);
}
