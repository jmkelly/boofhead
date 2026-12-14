# Task: money totals

Write a program that parses decimal money amounts, sums them, and prints the
result in a grouped money format.

## Input

Line 1 is a decimal count `N` between 0 and 200. The next `N` lines each hold one
amount:

```
[-]<integer>["."<fraction>]
```

The optional minus sign comes first. The integer part is one or more decimal
digits, possibly with leading zeros, at most 9 digits. The optional fraction is
one or two decimal digits. There are no spaces, plus signs, or thousands
separators. The absolute value is at most 999999999.99.

## Output

Work in cents, the amount times 100 rounded nowhere because the input has at
most two fractional digits. Print four lines:

```
total <sum>
count <N> negative <neg> zero <zero> positive <pos>
max <largest> min <smallest>
mean <mean>
```

`neg`, `zero`, and `pos` count the input amounts by sign. `largest` and
`smallest` are the extreme amounts. `mean` is the sum divided by `N`, rounded to
the nearest cent with a half cent rounded away from zero.

Every printed amount uses this format: a minus sign when negative, the dollars
with a comma between each group of three digits, a decimal point, and exactly
two fraction digits. Zero prints as `0.00` with no sign. Examples: `-1234.5`
prints as `-1,234.50`, `5` prints as `0.05`, and `1000` prints as `10.00`.

When `N` is 0, print `total 0.00`, then the count line with zeros, then
`max - min -` and `mean -`.

Every line ends with a single newline.

## Example

Input:

```
4
12.34
-5.00
0.05
100
```

Output:

```
total 107.39
count 4 negative 1 zero 0 positive 3
max 100.00 min -5.00
mean 26.85
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- Every sum and mean fits in a signed 64 bit integer number of cents.
- The output must be byte exact.
