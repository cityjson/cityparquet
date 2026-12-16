---
name: testing-cityparquet-toolchain
description: Use when asked for extensive, end-to-end, interoperability or lossless round-trip testing of the CityParquet tool chain (cityparquet-rs, duckdb-cityjson, duckdb-3d) on real datasets, before a release, or after a change to any reader, writer or the encoding.
---

# Testing the CityParquet tool chain on real data

`test/toolchain/` pushes every corpus dataset through every writer and reader
and compares what comes back with the source. The comparator
(`cjcompare.py`) shares no code with any tool under test, so a tool cannot
pass by agreeing with itself. Your job is to run it, find whose bug each
failure is, and report. Never make a run greener by changing what is checked.

## 1. Get the tools

| Variable             | Default                                                         | How to get it                                                       |
| -------------------- | --------------------------------------------------------------- | ------------------------------------------------------------------- |
| `CITYPARQUET`        | `lib/cityparquet-rs/target/release/cityparquet`                 | `cd lib/cityparquet-rs && cargo build --release -p cityparquet-cli` |
| `CITYJSON_EXTENSION` | unset: `INSTALL cityjson FROM community` (v0.5.0, DuckDB 2.0.0) | a path: `just -f lib/duckdb-cityjson/justfile build`                |
| `THREE_D_EXTENSION`  | unset: `INSTALL three_d FROM community` (v0.3.0, DuckDB 2.0.0)  | a path: `make -C lib/duckdb-3d`                                     |
| `CITYGML_TOOLS`      | `benchmark/formats/tools/citygml-tools/citygml-tools`           | `just fetch-tools` (needs Java 17+)                                 |
| `TOOLCHAIN_WORK`     | `test/runs/toolchain` (ignored)                                 | any directory with a few GB free                                    |

Test what the user asked about. The community extension builds are the
released code of the commits the submodules pin. To test other extension
code, such as a submodule's `develop`, build that commit, set the variable to
its `build/release/extension/<name>/<name>.duckdb_extension`, and say which
commit in the report. The report's environment records which build answered
(`installed_from`). A missing tool skips its steps, and the report lists
them.

The extension reads and writes CityGML only in a build that links the
CityGML crates (`CITYJSON_ENABLE_CITYGML`, on by default, needs a Rust
toolchain). The harness asks the loaded build (`duck.py capabilities`): where
`read_citygml` is missing, as in v0.5.0, every extension step on a CityGML
dataset is a skip that says so, and the CityGML round trip of the extension
was not tested. Say that in the report; do not count it as a pass.

## 2. Run

```sh
uv run --python 3.12 --with duckdb==2.0.0 --with flatcitybuf==0.5.2 --with pytest \
  pytest -q test/toolchain/test_cjcompare.py          # the comparator itself first
alias tc='uv run --python 3.12 --with duckdb==2.0.0 --with flatcitybuf==0.5.2 test/toolchain/run.py'
tc fetch --profile quick        # pinned by sha256; a mismatch stops, it never refetches
tc run --profile quick          # writes run-<time>/results.jsonl and report.md
tc run --only rotterdam,delft-fcb --keep   # rerun a few, keep their outputs
tc report RUN_DIR               # rewrite report.md from results.jsonl
tc citydb [--only ID,...]       # the 3DCityDB v5 family: needs docker or podman
```

The `citydb` family loads each `[[citydb]]` source into 3DCityDB with
citydb-tool and checks the direct database reader (`cityparquet convert
postgresql://…`) against citydb-tool's own export, and the package's way
back into a second database. Its steps are named `C2` to `C6`; a failing
step there is the citydb reader in `lib/citygml-rs/crates/citydb`, the
CityGML crates it maps through, or a citydb-tool asymmetry (`known.toml`
records the understood ones).

`quick` takes about ten minutes on four cores; `full` adds the large city
models and `xl` the whole Helsinki CityJSONSeq. DuckDB is pinned to the
version the extensions target.

## 3. Read the statuses

