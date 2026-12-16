# CLAUDE.md

Repo-wide orientation for the **CityParquet** monorepo — the specification, its
implementations, and the benchmarks the design is argued from. Each sub-area has
its own `CLAUDE.md` with detailed, authoritative instructions — **defer to those
when working inside them.**

## What this repo is

A **cloud-native delivery stack for 3D city models.** It takes CityJSON /
CityJSONSeq / CityGML and makes them storable, discoverable and queryable at
national-to-global scale over cloud object storage, via a columnar Parquet
encoding (**CityParquet**) and a DuckDB/DuckLake lakehouse (**CityLake**).

The **normative specification** lives in `documents/docs/03-specification/`,
with the reasoning in `04-design-decisions/` and the genuinely unsettled parts in
`documents/open-questions.md`, which is kept in the repository rather than on the
site. It is the authoritative _what_; the implementations under
`lib/` are catching up to it.

Architectural decisions about the implementations — and the format decisions taken
while building them — are recorded in `ai/decision-records/`. Read
the relevant records there before making an architectural change.

## Layout

| Path                   | What                                                                                                                                                         | Authoritative instructions             |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------- |
| `documents/`           | Blume docs site — the **normative CityParquet specification**, design decisions; `open-questions.md` beside it                                               | `documents/blume.config.ts`            |
| `lib/cityparquet-rs/`  | **Rust reference implementation** — the reader/writer that _owns_ the encoding; the `cityparquet` CLI                                                        | its `CLAUDE.md`                        |
| `lib/citygml-rs/`      | CityGML readers and writers (`citygml`, `citygml-core`, `citygml2`, `citygml3`) — a Cargo workspace of their own, shared by `cityparquet-rs` and FlatCityBuf | its `CLAUDE.md`                        |
| `lib/citylake/`        | Rust data-lake framework + web API; the lakehouse runtime. **Work in progress.** Its own Cargo workspace                                                     | its `CLAUDE.md`                        |
| `lib/duckdb-cityjson/` | DuckDB CityJSON extension — SQL-native CityJSON I/O and an executable prototype of the encoding. **Submodule**                                               | its `CLAUDE.md`                        |
| `lib/duckdb-3d/`       | DuckDB 3D extension — 3D solid processing (`SOLID_3D`). Strict TDD. **Submodule**                                                                            | its `CLAUDE.md`                        |
| `lib/cityparquet-py/`  | Python bindings (PyO3, maturin) over `cityparquet-rs`: convert, export, validate. A Cargo project of its own                                                 | its `README.md`                        |
| `usecase/`             | Use-case CLIs (`energy`, `morphology`), each its own `uv` project                                                                                            | `usecase/README.md`                    |
| `scripts/`             | Conversion drivers: `catalog2cityparquet` (the STAC catalogue) and `3dbag2cityparquet`                                                                       | each one's `README.md`                 |
| `docs/`                | Audits, plans and design specs; not normative                                                                                                                | —                                      |
| `benchmark/`           | Three benchmark families: `formats/` (cross-format), `databases/` (vs cjdb / 3DCityDB v5), `plot/` (renderers)                                               | `benchmark/README.md`                  |
| `test/`                | `TESTING.md`, the cross-module manual walkthrough, `run-all.sh`, and `toolchain/`: every tool chain on real datasets, with its own comparator                | skill: `testing-cityparquet-toolchain` |
| `ai/mcp/`              | The **MCP server** — the specification, the function references, dataset description and sandboxed SQL, for agents                                           | its `CLAUDE.md`                        |
| `ai/plugin/`           | The **agent skills** — four Markdown skills, shipped as a Claude Code plugin (`.claude-plugin/marketplace.json` at the root) and as an APM package           | its `README.md`                        |
| `example/`             | Small inputs; anything worth measuring is fetch-scripted                                                                                                     | —                                      |

Generated benchmark inputs, evidence and summaries belong in `benchmark/runs/`. It is ignored except for the full-profile results, `network/` and `summary/full/`, which are committed as evidence. Do not place new benchmark outputs in a sibling checkout.

## How the pieces fit together

