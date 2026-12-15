# Task: count vowel bytes

Write a program that counts lowercase and uppercase vowel bytes in ASCII text
from standard input.

Use the language's L0 concurrency. In Boofhead, freeze a vector of the input
bytes and call `par.chunks` with a `pure` kernel that returns the six counters.
In Rust, process byte chunks with scoped threads. The result must be
deterministic and race-free, including for empty input.

## Input

Standard input is arbitrary ASCII text of at most 2000 bytes. It may be empty.

## Output

Vowels are the ten bytes `a e i o u A E I O U`. Count them case-insensitively.
Print exactly one line:

```
a <A> e <E> i <I> o <O> u <U> other <O>
```

`other` is the number of input bytes that are not one of those ten. Every line
ends with a newline.

## Example

Input:

```
Hello, world!
```

Output:

```
a 0 e 1 i 0 o 2 u 0 other 11
```

## Constraints

- Read only standard input and write only standard output.
- The output must be byte exact.
