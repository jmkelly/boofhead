# Task: multiply big decimal numbers

Write a program that multiplies nonnegative decimal integers that are too large
for a machine word.

## Input

Line 1 is a decimal count `N` between 1 and 100. The next `N` lines each hold two
nonnegative decimal integers separated by one space:

```
<a> <b>
```

Each number has one to 100 digits, no sign, and no leading zero unless the number
is exactly `0`.

## Output

For each line print the product in decimal, no sign, and no leading zero unless
the product is zero.

Every line ends with a newline.

## Example

Input:

```
3
12 34
999 999
0 12345
```

Output:

```
408
998001
0
```

## Constraints

- Read only standard input and write only standard output.
- The program must not depend on a fixed size machine integer for the result.
- The output must be byte exact.