- **CityParquet** is a **directory of Parquet files split by CityGML module**
  (`building.parquet`, `transportation.parquet`, …), one row per city object,
  with **WKB geometry in a per-LoD `geometry_lod*` column** paired with a
  `geometry_properties_lod*` struct carrying the CityGML CM information WKB
  cannot hold (semantic surfaces, shell structure), plus optional `materials` /
  `textures` / `implicit_geometries` sidecars. Footer metadata is a `city` object
  alongside a GeoParquet-conformant `geo` object; `metadata.json` is a STAC Item
  (city3d extension). At LoD0 a footprint _is_ GeoParquet; solids step beyond
  GeoParquet's WKB vocabulary and are declared only in `city`.
- **`lib/duckdb-cityjson`** is a second, SQL-native executable prototype of the
  same encoding, and CityLake's only CityJSON I/O path. (`cityparquet-rs` does
  carry its own Rust CityJSON/CityGML reader/writer — that rule is scoped to
  CityLake.)
- **`lib/duckdb-3d`** operates on the WKB 3D geometry CityParquet carries.
- The **City3D STAC extension** (separate `city3d-stac-tool` repo, consumed as
  the `city3d-stac-types` and `city3d-stac-gen` crates from crates.io) is the
  discovery layer in front of the stack.
- Recurring design principle: **separation of geometry from appearance**
  (material/texture), following OBJ/COLLADA/glTF precedent.

## The Cargo workspaces, and why

`lib/cityparquet-rs` is the library. `lib/citygml-rs` holds the CityGML
readers and writers it path-depends on, a workspace of their own because FlatCityBuf uses
them too and they may move to a repository of their own. `benchmark/readbench`
is the read benchmark's harness — **its own workspace**, living with the
corpora, results, scripts and renderers it belongs to. `lib/citylake` is a
fourth. `lib/cityparquet-py` is a single-crate project outside all four.
Consequences:

- `cd lib/cityparquet-rs && just check` gates the **library alone** and is
  self-contained: no `uv`, no `jq`, no corpus, no local extension build. That
  is the point of the split. It does need `cargo-nextest`, `npx` (Prettier) and
  `just fixtures` run once. The root `just check` runs all four workspaces
  — the library's own gate, `lib/citygml-rs`'s, `benchmark/readbench`'s, the two harness
  suites (`plot-test` for `benchmark/plot`, `scripts-test` for
  `benchmark/scripts`) and `citylake-check` — plus the MCP server's gate.
- `benchmark/readbench` path-depends on `../../lib/cityparquet-rs/crates/core`,
  and through it on the same `cjseq` release the library pins; it declares no
  `cjseq` of its own.
- Its `fcb_core` pin is **exact** (`=0.10.0`). It is a
  measured format's reader; a caret range would let a later release change what
  the published figures mean.
- Recipes that reach both the library and the benchmark — `bench`,
  `convert-all`, `variant-bench`, the fetchers, the renderers,
  `plot-test`, `scripts-test`, `catalog-*` — are in the **root
  `justfile`** and run from the repository root.
- The three per-dataset recipes (`convert-all`, `bench`, `variant-bench`) live in
  ONE file because `benchmark/readbench/tests/strip_extension.rs` extracts all
  three and runs them
  to prove the input-extension convention has not drifted. Do not split them.

## Crate directories vs package names

Directories under `crates/` are short — `core`, `schema`, `cli` — because the
enclosing directory already says `cityparquet-rs`. The **package** names stay
namespaced (`cityparquet`, `cityparquet-schema`, `cityparquet-cli`) because
those are global on crates.io, where `core`, `schema` and `cli` are taken or
reserved. Do not "tidy" the package names to match the directories.

## Build and gates

```sh
just setup                          # every submodule, recursively (~1.2 GB)
just setup-shallow                  # the same at --depth 1
just hooks                          # rustfmt + Prettier on staged files, one-off

cd lib/cityparquet-rs && just check  # the Rust gate
just plot-test                       # benchmark plotting suite   (needs uv)
just scripts-test                    # benchmark script suites    (needs jq and uv)
just mcp-check                       # the MCP server's gate      (needs pnpm)
just citylake-check                  # CityLake's gate            (needs the network)
just check                           # all of the above, from the root

# not part of `just check`:
just py-test                         # the Python bindings        (needs uv)
just usecase-energy-test             # the energy use case        (needs uv)
just usecase-morphology-test         # the morphology use case    (needs uv)
just docs-build                      # the specification site     (needs pnpm)
```

