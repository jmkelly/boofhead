# Task: Game of Life

Write a program that runs Conway's Game of Life on a small grid.

## Input

Line 1 holds three decimal integers separated by one space: `R`, `C`, and `G`.
`R` and `C` are between 1 and 30, and `G` is between 0 and 100.

The next `R` lines each hold `C` characters, `.` for a dead cell and `#` for a
live cell.

Cells outside the grid are dead. A live cell stays alive when it has two or
three live neighbours and dies otherwise. A dead cell becomes alive when it has
exactly three live neighbours. Each generation uses the previous generation for
all cells at once.

## Output

Print the grid after `G` generations, using `R` lines of `C` characters with `.`
and `#`, then one summary line:

```
population <n>
```

`n` is the number of live cells in the final grid.

Every line ends with a newline.

## Example

Input:

```
3 3 1
...
###
...
```

Output:

```
.#.
.#.
.#.
population 3
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- The output must be byte exact.
