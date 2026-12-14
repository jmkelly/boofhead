# Task: primes and twin pairs

Write a program that lists the primes up to a limit and summarizes them.

## Input

Line 1 holds one decimal integer `L` between 2 and 1000000.

## Output

Print every prime from 2 through `L` inclusive, in ascending order, ten per
line, separated by one space with no trailing space. If the last line is short,
it holds fewer than ten primes.

Then print one summary line:

```
count <P> sum <S> last <L> twins <T>
```

`P` is the number of primes, `S` is their sum, `last` is the largest prime, and
`T` is the number of twin pairs: pairs `(p, p + 2)` where both numbers are prime
and at most `L`.

Every line ends with a newline.

## Example

Input:

```
10
```

Output:

```
2 3 5 7
count 4 sum 17 last 7 twins 2
```

## Constraints

- Read only standard input and write only standard output.
- All sums fit in 64 unsigned bits.
- The program must finish within a few seconds for the maximum limit.
- The output must be byte exact.