Benchmarks are **not** a gate and are not in CI — multi-hour, corpus-dependent,
and the database family needs rootless podman.

**`just check` needs the submodules checked out.** `mcp-check` runs
`corpus:check`, which rebuilds the MCP server's documentation corpus from
`lib/duckdb-cityjson/docs/FUNCTIONS.md` and `lib/duckdb-3d/docs/FUNCTIONS.md`
to compare it against the committed one — so `just check` (and `just
mcp-check` and `just mcp-corpus` on their own) fail with an ENOENT deep inside
the corpus build on a fresh clone that has not run `just setup` or `just
setup-shallow` first.

**The DuckDB extensions come from the community repository.** The signed
community builds (`INSTALL cityjson FROM community`, `INSTALL three_d FROM
community`) are the default everywhere: cityjson v0.5.0 and three_d v0.3.0
for DuckDB 2.0.0, built from the commits `lib/duckdb-cityjson` and
`lib/duckdb-3d` pin. `citylake-check` and the tool-chain test therefore need
the network. Each consumer takes an explicit path to a local, unsigned build
instead (`CITYLAKE_CITYJSON_EXTENSION`, `CITYJSON_EXTENSION` /
`THREE_D_EXTENSION`, `citybench --duckdb-cityjson-extension`, `energy
--ext-dir`), for testing extension code that is not released yet; a local
build is never picked up implicitly. The database benchmark accepts the
community build only at the pinned release (`benchmark/databases/README.md`).

## Submodules

`lib/duckdb-cityjson` and `lib/duckdb-3d` are independent git repositories with
their own `CLAUDE.md`, tests and CI. They **can** be edited from here — consult
their own instructions as you do, and commit in their own repos, since this one
only records which commit it pins.

What their independence means is a **design** boundary, not an editing one. They
are libraries in their own right: they must not encode knowledge of _how_
`cityparquet-rs` implements its reader and writer — its internal types, its
module layout, its private invariants. What they may depend on is what the
specification states, because that is the contract all three implement. The
whole stack is meant to be used together; the rule keeps them coupled through
the spec rather than through each other's internals.

`lib/cityparquet-rs`, `lib/citygml-rs` and `lib/citylake` are _not_ submodules: they live in this
tree and are edited here.

`cjseq` is a crates.io dependency of `lib/cityparquet-rs` and `lib/citygml-rs`
(each workspace `Cargo.toml`), pinned exactly (`=0.5.0-alpha.1`) in both while
its API is moving; it is not vendored and not a submodule.

## Conventions

- **No attribution lines.** Commit messages and pull request descriptions
  carry no tool attribution: no `Co-Authored-By` trailer, no "Generated by"
  or "Generated with" line, no session link. This holds for every agent and
  for cloud sessions, whose settings do not carry the author's preference.
- Each level keeps an `AGENTS.md` byte-identical to its `CLAUDE.md` — edit one,
  copy it to the other.
- **British English** in prose.
- **Breaking changes are welcome**: there are no users yet. No shims, no
  deprecation paths, no legacy branches — update every call site instead.
- **Document the present, never the past.** No changelog voice in reference
  documentation; history belongs in git.
- Benchmark caveats are part of the artefact. A change that makes a number look
  better by dropping one is a defect.
- **Releases run from GitHub Actions**, which bump the versions: never edit a
  published version by hand (`CONTRIBUTING.md`, "Releasing").
- **Workflow actions are locked.** `.github/workflows/actions.lock` records the
  commit behind every action the workflows use, and the runner executes that
  commit. After adding a workflow or changing a `uses:` line, run `gh
actions-lock` (the `github/gh-actions-lock` extension) and commit the lockfile
  with the workflow: a workflow whose entry is missing or stale does not start.
  Never edit the lockfile by hand.
