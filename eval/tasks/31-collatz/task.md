# Task: Collatz trajectories

Write a program that reports the length and peak of Collatz trajectories.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold one
decimal integer `n` between 1 and 1000000.

## Output

The Collatz step maps an even `n` to `n / 2` and an odd `n` to `3 * n + 1`, and
stops at 1. For each input, print:

```
<n> <steps> <peak>
```

`steps` is the number of steps to reach 1, and `peak` is the largest value on the
trajectory including the starting value. For `n = 1`, print `1 0 1`.

Then print one summary line for the input with the most steps:

```
longest <n> <steps> <peak>
```

Break a tie by choosing the smallest `n`.

Every line ends with a newline.

## Example

Input:

```
3
1
6
27
```

Output:

```
1 0 1
6 8 16
27 111 9232
longest 27 111 9232
```

## Constraints

- Read only standard input and write only standard output.
- Every trajectory under these bounds fits in 64 unsigned bits.
- The program must finish within a few seconds.
- The output must be byte exact.
