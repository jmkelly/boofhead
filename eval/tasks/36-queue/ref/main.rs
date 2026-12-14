use std::io::{self, Read};

struct Job {
    arrival: u64,
    service: u64,
}

struct Queue {
    free: u64,
    total_wait: u64,
    max_wait: u64,
}

impl Queue {
    fn new() -> Queue {
        Queue {
            free: 0,
            total_wait: 0,
            max_wait: 0,
        }
    }

    fn serve(&mut self, job: &Job) -> (u64, u64, u64) {
        let start = self.free.max(job.arrival);
        let done = start + job.service;
        let wait = start - job.arrival;
        self.free = done;
        self.total_wait += wait;
        self.max_wait = self.max_wait.max(wait);
        (start, done, wait)
    }

    fn summary(&self) -> String {
        format!(
            "end {} total_wait {} max_wait {}\n",
            self.free, self.total_wait, self.max_wait
        )
    }
}

fn parse_job(line: &str) -> Job {
    let mut fields = line.split(' ');
    Job {
        arrival: fields.next().unwrap().parse().unwrap(),
        service: fields.next().unwrap().parse().unwrap(),
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let jobs: Vec<Job> = lines.take(count).map(parse_job).collect();
    let mut queue = Queue::new();
    let mut out = String::new();
    for (index, job) in jobs.iter().enumerate() {
        let (start, done, wait) = queue.serve(job);
        out.push_str(&format!("{} {} {} {}\n", index + 1, start, done, wait));
    }
    out.push_str(&queue.summary());
    print!("{}", out);
}
