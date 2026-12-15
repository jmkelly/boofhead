# Task: prime scan over a range

Write a program that counts and sums the primes in the half-open range
`[L, R)`.

Use the language's L0 concurrency. In Boofhead, call `par.chunks` over the index
range with a `pure` kernel that tests each number in its chunk. In Rust, split
the range across scoped threads. The result must be deterministic and race-free.

## Input

One line holds two decimal integers separated by one space: `L` and `R`, with

```
2 <= L <= R <= 100000
```

## Output

Print exactly one line:

```
count <C> sum <S> max <M>
```

`C` is the number of primes `p` with `L <= p < R`, `S` is their sum, and `M` is
the largest such prime, or `0` when there is none. Every line ends with a
newline.

## Example

Input:

```
10 20
```

Output:

```
count 4 sum 60 max 19
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in an unsigned 64 bit integer.
- The output must be byte exact.
