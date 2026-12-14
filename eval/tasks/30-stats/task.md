# Task: descriptive statistics

Write a program that reports statistics for a list of integers.

## Input

Line 1 is a decimal count `N` between 1 and 1000. The next `N` lines each hold one
decimal integer between -1000000000 and 1000000000.

## Output

Print exactly four lines:

```
count <N> sum <S> min <mn> max <mx>
mean <mean>
median <median>
mode <value> <frequency>
```

- `S`, `mn`, and `mx` are the sum, smallest value, and largest value.
- `mean` is the sum divided by `N`, printed with exactly three fraction digits,
  rounded to the nearest thousandth with a half rounded away from zero.
- `median` is the middle value after sorting, or the average of the two middle
  values. Print a whole result as an integer and a half result with one `.5`
  digit, for example `3` or `-2.5`.
- `mode` is the value that occurs most often. Break a tie by choosing the
  smallest value.

Every line ends with a newline.

## Example

Input:

```
6
2
2
3
3
3
9
```

Output:

```
count 6 sum 22 min 2 max 9
mean 3.667
median 3
mode 3 3
```

## Constraints

- Read only standard input and write only standard output.
- The sum times 1000 fits in a signed 64 bit integer.
- No arithmetic overflows.
- The output must be byte exact.
