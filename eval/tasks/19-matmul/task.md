# Task: matrix product

Write a program that multiplies two integer matrices.

## Input

Line 1 holds three decimal integers separated by one space: `r`, `c`, and `k`.
Each is between 1 and 30.

Then `r` lines follow, each with `c` decimal integers separated by one space:
matrix `A` with `r` rows and `c` columns.

Then `c` lines follow, each with `k` decimal integers separated by one space:
matrix `B` with `c` rows and `k` columns.

Every matrix entry is between -1000 and 1000.

## Output

Print the product `A * B`, which has `r` rows and `k` columns. Print one line per
row with one space between values and no trailing space.

Then print one summary line:

```
max <largest> sum <sum>
```

`largest` is the largest entry of the product and `sum` is the sum of all its
entries. All values fit in a signed 64 bit integer.

Every line ends with a newline.

## Example

Input:

```
2 2 2
1 2
3 4
5 6
7 8
```

Output:

```
19 22
43 50
max 50 sum 134
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
