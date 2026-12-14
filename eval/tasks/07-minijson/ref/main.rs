use std::io::{self, Read};

struct Stats {
    objects: u64,
    arrays: u64,
    strings: u64,
    numbers: u64,
    bools: u64,
    nulls: u64,
    depth: u64,
    strbytes: u64,
}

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
        while self.i < self.s.len() {
            let b = self.s[self.i];
            if b == b' ' || b == b'\t' || b == b'\n' || b == b'\r' {
                self.i += 1;
            } else {
                break;
            }
        }
    }

    fn parse_string(&mut self) -> u64 {
        self.skip();
        self.i += 1;
        let start = self.i;
        while self.i < self.s.len() && self.s[self.i] != b'"' {
            self.i += 1;
        }
        let len = (self.i - start) as u64;
        self.i += 1;
        len
    }

    fn expect(&mut self, b: u8) {
        self.skip();
        if self.i < self.s.len() && self.peek() == b {
            self.i += 1;
        }
    }

    fn parse_value(&mut self, st: &mut Stats, depth: u64) {
        self.skip();
        if depth > st.depth {
            st.depth = depth;
        }
        let b = self.peek();
        if b == b'{' {
            st.objects += 1;
            self.i += 1;
            self.skip();
            if self.i < self.s.len() && self.peek() == b'}' {
                self.i += 1;
                return;
            }
            loop {
                self.parse_string();
                self.expect(b':');
                self.parse_value(st, depth + 1);
                self.skip();
                if self.i < self.s.len() && self.peek() == b',' {
                    self.i += 1;
                } else {
                    break;
                }
            }
            self.expect(b'}');
            return;
        }
        if b == b'[' {
            st.arrays += 1;
            self.i += 1;
            self.skip();
            if self.i < self.s.len() && self.peek() == b']' {
                self.i += 1;
                return;
            }
            loop {
                self.parse_value(st, depth + 1);
                self.skip();
                if self.i < self.s.len() && self.peek() == b',' {
                    self.i += 1;
                } else {
                    break;
                }
            }
            self.expect(b']');
            return;
        }
        if b == b'"' {
            let len = self.parse_string();
            st.strings += 1;
            st.strbytes += len;
            return;
        }
        if b == b't' || b == b'f' {
            while self.i < self.s.len() && self.peek().is_ascii_lowercase() {
                self.i += 1;
            }
            st.bools += 1;
            return;
        }
        if b == b'n' {
            while self.i < self.s.len() && self.peek().is_ascii_lowercase() {
                self.i += 1;
            }
            st.nulls += 1;
            return;
        }
        if b == b'-' {
            self.i += 1;
        }
        while self.i < self.s.len() && self.peek().is_ascii_digit() {
            self.i += 1;
        }
        st.numbers += 1;
    }
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let mut parser = Parser::new(&input);
    let mut st = Stats {
        objects: 0, arrays: 0, strings: 0, numbers: 0,
        bools: 0, nulls: 0, depth: 0, strbytes: 0,
    };
    parser.parse_value(&mut st, 0);
    println!(
        "ok objects={} arrays={} strings={} numbers={} bools={} nulls={} depth={} strbytes={}",
        st.objects, st.arrays, st.strings, st.numbers, st.bools, st.nulls, st.depth, st.strbytes
    );
}