| Status     | Meaning                                                                                                                                                                                                                                                                         |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pass`     | Equal as a model.                                                                                                                                                                                                                                                               |
| `admitted` | Equal up to a loss the specification allows: a row of the round-trip table in `01-dataset-package.mdx`, a ring of fewer than three distinct positions (`03-geometry-semantics`), or a date-time respelled as the same UTC instant (`02-object-table-schema`, Temporal columns). |
| `noted`    | A difference no rule covers but which changes no content (two writers' column choices, a rotated ring start). Listed for a reader to judge.                                                                                                                                     |
| `known`    | Every failure line in the step matches `known.toml`.                                                                                                                                                                                                                            |
| `fail`     | Anything else.                                                                                                                                                                                                                                                                  |

## 4. Find whose bug it is

The step name says which tool produced the output:

| Failing step                                                | Look at                                                                      |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------- |
| `rs convert`, `rs export`, `round trip rs`                  | cityparquet-rs reader or writer                                              |
| `dk write`, `dk export`, `round trip dk`                    | duckdb-cityjson (`duck.py` holds the exact SQL)                              |
| `cross dk package -> rs export` while both round trips pass | how cityparquet-rs reads the extension's package, or the reverse             |
| `packages agree (...)`                                      | the two writers disagree; the round trips say which is right                 |
| `three_d ...`                                               | duckdb-3d, or a package it cannot parse                                      |
| `round trip rs` on CityGML only                             | the GML writer: `gml census` counts elements, citygml-tools reads both sides |

On a CityGML dataset the extension goes through the same crates as
cityparquet-rs (`lib/citygml-rs`), behind its own C interface
(`lib/duckdb-cityjson/rust/citygml-ffi`), so the steps come in pairs:

| Extension step on CityGML                                                | What it does                                                                          |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------- |
| `dk write`, `dk export (dk package)`, `round trip dk`                    | `insert_citygml` into a package, `COPY (FORMAT citygml)` back in the source's version |
| `dk read gml (-> cityjsonseq)`, `readers agree on the source (rs vs dk)` | `read_citygml` alone, against what cityparquet-rs reads from the same document        |
| `dk write gml (direct)`, `round trip dk direct`                          | `read_citygml` straight to `COPY (FORMAT citygml, STRICT true)`, no package between   |
| `dk write gml X -> Y`, `writers agree on Y (rs vs dk)`                   | the other CityGML version, compared with `cityparquet export --citygml-version Y`     |
| `dk export gml (rs package)`, `cross rs package -> dk export`            | the extension writes CityGML from the package cityparquet-rs made                     |

Read a failure there against its pair:

- The same failure line in the `rs` step and the `dk` step is the crates
  (reader or GML writer), once, not two defects.
- A `dk` step failing where its `rs` pair passes is the extension: the C
  interface, the CityJSONSeq text it hands the crates (`COPY ... (FORMAT
cityjsonseq)` of the same query shows it), or the package's way in and out.
- `readers agree` or `writers agree` failing while both round trips pass is
  the two front ends giving the crates different input or options.

Same-version direct writes are `STRICT`: a loss the writer reports fails the
step. Writes from a package and into the other version are not, because the
writer reports restructuring there too (a group's members written as
objects of their own in 3.0); the report lists what the extension warned
about with the step, and the round trip judges the content.

Before calling it a tool bug, rule out the harness: reproduce with the
tool alone on the source file (a `cityparquet` command or one SQL
statement) and check the input is valid for its format. Read the
specification and the tool's own docs (`lib/duckdb-cityjson/docs/FUNCTIONS.md`)
before deciding a behaviour is wrong. A fixture that is not valid CityJSON
gets a repair step in `corpus.toml` (`derive = "fix:..."`), not a known
issue.

## 5. Rules that keep the result honest

- **Never loosen a check to pass a run.** A new admitted loss needs a rule in
  the specification first; cite it where the comparator admits it.
- **A comparator change needs a mutation test** in `test_cjcompare.py` that
  fails without the change, on real corpus data.
- **`known.toml` is for decided or tracked issues**, each with a reference.
  A failure nobody has triaged stays a failure.
- **Datasets are pinned.** Add one with its size and sha256, its profile,
  and what it exercises.

## 6. Report

`report.md` in the run directory has the verdict, versions, corpus, a
category matrix per round trip, every step per dataset, the failures and
the known issues. Deliver it with a findings list on top: one line per
distinct defect, the tool that owns it, the datasets that show it, and a
minimal reproduction. Group the many failures one defect causes under that
defect.
