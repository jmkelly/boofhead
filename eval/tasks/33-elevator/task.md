# Task: elevator requests

Write a program that simulates a single elevator serving requests in arrival
order.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold
three integers separated by one space:

```
<t> <from> <to>
```

`t` is the request time from 0 to 1000000. `from` and `to` are floors from 0 to
99. Requests are given in nondecreasing `t` order. The elevator starts at floor 0
at time 0 and carries one request at a time, in input order.

For each request, the pickup time is the later of the request time and the time
the elevator is free, plus the distance from its current floor to `from`. The
drop time is the pickup time plus the distance from `from` to `to`. After a
request the elevator is at `to` and free at the drop time.

## Output

For each request, numbered from 1 in input order, print:

```
<id> <pickup> <drop>
```

Then print one summary line:

```
end <time> floor <floor> wait <wait>
```

`time` and `floor` are the elevator state after the last request. `wait` is the
sum over requests of the pickup time minus the request time.

Every line ends with a newline.

## Example

Input:

```
3
0 0 5
10 5 2
20 5 0
```

Output:

```
1 0 5
2 10 13
3 23 28
end 28 floor 0 wait 3
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
