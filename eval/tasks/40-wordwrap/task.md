# Task: word wrap

Write a program that wraps text into lines no longer than a given width.

## Input

Line 1 is a decimal integer `W` between 10 and 80, followed by a newline. The
rest of standard input is ASCII text.

A word is a maximal run of bytes other than space, tab, and newline. A blank line
is a line containing only spaces and tabs; it separates paragraphs. Blank lines
at the start or end of the input are ignored, and several blank lines in a row
count as one separator. Newlines that are not blank lines only separate words
inside a paragraph.

## Output

For each paragraph, fill lines greedily: put the next word on the current line
when it fits with one separating space, otherwise start a new line. No output
line has a trailing space. A word longer than `W` is placed alone on its line and
may exceed `W`. Print one empty line between consecutive paragraphs.

If the input contains no words, print nothing. Every printed line ends with a
newline.

## Example

Input:

```
10
the quick brown fox jumps over the lazy dog
```

Output:

```
the quick
brown fox
jumps over
the lazy
dog
```

## Constraints

- Read only standard input and write only standard output.
- The input is ASCII. All lengths are measured in bytes.
- The input is valid; no error reporting is needed.
- The output must be byte exact.
