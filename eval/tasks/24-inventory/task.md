# Task: inventory commands

Write a program that applies inventory commands and reports stock.

## Input

Line 1 is a decimal count `N` between 0 and 500. The next `N` lines each hold one
command. Commands are numbered from 1 in input order.

- `add <item> <qty>` adds `qty`, which is at least 1.
- `remove <item> <qty>` subtracts `qty` when the current stock is at least
  `qty`. Otherwise the command fails and stock is unchanged.
- `set <item> <qty>` sets the stock to `qty`, including 0.
- `report` prints the current stock.

`item` is one to 20 ASCII letters, digits, or underscores. `qty` is a decimal
integer from 0 to 1000000. A command that is not one of these four is unknown.
Items that were never mentioned have no stock.

## Output

For a failed command, print one line and continue:

```
error <line> short
error <line> unknown
```

`<line>` is the command number.

For `report`, print every item with its stock, one per line, sorted by item in
ascending byte order:

```
<item> <qty>
```

Then print `report total <sum>` where the sum is over all stock. Include items
whose stock is 0.

After all commands print a final block in the same form, but ending with:

```
end total <sum> items <count>
```

`<count>` is the number of distinct items in the inventory.

Every line ends with a newline.

## Example

Input:

```
5
add apple 3
remove apple 1
add pear 2
report
remove apple 5
```

Output:

```
apple 2
pear 2
report total 4
error 5 short
apple 2
pear 2
end total 4 items 2
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid apart from the short and unknown cases described above.
- No arithmetic overflows.
- The output must be byte exact.
