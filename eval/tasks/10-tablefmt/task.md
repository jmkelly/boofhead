# Task: render a price table

Write a program that reads item rows and prints a fixed width table with a total
row.

## Input

Line 1 is a decimal count `N` between 0 and 50. The next `N` lines each hold
three fields separated by commas, with no surrounding spaces:

```
<name>,<qty>,<price>
```

`name` is one to 20 printable ASCII bytes other than a comma. `qty` is a
decimal integer from 0 to 9999. `price` is a decimal integer number of cents
from 0 to 999999, with no leading zero unless it is `0`.

## Output

Print a table with three columns. The header cells are `Item`, `Qty`, and
`Price`, then print every row in input order.

Column widths are the largest content width in that column, header included. The Item cells are left aligned. The Qty and Price cells are right
aligned. A cell is surrounded by one space on each side, cells are separated by
`|`, and the line starts and ends with `|`. A border line is `+`, then for each
column a run of `-` of that column width plus two, then `+`.

The Price cells are printed as dollars and cents, with exactly two fractional
digits and no thousands separator: 150 cents is `1.50`, 5 is `0.05`, 100 is
`1.00`.

The order is: border, header, border, one line per item, border. Every line
ends with a newline.

## Example

Input:

```
3
Apple,3,150
Banana,12,75
Cherry,0,5
```

Output:

```
+--------+-----+-------+
| Item   | Qty | Price |
+--------+-----+-------+
| Apple  |   3 |  1.50 |
| Banana |  12 |  0.75 |
| Cherry |   0 |  0.05 |
+--------+-----+-------+
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- All sums fit in 64 unsigned bits.
- The output must be byte exact.
