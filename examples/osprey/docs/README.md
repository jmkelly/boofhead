# Osprey website docs comparison suite

This directory ports the executable examples from the read-only Osprey website docs
checkout at `/tmp/opencode/osprey` into Boofhead programs with captured expected output.
Boofhead is the comparison target: the ports show which documented examples Boofhead can
express directly, which have a closest direct equivalent, and which depend on Osprey
features Boofhead does not have.

## Scope and counts

Extraction is defined in `tools/osprey_docs_examples.py` and recorded in
`examples/osprey/manifests/docs.json`.

- Scanned: every Markdown file under
  `src/toolchain/website/src/docs/**/*.md`, plus
  `src/toolchain/website/src/status.md` (127 flavour-tagged fenced blocks).
- Supplementary (14 entries): homepage/site data examples in `_data/` (`heroExample.json`,
  `draftExample.json`, `gpuExample.js`, `pythonInterop.js`, `testingExample.js`),
  the resolved `checkout-example.njk` include used by `docs/error-handling.md`, and the
  root `README.md` Osprey example.
- Flavour tags counted: `osprey`, `osprey-ml`, `ospml`, `python`, `ts`/`typescript`,
  `dart`. Shell, TOML, JSON, text, output, CSS, Lean, LLVM and other non-flavour fences
  are skipped. `ospml` is included because the guarantees and proof pages use it for
  Osprey ML discipline examples.
- Blog posts under `src/toolchain/website/src/blog/` are outside the `docs/` + status
  scan requested here and are not included.

Totals:

| Scope | Blocks | ported | equivalent | fragment | not-applicable |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fenced docs + status | 127 | 7 | 60 | 21 | 39 |
| Supplementary | 14 | 0 | 3 | 0 | 11 |
| **All manifest blocks** | **141** | **7** | **63** | **21** | **50** |

By language across all blocks: `osprey` 62, `osprey-ml` 43, `python` 20, `ospml` 13,
`ts` 2, `dart` 1. The manifest also has a complete `by_doc` status breakdown.

- **ported** (7 blocks): direct Boofhead translations of Result/keyword semantics.
- **equivalent** (63 blocks): closest direct Boofhead equivalent where Osprey syntax or
  runtime features differ (flavor twins, float formatting/interpolation, `try`/`use`,
  ownership/memory output, bounded runtime checks, signals, testing checkout).
- **fragment** (21 blocks): illustrative snippets without entry logic/output, or split
  guide blocks that only become a program when combined.
- **not-applicable** (50 blocks): effects/handlers/control/resumptions, fibers/deadlines,
  GPU, FFI/Python interop/process handles, packages, module/proof/bounded-discipline
  diagnostics, or intentionally invalid compile-error examples.

## Ports

Each `.bh` file is a standalone Boofhead program. Its sibling `.expectedoutput` was
captured by running the port with `./boofhead run` (not written by hand), exit code 0,
and was checked against the Osprey expected output shown in the docs where the docs
show one. Outputs for operator snippets come from their inline `// result = ...`
comments; the Python-flavor Row output is inferred from its `print` expression because
the docs page shows no stdout block.

- Error handling: `error_result_badge` (`Res`/`match`), `error_try_sheets`
  (`try`/`finally`/`andThen`/`?:` mapped to `Res` and explicit zero check),
  `error_checkout` (`use`/`andThen`/`?:` mapped to match chains).
- Flavors and Dart: `flavor_shape_area` (all four Shape flavor twins),
  `flavor_pricing` (mixed module project as one file), `flavor_python_row`,
  `dart_counter`.
- Keywords: `keyword_false`, `keyword_true`, `keyword_match`, `keyword_fn`,
  `keyword_import`.
- Operators: `operator_divide`, `operator_equal`, `operator_greater_equal`,
  `operator_greater_than`, `operator_less_equal`, `operator_less_than`,
  `operator_minus`, `operator_modulo`, `operator_multiply`, `operator_not_equal`,
  `operator_plus`, `operator_pipe`.
