# Task: vending machine

Write a program that runs a simple vending machine from a command list.

## Input

Line 1 is a decimal count `N` between 0 and 500. The next `N` lines each hold one
command, numbered from 1.

- `coin <c>` inserts `c` cents. `c` is one of 1, 5, 10, 25, 100.
- `buy <code>` buys one item. `code` is `A`, `B`, or `C`.
- `restock <code> <qty>` adds `qty` items, from 0 to 100.

The prices are A = 75 cents, B = 100 cents, C = 150 cents. Credit and stock start
at zero. A command that is not one of these three is unknown.

## Output

For `coin`, print:

```
credit <total credit>
```

For `restock`, print:

```
stock <code> <new stock>
```

For `buy`, when the code is not A, B, or C print `error <line> code`. When the
stock is 0 print `error <line> stock`. When the credit is below the price print
`error <line> funds`. Otherwise remove one item, set the credit to zero, and
print:

```
vend <code> <change>
```

`<change>` is the credit minus the price. For an unknown command print
`error <line> unknown`.

After all commands print:

```
credit <total credit>
stock A <n>
stock B <n>
stock C <n>
```

Every line ends with a newline.

## Example

Input:

```
7
restock A 2
coin 100
buy A
coin 25
buy A
restock B 2
buy B
```

Output:

```
stock A 2
credit 100
vend A 25
credit 25
error 5 funds
stock B 2
error 7 funds
credit 25
stock A 1
stock B 2
stock C 0
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid apart from the error cases described above.
- No arithmetic overflows.
- The output must be byte exact.
