# Task: chunk summary of integers

Write a program that reports the count, sum, minimum, and maximum of a list of
signed integers.

Use the language's L0 concurrency so the scan is split across workers. In
Boofhead, freeze the vector and call `par.chunks` with a `pure` kernel that
summarises one index range. In Rust, split the data into chunks and process them
with scoped threads. The result must be deterministic and race-free at every
worker count.

## Input

Line 1 is a decimal count `N` between 1 and 10000. The next `N` lines each hold
one signed integer between -1000000000 and 1000000000.

## Output

Print exactly one line:

```
count <N> sum <S> min <mn> max <mx>
```

Every line ends with a newline.

## Example

Input:

```
5
3
-1
4
1
5
```

Output:

```
count 5 sum 12 min -1 max 5
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
