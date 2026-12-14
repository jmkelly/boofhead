use std::io::{self, Read};

struct Lift {
    clock: u64,
    floor: u64,
    waiting: u64,
}

fn distance(a: u64, b: u64) -> u64 {
    if a > b {
        a - b
    } else {
        b - a
    }
}

fn parse_request(line: &str) -> (u64, u64, u64) {
    let mut fields = line.split(' ').map(|field| field.parse::<u64>().unwrap());
    (
        fields.next().unwrap(),
        fields.next().unwrap(),
        fields.next().unwrap(),
    )
}

impl Lift {
    fn new() -> Lift {
        Lift {
            clock: 0,
            floor: 0,
            waiting: 0,
        }
    }

    fn serve(&mut self, t: u64, from: u64, to: u64) -> (u64, u64) {
        let ready = self.clock.max(t);
        let pickup = ready + distance(self.floor, from);
        let drop = pickup + distance(from, to);
        self.waiting += pickup - t;
        self.clock = drop;
        self.floor = to;
        (pickup, drop)
    }

    fn summary(&self) -> String {
        format!(
            "end {} floor {} wait {}\n",
            self.clock, self.floor, self.waiting
        )
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut lift = Lift::new();
    let mut out = String::new();
    for (index, line) in lines.take(count).enumerate() {
        let (t, from, to) = parse_request(line);
        let (pickup, drop) = lift.serve(t, from, to);
        out.push_str(&format!("{} {} {}\n", index + 1, pickup, drop));
    }
    out.push_str(&lift.summary());
    print!("{}", out);
}
