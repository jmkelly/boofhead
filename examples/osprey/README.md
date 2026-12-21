# Osprey example ports

This directory holds Boofhead ports of Osprey's runnable examples, proof-safety
programs, discipline examples, website documentation blocks, and a
failscompilation comparison matrix. `manifests/` records every Osprey source
file or documentation block, its Boofhead mapping or gap, and its expected
output.

Each subdirectory has its own README with method and limitations. The
maintained overview, counts, commands, and the Lean proof gate are in
[`../../docs/OSPREY-EXAMPLES.md`](../../docs/OSPREY-EXAMPLES.md).

Run the whole comparison suite from the repository root:

```sh
python3 tools/osprey_examples.py --check
```

That command verifies manifests, runs all 61 positive Boofhead ports against
their expected outputs, checks the 62 negative cases, validates documentation
coverage, and runs the Lean gate. Add `--skip-lean` when Lean is not installed.
