# Task: grid robot

Write a program that moves a robot through a grid and reports the result.

## Input

Line 1 holds two decimal integers separated by one space: `R` and `C`, each
between 1 and 30.

The next `R` lines each hold `C` characters, `.` for an open cell and `#` for an
obstacle. The cell at row 0, column 0 is open.

The final line holds a command string of zero or more characters. `L` turns the
robot left, `R` turns it right, and `F` moves it one cell forward in the
direction it faces. The robot starts at row 0, column 0 facing north. North is
row decreasing, east is column increasing, south is row increasing, and west is
column decreasing. A move that would leave the grid or enter an obstacle is
blocked: the robot stays in place and the blocked count increases.

## Output

Print:

```
pos <row> <column> dir <N|E|S|W>
blocked <count> visited <cells>
```

`visited` is the number of distinct cells the robot occupied, including the
starting cell. Every line ends with a newline.

## Example

Input:

```
3 4
....
.##.
....
RFFFF
```

Output:

```
pos 0 3 dir E
blocked 1 visited 4
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- The output must be byte exact.
