"""The DuckDB side of the tool-chain test, one operation per process.

    python duck.py write    SOURCE FORMAT PACKAGE    # cityjson|cityjsonseq|fcb|citygml2|citygml3 -> package
    python duck.py export   PACKAGE OUTPUT FORMAT [VERSION]   # package -> cityjson|cityjsonseq|flatcitybuf|citygml
    python duck.py convert  SOURCE FORMAT OUTPUT OUT_FORMAT [VERSION [lossy]]   # a file to a file, no package between
    python duck.py capabilities                      # what this build of the extension can do
    python duck.py rewrite  PACKAGE OUTPUT           # cityparquet_read, then cityparquet_write
    python duck.py validate PACKAGE                  # PRAGMA cityparquet_validate
    python duck.py measure  INPUT KIND OUT.parquet   # duckdb-3d metrics; KIND package|cityjson|cityjsonseq|fcb

run.py starts each one as its own process, so an extension that crashes
takes one step with it, not the whole run. Every operation prints one JSON
object on stdout. Each extension is a local build at the path in
CITYJSON_EXTENSION / THREE_D_EXTENSION when that is set and non-empty, and
the signed community build (INSTALL ... FROM community) otherwise; DuckDB is
the version run.py pins.
"""

from __future__ import annotations

import json
import os
import sys

import duckdb


def connect(three_d: bool = False) -> duckdb.DuckDBPyConnection:
    wanted = {"cityjson": os.environ.get("CITYJSON_EXTENSION")}
    if three_d:
        wanted["three_d"] = os.environ.get("THREE_D_EXTENSION")
    # Only a local build is unsigned.
    unsigned = any(wanted.values())
    c = duckdb.connect(config={"allow_unsigned_extensions": "true"} if unsigned else {})
    for name, path in wanted.items():
        if path:
            c.execute(f"LOAD {lit(path)}")
        else:
            c.execute(f"INSTALL {name} FROM community")
            c.execute(f"LOAD {name}")
    return c


def lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


INSERT = {
    "cityjson": "insert_cityjson",
    "cityjsonseq": "insert_cityjsonseq",
    "fcb": "insert_flatcitybuf",
    "citygml2": "insert_citygml",
    "citygml3": "insert_citygml",
}
READ = {
    "cityjson": "read_cityjson",
    "cityjsonseq": "read_cityjsonseq",
    "fcb": "read_flatcitybuf",
    "citygml2": "read_citygml",
    "citygml3": "read_citygml",
}


def capabilities() -> dict:
    """CityGML is in the extension only where it was built with Rust, and in
    no release before the one that added it."""
    c = connect()
    n = c.execute("SELECT count(*) FROM duckdb_functions() WHERE function_name = 'read_citygml'").fetchone()[0]
    return {"citygml": n > 0}


def _citygml_options(fmt: str, version: str | None, strict: bool = True) -> list[str]:
    """`strict` makes the COPY fail on what the CityGML version cannot hold,
    with the kinds and counts in the error, so that a loss is a step's
    failure. Without it the losses are warnings, which `_warnings` collects."""
    if fmt != "citygml":
        return []
    return [f"VERSION {lit(version or '2.0')}", *(["STRICT true"] if strict else [])]


def _warnings(c) -> list[str]:
    return [r[0] for r in c.execute("SELECT message FROM duckdb_logs WHERE log_level = 'WARNING'").fetchall()]


def convert(source: str, fmt: str, output: str, out_fmt: str, version: str | None = None, lossy: str = "") -> dict:
    """`lossy` (any text) writes CityGML without `strict`: for a document of
    another version than its source, where the two versions do not hold the
    same things and the losses are reported, not refused."""
    c = connect()
    c.execute("CALL enable_logging(level = 'warning')")
    options = [f"FORMAT {out_fmt}", *_citygml_options(out_fmt, version, strict=not lossy)]
    sql = f"COPY (SELECT * FROM {READ[fmt]}({lit(source)})) TO {lit(output)} ({', '.join(options)})"
    c.execute(sql)
    return {"sql": sql, "warnings": _warnings(c)}


