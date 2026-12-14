# Task: Fibonacci modulo m

Write a program that computes Fibonacci numbers modulo a given modulus.

## Input

Line 1 is a decimal count `N` between 1 and 100. The next `N` lines each hold two
decimal integers separated by one space:

```
<n> <m>
```

`n` is between 0 and 1000000000000000000. `m` is between 1 and 2147483648.

## Output

For each line print `F(n) mod m` on its own line, where `F(0) = 0`,
`F(1) = 1`, and `F(k) = F(k-1) + F(k-2)`. The result is the least
nonnegative remainder.

Every line ends with a newline.

## Example

Input:

```
5
0 10
1 10
2 10
10 100
100 1000000007
```

Output:

```
0
1
1
55
687995182
```

## Constraints

- Read only standard input and write only standard output.
- No arithmetic overflows a 64 unsigned bit integer under these bounds.
- `n` is far too large for an iterative loop, so the program must use a
  logarithmic method.
- The output must be byte exact.
