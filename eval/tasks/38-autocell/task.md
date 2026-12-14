# Task: elementary cellular automaton

Write a program that runs a one dimensional cellular automaton for a given rule.

## Input

Line 1 holds three decimal integers separated by one space: `rule`, `W`, and `G`.

`rule` is between 0 and 255. `W` is between 1 and 80. `G` is between 0 and 50.
Line 2 holds the initial row: exactly `W` characters, `.` for dead and `#` for
alive.

## Rule

For each cell, take the three bits formed by its left neighbour, itself, and its
right neighbour, reading a live cell as 1 and a dead cell as 0. The left bit is
the most significant. Treat cells outside the row as dead. The next state of the
cell is bit number `4 * left + 2 * self + right` of `rule`, counting bit 0 as the
least significant.

All cells update at once from the previous row.

## Output

Print the initial row, then one row per generation, for `G + 1` rows of `W`
characters. Then print one summary line:

```
alive <n> rule <rule>
```

`n` is the number of live cells in the final row.

Every line ends with a newline.

## Example

Input:

```
30 11 3
.....#.....
```

Output:

```
.....#.....
....###....
...##..#...
..##.####..
alive 6 rule 30
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- The output must be byte exact.