def write(source: str, fmt: str, package: str) -> dict:
    c = connect()
    c.execute("CREATE SCHEMA p")
    c.execute("PRAGMA cityparquet_init('p')")
    c.execute(f"PRAGMA {INSERT[fmt]}('p', {lit(source)})")
    rows = c.execute(f"SELECT * FROM cityparquet_write('p', {lit(package)})").fetchall()
    return {"files": [[str(x) for x in r] for r in rows]}


def _tables(c, schema: str) -> dict[str, list[str]]:
    rows = c.execute(f"SELECT table_name, role FROM {schema}.__cityparquet ORDER BY 1").fetchall()
    out: dict[str, list[str]] = {}
    for name, role in rows:
        out.setdefault(role, []).append(name)
    return out


def _union(c, objects: list[str]) -> str:
    """Every object table as one relation. A geometry column is GEOMETRY in a
    table whose geometry there is GeoParquet-legal and BLOB in one whose is
    not (spec 05-metadata), and DuckDB cannot unify the two, so a column whose
    types differ across tables is read as WKB BLOB in each."""
    types: dict[str, set[str]] = {}
    cols: dict[str, dict[str, str]] = {}
    for t in objects:
        cols[t] = {n: ty for n, ty, *_ in c.execute(f"DESCRIBE p.{t}").fetchall()}
        for n, ty in cols[t].items():
            types.setdefault(n, set()).add(ty)
    parts = []
    for t in objects:
        mixed = [n for n, ty in cols[t].items() if len(types[n]) > 1 and ty.startswith("GEOMETRY")]
        repl = f" REPLACE ({', '.join(f'ST_AsWKB({n}) AS {n}' for n in mixed)})" if mixed else ""
        parts.append(f"SELECT *{repl} FROM p.{t}")
    return " UNION ALL BY NAME ".join(parts)


def export(package: str, output: str, fmt: str, version: str | None = None) -> dict:
    c = connect()
    c.execute(f"PRAGMA cityparquet_read({lit(package)}, 'p')")
    roles = _tables(c, "p")
    objects = roles.get("object", [])
    if not objects:
        raise RuntimeError("the package has no object table")
    relation = _union(c, objects)
    # The package's own metadata: CRS and Extension declarations from the
    # object tables' `city` footers. The footer's CRS is PROJJSON and CityJSON
    # states an OGC URL, so the URL is built from the PROJJSON `id`, as the
    # cityparquet-write skill says to state it. A package that states no CRS,
    # or one with no `id`, gets none.
    crs = c.execute(
        "SELECT max(cityparquet_city_field(city, 'crs')) FROM p.__cityparquet WHERE role = 'object'"
    ).fetchone()[0]
    url = None
    if crs is not None:
        ident = (json.loads(crs) if isinstance(crs, str) else crs).get("id") or {}
        if ident.get("authority") and ident.get("code") is not None:
            url = f"https://www.opengis.net/def/crs/{ident['authority']}/0/{ident['code']}"
    meta = (
        (f"SELECT ''{url}'' AS crs, " if url else "SELECT ")
        + "max(cityparquet_city_field(city, ''extensions'')) AS extensions "
        "FROM p.__cityparquet WHERE role = ''object''"
    )
    # CityGML from a package is written without `strict`: a package holds a
    # group's members inside the group's feature, and CityGML 3.0 writes them as
    # objects of their own, which the writer reports beside real losses. The
    # report goes with the step, and the round trip judges the content.
    c.execute("CALL enable_logging(level = 'warning')")
    options = [f"FORMAT {fmt}", *_citygml_options(fmt, version, strict=False), f"metadata_query '{meta}'"]
    sidecars = set(roles.get("sidecar", [])) | {
        t for r, ts in roles.items() if r not in ("object",) for t in ts
    }
    if "materials" in sidecars:
        options.append("materials_query 'SELECT * FROM p.materials'")
    if "textures" in sidecars:
        options.append("textures_query 'SELECT * FROM p.textures'")
    if "implicit_geometries" in sidecars and fmt != "flatcitybuf":
        options.append("implicit_geometries_query 'SELECT * FROM p.implicit_geometries'")
    sql = f"COPY ({relation}) TO {lit(output)} ({', '.join(options)})"
    c.execute(sql)
    return {"tables": roles, "sql": sql, "warnings": _warnings(c)}