- Types and memory: `type_any_note`, `type_any_outcome`, `type_http_response`,
  `type_string_utf8`, `memory_squares`, `memory_ownership_lists`.
- Guarantees, signals, testing, Python flavor: `guarantees_bounded_percent`,
  `reactive_signal_count`, `reactive_signal_layer`, `testing_checkout`,
  `python_label_report`.

## Method and mapping notes

Flavor twins and repeated snippets are mapped to one port: the manifest keeps an entry
for every source block, with `boofhead` and `expected_output` pointing at the shared
port where one exists.

Mapping choices worth knowing:

- **Floats.** Osprey prints `9.0` and `5.0`, while Boofhead's canonical float text prints
  `9` and `5`. Ports that need Osprey formatting (`flavor_shape_area`, `flavor_pricing`,
  `operator_divide`) compute the real `f64` result and use a small helper that appends
  `.0` when the value is integral.
- **Literals.** Boofhead requires an expected type for integer literals inside
  comparisons, so comparison operator ports bind typed operands before comparing.
- **String interpolation/concat.** Boofhead has neither; ports use `io.print` arguments
  or `Buf` formatting.
- **Effects, handlers, control and test framework.** Marked `not-applicable` with a
  reason on the block rather than faked. `testing_checkout` is the requested exception:
  it maps the checkout logic, stubs/spies and TAP output to a direct function and
  assertions that compute and print the documented six TAP lines.
- **Bounded guarantees.** The valid `Percent` example and its multi-module main map to
  one `guarantees_bounded_percent.bh` with runtime range checks; the negative
  bound/contract diagnostic examples are `not-applicable`.
- **Reactive signals.** Signal reads/snapshots/refresh/JSON frames become direct cached
  `Snapshot`/`Frame` revisions.
- **Ownership.** Boofhead's affine `Vec` rejects reuse just as Osprey ownership does;
  the port copies a copy-shaped base array twice to show the documented GC/ARC output.
- **Templates/includes.** Literal placeholder fences in `docs/apps.md`,
  `docs/testing.md` and `docs/python/interop.md` stay enumerated as manifest blocks;
  resolved include/data entries record the actual source paths.

## Run and verify

From the repository root:

```bash
# Run one port
./boofhead run examples/osprey/docs/error_result_badge.bh

# Check every port against its captured output
for f in examples/osprey/docs/*.bh; do
  base="${f%.bh}"
  ./boofhead run "$f" > /tmp/boofhead-doc-example.out || exit 1
  diff -u "${base}.expectedoutput" /tmp/boofhead-doc-example.out || exit 1
done

# Verify the manifest covers every extracted block and referenced file exists
python3 tools/osprey_docs_examples.py --check --osprey-root /path/to/osprey
# Without an Osprey checkout, validate the committed manifest and ports:
python3 tools/osprey_docs_examples.py --offline
```

The first `./boofhead run` in a fresh checkout builds stage 0 and can take about a
minute. Verified result: 35 ports, 35/35 matched `.expectedoutput`, and the manifest
covered 141/141 extracted entries.

## Limitations

- Boofhead has no algebraic effects/handlers, control/resumptions, closures/lambdas,
  generics, string interpolation, fibers with deadlines, FFI/Python interop, GPU, package
  manager, or Osprey's flavor/module/namespace syntax. Examples relying on those are
  marked `not-applicable` rather than emulated unless a direct equivalent is small and
  meaningful.
- The four `my-first-app.md` blocks are a single app split across the guide; none is a
  standalone program, so all are `fragment` entries.
- Positive/negative compiler diagnostics from `bounded`/dependent/proof pages are not
  executable Osprey stdout and are `not-applicable`; only the valid Percent computation
  has a runtime-check equivalent.
- The manifest records block excerpts, not full source text. The stable identifier is
  `<source>#b<fence-index>@L<opening-line>` (or `_data/<file>#<field>` for data entries).
