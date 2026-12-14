# Task: rotate matrix rows

Write a program that rotates every row of an integer matrix to the right and
reports the column sums.

## Input

Line 1 holds three decimal integers separated by one space: `R`, `C`, and `K`.

`R` is the row count from 1 to 50. `C` is the column count from 1 to 50. `K` is a
nonnegative integer from 0 to 1000000000. Then `R` lines follow, each with `C`
decimal integers separated by one space. Each value is between -1000000 and
1000000.

## Output

Rotate each row to the right by `K` positions, wrapping around, so a rotation by
`C` leaves a row unchanged. Print the rotated matrix with one line per row and
one space between values, with no trailing space before the newline.

Then print the column sums of the rotated matrix on one line:

```
colsum <s0> <s1> ... <s> 
```

with one space between the label and the first sum, one space between sums, and
a newline at the end. All sums fit in a signed 64 bit integer.

## Example

Input:

```
2 3 1
1 2 3
4 5 6
```

Output:

```
3 1 2
6 4 5
colsum 9 5 7
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
