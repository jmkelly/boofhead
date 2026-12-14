# Task: binary search with a fixed probe rule

Write a program that answers membership queries on a sorted array using one
fixed binary search.

## Input

Line 1 holds two decimal integers separated by one space: `n` and `q`.

`n` is between 1 and 1000 and `q` is between 1 and 200. Line 2 holds `n`
distinct decimal integers in strictly ascending order, separated by one space,
each between -1000000000 and 1000000000. The next `q` lines each hold one decimal
integer query, in the same range.

## Search rule

For each query `x`, run this exact loop with 0-based indices and `lo = 0`,
`hi = n`:

```
probes = 0
while lo < hi:
    mid = lo + (hi - lo) / 2
    probes = probes + 1
    if a[mid] < x:
        lo = mid + 1
    else:
        hi = mid
index = lo
```

Integer division truncates down. The loop finds the first index whose value is
greater than or equal to `x`.

## Output

For each query, print one line:

```
found <index> probes <P>
```

when `index < n` and `a[index] == x`, otherwise:

```
insert <index> probes <P>
```

`P` is the probe count from the loop. Then print one summary line:

```
queries <q> found <F> probes_total <T>
```

`F` counts the found queries and `T` is the sum of all probe counts.

Every line ends with a newline.

## Example

Input:

```
5 3
1 3 5 7 9
1
4
9
```

Output:

```
found 0 probes 3
insert 2 probes 2
found 4 probes 3
queries 3 found 2 probes_total 8
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
