# Task: fraction arithmetic

Write a program that adds, subtracts, multiplies, and divides fractions, and
prints each result in lowest terms.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold:

```
<a>/<b> <op> <c>/<d>
```

The four values are positive decimal integers from 1 to 10000 with no leading
zero. `op` is one of `+`, `-`, `*`, `/`. The fields are separated by one space.
The second fraction is never zero.

## Output

For each line print the result in lowest terms:

```
<n>/<d>
```

`d` is always positive. Use a minus sign on the numerator for negative results.
Zero prints as `0/1`, and a whole number keeps a denominator of 1, so `6/4`
prints as `3/2` and `4/2` prints as `2/1`.

Every line ends with a newline.

## Example

Input:

```
4
1/2 + 1/3
3/4 - 1/4
2/3 * 3/5
1/2 / 3/4
```

Output:

```
5/6
1/2
2/5
2/3
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No intermediate product or sum overflows a signed 64 bit integer.
- The output must be byte exact.
