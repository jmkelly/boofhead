# Task: bank ledger

Write a program that runs a bank ledger from a command list.

## Input

Line 1 is a decimal count `N` between 0 and 500. The next `N` lines each hold one
command, numbered from 1. Account ids are decimal integers from 1 to 1000000000.

- `open <id>` opens an empty account.
- `deposit <id> <amount>` adds an amount from 1 to 1000000000.
- `withdraw <id> <amount>` subtracts an amount from 1 to 1000000000.
- `transfer <from> <to> <amount>` moves an amount from one account to another.
- `close <id>` closes an account.
- `report` prints all open accounts.

A command on an account that is not open fails. Opening an id that is already
open fails. When a command fails for more than one reason, report `noacct`
before `funds` or `balance`. Withdrawing or transferring more than the balance fails. Closing an
account fails when its balance is not zero. A command that is not one of these
six is unknown.

## Output

Successful `open`, `deposit`, `withdraw`, `transfer`, and `close` commands print
nothing.

For a failed command print one line with the command number and the reason:

```
error <line> exists
error <line> noacct
error <line> funds
error <line> balance
error <line> unknown
```

For `report`, print every open account in ascending id order:

```
<id> <balance>
```

Then print `report total <sum> accounts <count>`, where the total is the sum of
all balances and the count is the number of open accounts.

After all commands print a final block in the same form, but ending with:

```
end total <sum> accounts <count>
```

Every line ends with a newline.

## Example

Input:

```
6
open 10
deposit 10 500
withdraw 10 200
transfer 10 20 100
report
close 10
```

Output:

```
error 4 noacct
10 300
report total 300 accounts 1
error 6 balance
10 300
end total 300 accounts 1
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid apart from the failure cases described above.
- All balances and totals fit in signed 64 bit integers.
- The output must be byte exact.
