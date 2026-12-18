# citygml-rs

**CityGML readers and writers in Rust**, shared by `cityparquet-rs` and (in time) FlatCityBuf.
A Cargo workspace of its own inside the CityParquet monorepo; it may move to a
repository of its own later, so nothing here may depend on `cityparquet-rs`.

## Crates

| Directory         | Package          | What                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ----------------- | ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `crates/core`     | `citygml-core`   | Version-neutral: `GmlObject` and what it holds, GML 3.1/3.2 geometry and xlink assembly (`gml`), what both readers share (`reader`: the up-front document pass, the feature stream, appearance, implicit geometries), what both writers share (`write`: the document engine, GML geometry, xAL addresses), the CityGML-to-CityJSON class vocabulary, version sniffing, the CRS an `srsName` names and its axes' quantisation steps (`crs`), quick-xml helpers, what an ADE's XML Schema says about its elements (`xsd`), and the conversions out and in (`convert`), the CityJSON header among them |
| `crates/citygml2` | `citygml2`       | CityGML 2.0: the reader walks the XML and fills a `GmlObject` per top-level city object; the writer writes them back, each property where the version's content model puts it                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `crates/citygml3` | `citygml3`       | CityGML 3.0, with the same API                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `crates/citygml`  | `citygml-rs`     | The library `citygml` (that package name is taken on crates.io, so a dependant writes `citygml = { package = "citygml-rs", … }`): CityGML 2.0 or 3.0 to and from CityJSON, whichever version a document is: sniffs it, builds its header, streams its features with the version's reader, and writes with the writer of a version it is given. What another tool depends on                                                                                                                                                                                                                         |
| `crates/citydb`   | `citygml-citydb` | A 3DCityDB v5 database read as the same model: the `feature` and `property` tables, `geometry_data` and the appearance tables, through the CityGML 3.0 vocabulary, and the CityJSON header of the database. Its tests need a database (`tests/setup-db.sh`)                                                                                                                                                                                                                                                                                                                                         |

`test-support/oracle.rs` is what both readers' oracle tests share, and
`test-support/canonical.rs` what both writers' tests share, included by path.

## Design rules

- **`GmlObject` names no target format.** It holds no cjseq type. Conversions
  out are `convert::FromGml` implementations; cjseq's is behind the `cjseq`
  feature (on by default). Another intermediate model is another `FromGml`.
- **`citygml-core` knows no CityGML version.** Namespace URIs, element names
  and content models belong to the per-version crates.
- **No XSD code generation, no per-class structs.** What a version's schema
  says is data: tables of class names and modules, read by one walker.
- **A reader opens no file itself.** It reads a `Source` (`core/src/source.rs`),
  which a path is, so that a caller without a file system (a database's, a
  browser's) reads the same way.
- **One object subtree in memory at a time.** The readers stream; a document's
  size must not bound what can be read.
- **The conversion is deterministic.** Vertices, materials and textures are
  pushed in a fixed depth-first order, so the same document always yields the
  same bytes.

## Commands

```sh
just check   # clippy (default and no-default features) + tests + fmt --check
just test
just fmt
```

With `CITYGML_TOOLS` naming a `citygml-tools` executable, the writer tests
also validate every document they write against the CityGML schemas and its
ADEs' (`CITYGML_TOOLS=/path/to/citygml-tools just test`).

`cityparquet-rs` path-depends on these crates, so its own `just check` and
its CityGML tests also exercise them.

## Conventions

- `crates/core/src/crs/steps.rs` is **generated**, from `cityparquet-schema`'s
  EPSG table, by `lib/cityparquet-rs/crates/core/tests/citygml_crs_steps.rs`,
  which also fails when the two disagree. Never edit it by hand.
- `cjseq` is pinned to the **same exact version** as `lib/cityparquet-rs/Cargo.toml`;
  bump both together, or the two workspaces build two copies.
- Tests read real CityGML files committed under each crate's `tests/data`, no
  larger than about 100 MB each; never inline hand-written XML.
- **British English** in prose. **Document the present, never the past.**
- `AGENTS.md` is byte-identical to this file — edit one, copy it to the other.
