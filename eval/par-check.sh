#!/bin/sh
# Build the program in this directory and run the public cases.
# Written into each solver workspace by tools/g20.py, never edited by a solver.
set -u
BOOFHEAD=${BOOFHEAD:-./boofhead}
COUNTS="1 2 3 5 8"

if [ -f main.bh ]; then
  if grep -Eq '^[[:space:]]*use[[:space:]]+(os|time|rand)[[:space:]]*;' main.bh; then
    echo "l0: FAIL (L1 module import)"
    exit 1
  fi
  if ! grep -Eq '(^|[^[:alnum:]_])(par\.(map|update|chunks)|task\.(spawn|join|join_all))([^[:alnum:]_]|$)' main.bh; then
    echo "l0: FAIL (no par or task call in main.bh)"
    exit 1
  fi
  if ! "$BOOFHEAD" build main.bh --opt=2 -o prog; then
    echo "build: FAIL"
    exit 1
  fi
elif [ -f main.rs ]; then
  if grep -Eq '(^|[^[:alnum:]_])(unsafe|static[[:space:]]+mut)([^[:alnum:]_]|$)' main.rs; then
    echo "race: FAIL (unsafe or static mut in main.rs)"
    exit 1
  fi
  if ! grep -Eq 'std::thread|thread::' main.rs; then
    echo "parallel: FAIL (no std::thread use in main.rs)"
    exit 1
  fi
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
  ok=1
  if [ -f main.bh ]; then
    for w in $COUNTS; do
      BOOFHEAD_WORKERS=$w ./prog < "$input" > "$name.actual" 2> "$name.err"
      code=$?
      if [ "$code" -ne 0 ] || ! cmp -s "$name.actual" "$name.out"; then
        echo "$(basename "$name") w$w: FAIL (exit $code)"
        diff -u "$name.out" "$name.actual" | head -20
        ok=0
        break
      fi
    done
  else
    ./prog < "$input" > "$name.actual" 2> "$name.err"
    code=$?
    if [ "$code" -ne 0 ] || ! cmp -s "$name.actual" "$name.out"; then
      echo "$(basename "$name"): FAIL (exit $code)"
      diff -u "$name.out" "$name.actual" | head -20
      ok=0
    fi
  fi
  if [ "$ok" -eq 1 ]; then
    echo "$(basename "$name"): pass"
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
  fi
done
echo "$passed/$total public cases passed"
[ "$failed" -eq 0 ]
