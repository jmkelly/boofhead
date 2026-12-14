# Task: merge intervals

Write a program that merges overlapping or touching integer intervals.

## Input

Line 1 is a decimal count `N` between 0 and 500. The next `N` lines each hold two
integers separated by one space:

```
<a> <b>
```

`-1000000000 <= a <= b <= 1000000000`. Intervals are closed. Two intervals merge
when they overlap or touch, so `[1, 2]` and `[2, 3]` become `[1, 3]`.

## Output

Print the merged intervals in ascending order, one per line:

```
<a>-<b>
```

Then print:

```
merged <M> input <N> width <W>
```

`M` is the number of merged intervals. `W` is the total covered width, the sum of
`b - a` over the merged intervals.

Every line ends with a newline. When `N` is 0, print only the summary line.

## Example

Input:

```
3
1 3
2 4
6 8
```

Output:

```
1-4
6-8
merged 2 input 3 width 5
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
