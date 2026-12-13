//! A CityGML file may declare its CRS only inside city objects.
//!
//! Some exports never put `srsName` on the `CityModel` or on an envelope ahead
//! of the first `cityObjectMember`: each object's own `gml:boundedBy` carries
//! it instead. The header scan reads on past the preamble for that `srsName`,
//! and for nothing else: one object's corners are not the dataset's extent.
//!
//! The documents here are the SIG3D LoD4 building (`lod4_building_v2.gml`)
//! with its dataset envelope moved into its two city objects, so every byte is
//! that file's own and only the envelope's position differs.

use std::path::{Path, PathBuf};

use cityparquet::citygml::parse_header;

const SRS_NAME: &str = r#" srsName="urn:ogc:def:crs,crs:EPSG::25832,crs:EPSG::5783""#;

fn fixture() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/lod4_building_v2.gml")
}

/// The reference system the fixture yields as published, with its `srsName`
/// in the preamble. Moving the declaration must not change it.
fn published_reference_system() -> serde_json::Value {
    let header = parse_header(&fixture()).expect("header must parse");
    let rs = header
        .metadata
        .and_then(|m| m.reference_system)
        .expect("the fixture declares a CRS");
    serde_json::to_value(&rs).unwrap()
}

/// The fixture with its preamble `gml:boundedBy` cut out and pasted into each
/// city object, after the object's `gml:name`.
fn envelope_on_each_object() -> String {
    let text = std::fs::read_to_string(fixture()).expect("fixture must exist; run `just fixtures`");

    let first_member = text
        .find("<cityObjectMember>")
        .expect("the fixture has city objects");
    let start = text[..first_member]
        .find("<gml:boundedBy>")
        .expect("the fixture declares a dataset envelope in its preamble");
    let end = start
        + text[start..first_member]
            .find("</gml:boundedBy>")
            .expect("the envelope closes in the preamble")
        + "</gml:boundedBy>".len();
    let envelope = &text[start..end];
    assert!(envelope.contains(SRS_NAME) && envelope.contains("lowerCorner"));

    let mut out = String::with_capacity(text.len() + envelope.len());
    out.push_str(&text[..start]);
    let mut rest = &text[end..];
    let mut objects = 0;
    while let Some(member) = rest.find("<cityObjectMember>") {
        let name_end = member
            + rest[member..]
                .find("</gml:name>")
                .expect("each city object has a gml:name")
            + "</gml:name>".len();
        out.push_str(&rest[..name_end]);
        out.push_str(envelope);
        rest = &rest[name_end..];
        objects += 1;
    }
    out.push_str(rest);
    assert_eq!(objects, 2, "the fixture holds a building and a relief");
    assert!(
        !out[..out.find("<cityObjectMember>").unwrap()].contains("srsName"),
        "nothing ahead of the first city object may declare a CRS"
    );
    out
}

fn write(text: &str) -> (tempfile::TempDir, PathBuf) {
    let tmp = tempfile::tempdir().unwrap();
    let path = tmp.path().join("per_object_srs_name.gml");
    std::fs::write(&path, text).unwrap();
    (tmp, path)
}

#[test]
fn srs_name_is_found_when_declared_only_inside_city_objects() {
    let (_tmp, path) = write(&envelope_on_each_object());
    let header = parse_header(&path).expect("header must parse");
    let metadata = header
        .metadata
        .expect("a file declaring a CRS must produce metadata");
    let rs = metadata
        .reference_system
        .expect("srsName inside a city object must still yield a reference system");
    assert_eq!(
        serde_json::to_value(&rs).unwrap(),
        published_reference_system()
    );
}

#[test]
fn a_per_object_envelope_does_not_become_the_dataset_extent() {
    // The fallback must collect ONLY srsName. A per-object `gml:boundedBy`
    // adopted as the dataset envelope would set geographical_extent to one
    // object's extent and skew the quantisation origin.
    //
    // NOTE: this test alone does NOT exercise the guard. The first `srsName`
    // sits on the very `gml:Envelope` whose `lowerCorner` follows it, so the
    // fallback finds its CRS and stops before any corner is read. The case
    // that does exercise it is below.
    let (_tmp, path) = write(&envelope_on_each_object());
    let header = parse_header(&path).expect("header must parse");
    assert_eq!(
        header.transform.translate,
        [0.0, 0.0, 0.0],
        "no preamble envelope means a zero translate, not a per-object corner"
    );
    let extent = header.metadata.and_then(|m| m.geographical_extent);
    assert!(
        extent.is_none(),
        "a per-object envelope must not become the dataset extent, got {extent:?}"
    );
}

/// The shape the guard is for: the first object's envelope carries corners but
/// NO `srsName`, so the fallback runs on past them to the next object's
/// declaration. Without the `past_preamble` guard those corners become the
/// dataset envelope and the quantisation origin.
#[test]
fn corners_seen_while_hunting_for_a_late_srs_name_are_ignored() {
    let text = envelope_on_each_object();
    let first = text
        .find(SRS_NAME)
        .expect("the first object's envelope declares the CRS");
    let mut late = text.clone();
    late.replace_range(first..first + SRS_NAME.len(), "");
    assert_eq!(
        late.matches(SRS_NAME).count(),
        1,
        "only the second object still declares the CRS"
    );
    assert!(
        late.find("lowerCorner").unwrap() < late.find(SRS_NAME).unwrap(),
        "the first object's corners must come before the remaining srsName"
    );

    let (_tmp, path) = write(&late);
    let header = parse_header(&path).expect("header must parse");
    let metadata = header
        .metadata
        .expect("a later object still declares the CRS");
    let rs = serde_json::to_value(
        metadata
            .reference_system
            .expect("srsName must still be found"),
    )
    .unwrap();
    assert_eq!(
        rs,
        published_reference_system(),
        "the CRS must come from the next object that declares one"
    );
    assert_eq!(
        header.transform.translate,
        [0.0, 0.0, 0.0],
        "a per-object corner must not become the quantisation origin"
    );
    assert!(
        metadata.geographical_extent.is_none(),
        "a per-object envelope must not become the dataset extent, got {:?}",
        metadata.geographical_extent
    );
}
