//! The text formats, FlatCityBuf and CityParquet return the same thing under the return
//! rule (READ_BENCHMARK.md, "The six scenarios"): the same identifier set
//! for the spatial windows and the attribute filter, the same comparable
//! totals for read all and the identifier lookups, and the same
//! highest-LoD geometry for the windows.
//!
//! Runs the real coordinator over `cityjson`, `cityjsonseq`, `flatcitybuf`
//! (built with `fcb ser -A`, which must be on PATH) and `cityparquet` on
//! real data: `delft.city.jsonl` and the 40-feature Tokyo
//! cut (latitude-first, so the extents cross the axis swap). The
//! coordinator's consistency check exits non-zero on any disagreement, and
//! every part must be reported by all four formats, never skipped.
//! CityGML is not covered here: its artefact is synthesised by
//! citygml-tools, which the test suite does not run.

use std::path::{Path, PathBuf};
use std::process::Command;

use cityparquet::cjseq::{CityJSON, CityJSONFeature, cjseq_to_cj};
use cityparquet::package::{ConvertOptions, convert};

fn lib_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../lib/cityparquet-rs/tests/fixtures")
        .join(name)
}

fn local_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures")
        .join(name)
}

/// Prepares the three artefacts the way `readbench_prepare.sh` does for a
/// `.city.jsonl` input: the Seq copied, the document collected by `cjseq`,
/// the package converted without LoD 0 synthesis.
fn prepare(input: &Path, base: &str, prepared: &Path) {
    std::fs::copy(input, prepared.join(format!("{base}.city.jsonl"))).unwrap();
    let text = std::fs::read_to_string(input).unwrap();
    let mut lines = text.lines().filter(|l| !l.trim().is_empty());
    let header = lines.next().unwrap().parse::<CityJSON>().unwrap();
    let features: Vec<CityJSONFeature> = lines
        .map(|line| line.parse::<CityJSONFeature>().unwrap())
        .collect();
    let doc = cjseq_to_cj(header, features).unwrap();
    std::fs::write(
        prepared.join(format!("{base}.city.json")),
        serde_json::to_string(&doc).unwrap(),
    )
    .unwrap();
    let opts = ConvertOptions::new(
        input.to_path_buf(),
        prepared.join(format!("{base}.parquet")),
    );
    assert!(!opts.generate_lod0);
    convert(&opts).unwrap();
    // FlatCityBuf exactly as `readbench_prepare.sh` builds it: `fcb ser -A`.
    let fcb = Command::new("fcb")
        .arg("ser")
        .arg(input)
        .arg(prepared.join(format!("{base}.fcb")))
        .arg("-A")
        .output()
        .expect("the `fcb` CLI must be on PATH for the agreement test");
    assert!(
        fcb.status.success(),
        "fcb ser failed for {base}:\n{}",
        String::from_utf8_lossy(&fcb.stderr)
    );
}

fn assert_agreement(input: &Path, base: &str) {
    let prepared = tempfile::tempdir().unwrap();
    prepare(input, base, prepared.path());
    let out_csv = prepared.path().join("out.csv");
    let output = Command::new(env!("CARGO_BIN_EXE_cityparquet-readbench"))
        .arg("run")
        .args([
            "--input",
            input.to_str().unwrap(),
            "--prepared-dir",
            prepared.path().to_str().unwrap(),
            "--out",
            out_csv.to_str().unwrap(),
            "--repeat",
            "1",
            "--scenarios",
            "full-read,bbox,attr-filter,id-lookup",
            "--formats",
            "cityjson,cityjsonseq,flatcitybuf,cityparquet",
        ])
        .output()
        .unwrap();
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        output.status.success(),
        "{base}: the coordinator rejected the returned results:\n{stderr}"
    );
    assert!(
        !stderr.contains("not compared for"),
        "{base}: a format did not report a returned part:\n{stderr}"
    );
}

#[test]
fn delft_returns_the_same_ids_totals_and_geometry_in_every_format() {
    assert_agreement(&lib_fixture("delft.city.jsonl"), "delft");
}

#[test]
fn tokyo_returns_the_same_ids_totals_and_geometry_in_every_format() {
    assert_agreement(
        &local_fixture("tokyo_chiyoda_40.city.jsonl"),
        "tokyo_chiyoda_40",
    );
}

/// 3DBAG's hand-picked predicate is `b3_dak_type == "multiple horizontal"`,
/// a value with a space in it. `delft.city.jsonl` IS 3DBAG data, so under a
/// 3DBAG slice's name the coordinator resolves that predicate against it,
/// and the value travels the whole way: as one `--attr-eq` argument to each
/// child, into the `notes` tag of every row, and into the sidecar. All four
/// formats must return the same 202 CityObjects (counted independently with
/// DuckDB over the converted package), FlatCityBuf from its attribute index.
#[test]
fn a_hand_picked_value_with_a_space_reaches_every_format_whole() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("3dbag_n1000.city.jsonl");
    std::fs::copy(lib_fixture("delft.city.jsonl"), &input).unwrap();
    let prepared = dir.path().join("prepared");
    std::fs::create_dir(&prepared).unwrap();
    prepare(&input, "3dbag_n1000", &prepared);

    let out_csv = dir.path().join("out.csv");
    let output = Command::new(env!("CARGO_BIN_EXE_cityparquet-readbench"))
        .arg("run")
        .args([
            "--input",
            input.to_str().unwrap(),
            "--prepared-dir",
            prepared.to_str().unwrap(),
            "--out",
            out_csv.to_str().unwrap(),
            "--repeat",
            "1",
            "--scenarios",
            "attr-filter",
            "--formats",
            "cityjson,cityjsonseq,flatcitybuf,cityparquet",
        ])
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "the coordinator failed:\n{}",
        String::from_utf8_lossy(&output.stderr)
    );

    let csv = std::fs::read_to_string(&out_csv).unwrap();
    let mut lines = csv.lines();
    let header: Vec<&str> = lines.next().unwrap().split(',').collect();
    let column = |name: &str| header.iter().position(|c| *c == name).unwrap();
    let rows: Vec<Vec<&str>> = lines.map(|line| line.split(',').collect()).collect();
    assert_eq!(rows.len(), 4, "one attr-filter row per format:\n{csv}");
    for row in &rows {
        let format = row[column("format")];
        assert_eq!(
            row.len(),
            header.len(),
            "{format}: the row must keep the header's field count:\n{csv}"
        );
        assert_eq!(
            row[column("result_count")],
            "202",
            "{format}: `b3_dak_type == \"multiple horizontal\"` matches 202 objects"
        );
        // The tag is the row's first `;`-separated slot, exactly, and
        // FlatCityBuf answered from its index rather than by a full walk.
        assert_eq!(
            row[column("notes")],
            "attr=b3_dak_type=multiple horizontal",
            "{format}: the notes tag must carry the value whole and nothing else"
        );
    }

    let sidecar: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(dir.path().join("out.csv.params.json")).unwrap(),
    )
    .unwrap();
    let attr_filter = &sidecar["attr_filter"];
    assert_eq!(attr_filter["column"], "b3_dak_type");
    assert_eq!(attr_filter["pred"]["eq"], "multiple horizontal");
    assert_eq!(attr_filter["matched"], 202);
    assert_eq!(attr_filter["hand_picked"], true);
}
