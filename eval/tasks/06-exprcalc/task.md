# Task: integer expression calculator

Write a program that evaluates integer arithmetic expressions with the usual
precedence.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold
one complete expression.

An expression is one of:

- a decimal integer literal with no sign and no underscore, at most 1000000000
- a parenthesised expression
- a unary minus applied to an expression
- two expressions joined by `+`, `-`, `*`, `/`, or `%`

Spaces are allowed between tokens, including before and after the whole
expression. They never appear inside an integer. The expression is valid:
parentheses balance and every `/` and `%` has a nonzero right operand.

Precedence from tightest to loosest is unary minus, then `* / %`, then `+ -`.
Binary operators of the same precedence associate to the left. Unary minus binds
tighter than `*`, so `-2*3` is `(-2)*3`.

Integer division truncates toward zero. The remainder `%` has the sign of the
left operand, so `-10 / 3` is `-3` and `-10 % 3` is `-1`. Every literal,
intermediate value, and result fits in a signed 64 bit integer, and no division
overflows.

## Output

For each expression, print its value in decimal on its own line, with a minus
sign when negative.

## Example

Input:

```
4
1+2*3
(1+2)*3
-5+2
100/5/2
```

Output:

```
7
9
-3
10
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows, and no trap occurs on any input.
- The output must be byte exact.
