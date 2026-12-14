#!/bin/sh
# Build the program in this directory and run the public cases.
# Written into each solver workspace by tools/g9.py, never edited by a solver.
set -u
BOOFHEAD=${BOOFHEAD:-./boofhead}

if [ -f main.bh ]; then
  if ! "$BOOFHEAD" build main.bh --opt=2 -o prog; then
    echo "build: FAIL"
    exit 1
  fi
elif [ -f main.rs ]; then
  if ! rustc -O main.rs -o prog; then
    echo "build: FAIL"
    exit 1
  fi
else
  echo "build: no main.bh or main.rs"
  exit 1
fi
echo "build: OK"

passed=0
total=0
failed=0
for input in public/case-*.in; do
  total=$((total + 1))
  name=${input%.in}
  ./prog < "$input" > "$name.actual" 2> "$name.err"
  code=$?
  if [ "$code" -eq 0 ] && cmp -s "$name.actual" "$name.out"; then
    echo "$(basename "$name"): pass"
    passed=$((passed + 1))
  else
    echo "$(basename "$name"): FAIL (exit $code)"
    diff -u "$name.out" "$name.actual" | head -40
    failed=$((failed + 1))
  fi
done
echo "$passed/$total public cases passed"
[ "$failed" -eq 0 ]