def rewrite(package: str, output: str) -> dict:
    c = connect()
    c.execute(f"PRAGMA cityparquet_read({lit(package)}, 'p')")
    rows = c.execute(f"SELECT * FROM cityparquet_write('p', {lit(output)})").fetchall()
    return {"files": [[str(x) for x in r] for r in rows]}


def validate(package: str) -> dict:
    c = connect()
    c.execute(f"PRAGMA cityparquet_read({lit(package)}, 'p')")
    c.execute("PRAGMA cityparquet_validate('p')")
    rows = c.execute("SELECT * FROM cityparquet_validation").fetchall()
    cols = [d[0] for d in c.description]
    findings = [dict(zip(cols, [str(x) for x in r])) for r in rows]
    errors = [f for f in findings if f.get("severity") == "error"]
    return {"findings": findings[:50], "errors": len(errors), "total": len(findings)}


def measure(src: str, kind: str, out: str) -> dict:
    """duckdb-3d over every geometry column: parsed as a solid, valid, volume,
    surface area, faces, shells and footprint area, one row per (object,
    column). The same SQL runs over a package and over the extension's own
    read of the source, so the three can be joined row for row."""
    c = connect(three_d=True)
    if kind == "package":
        c.execute(f"PRAGMA cityparquet_read({lit(src)}, 'p')")
        tables = [f"p.{t}" for t in _tables(c, "p").get("object", [])]
    else:
        c.execute(f"CREATE TABLE src AS SELECT * FROM {READ[kind]}({lit(src)})")
        tables = ["src"]
    parts = []
    for t in tables:
        cols = [r[0] for r in c.execute(f"DESCRIBE {t}").fetchall()]
        for col in cols:
            if not col.startswith("geometry_lod"):
                continue
            props = col.replace("geometry_", "geometry_properties_", 1)
            arg = f"{col}, {props}" if props in cols else col
            parts.append(
                f"SELECT id, '{col}' AS col, ST_3DTryFromWKB({arg}) AS s FROM {t} WHERE {col} IS NOT NULL"
            )
    if not parts:
        c.execute("CREATE TABLE m (id VARCHAR, col VARCHAR)")
    else:
        c.execute(
            "CREATE TABLE m AS WITH g AS (" + " UNION ALL ".join(parts) + "), "
            "r AS (SELECT id, col, s, CASE WHEN s IS NOT NULL THEN ST_3DValidationReport(s) END AS v FROM g) "
            "SELECT id, col, s IS NOT NULL AS parsed, v.is_valid AS valid, v.face_count AS faces, "
            "v.shell_count AS shells, v.solid_count AS solids, v.degenerate_face_count AS degenerate, "
            "CASE WHEN v.is_valid THEN ST_3DVolume(s) END AS volume, "
            "CASE WHEN v.degenerate_face_count = 0 THEN ST_3DSurfaceArea(s) END AS area, "
            "CASE WHEN s IS NOT NULL THEN ST_3DFootprintArea(s) END AS footprint FROM r"
        )
    c.execute(f"COPY m TO {lit(out)} (FORMAT parquet)")
    n, parsed, valid = c.execute("SELECT count(*), count(*) FILTER (WHERE parsed), count(*) FILTER (WHERE valid) FROM m").fetchone()
    return {"rows": n, "parsed": parsed, "valid": valid}


def main() -> int:
    op, *args = sys.argv[1:]
    try:
        ops = {
            "write": write,
            "export": export,
            "convert": convert,
            "capabilities": capabilities,
            "rewrite": rewrite,
            "validate": validate,
            "measure": measure,
        }
        res = ops[op](*args)
        print(json.dumps({"ok": True, **res}, default=str))
        return 0
    except Exception as e:  # noqa: BLE001 -- the error is the result
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
