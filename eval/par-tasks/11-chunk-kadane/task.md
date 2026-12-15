# Task: maximum subarray sum

Write a program that reports the maximum sum of a nonempty contiguous subarray
of a list of integers, together with the total sum of the list.

Use the language's L0 concurrency. In Boofhead, freeze the vector and call
`par.chunks` with a `pure` kernel returning a chunk aggregate, then combine the
aggregates in chunk order. In Rust, compute chunk aggregates with scoped threads
and combine them in order. The result must be deterministic and race-free.

## Input

Line 1 is a decimal count `N` between 1 and 5000. The next `N` lines each hold
one integer between -1000000 and 1000000.

## Output

Print exactly one line:

```
best <B> total <T>
```

`B` is the largest sum of a nonempty contiguous subarray, and `T` is the sum of
all elements. Every line ends with a newline.

## Example

Input:

```
8
-2 1 -3 4 -1 2 1 -5
```

Output:

```
best 6 total -3
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
