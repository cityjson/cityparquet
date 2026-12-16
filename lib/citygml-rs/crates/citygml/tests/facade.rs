//! The facade reads and writes whichever CityGML version a document is,
//! with what the version's own crate reads and writes.

use std::path::PathBuf;

use citygml::{FeatureReader, Version, Writer, WriterOptions, header, open, sniff, sniff_from};
use cjseq::CityJSONFeature;

fn data(krate: &str, name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join(krate)
        .join("tests/data")
        .join(name)
}

fn features(reader: impl Iterator<Item = citygml::Result<CityJSONFeature>>) -> Vec<String> {
    reader
        .map(|f| serde_json::to_string(&f.unwrap()).unwrap())
        .collect()
}

#[test]
fn a_document_is_read_by_the_reader_of_its_version() {
    for (krate, version) in [("citygml2", Version::V2_0), ("citygml3", Version::V3_0)] {
        let path = data(krate, "b1_lod2_cs_w_sem.gml");
        assert_eq!(sniff(&path), Some(version.clone()));
        let header = header(&path).unwrap();

        let ours = features(FeatureReader::open(&path, &header.transform).unwrap());
        let theirs = match version {
            Version::V2_0 => features(
                citygml2::FeatureReader::open(&path)
                    .unwrap()
                    .features(header.transform.clone()),
            ),
            _ => features(
                citygml3::FeatureReader::open(&path)
                    .unwrap()
                    .features(header.transform.clone()),
            ),
        };
        assert!(!ours.is_empty());
        assert_eq!(ours, theirs, "{krate}");
    }
}

#[test]
fn open_reads_the_header_and_features_header_and_open_read_apart() {
    // The PLATEAU building file has an ADE and a CityModel-level pass to make.
    let path = data("citygml2", "plateau/udx/bldg/53394519_bldg_6697_op.gml");
    let (together, reader) = open(&path).unwrap();
    let apart = header(&path).unwrap();
    assert_eq!(
        serde_json::to_string(&together).unwrap(),
        serde_json::to_string(&apart).unwrap()
    );
    assert_eq!(
        features(reader),
        features(FeatureReader::open(&path, &apart.transform).unwrap())
    );
}

#[test]
fn a_plateau_header_quantises_degrees_at_a_nano_degree_and_metres_at_a_millimetre() {
    // EPSG:6697 is latitude and longitude in degrees over a height in metres.
    for (krate, name) in [
        ("citygml2", "plateau/udx/bldg/53394519_bldg_6697_op.gml"),
        ("citygml3", "plateau/53394519_bldg_6697_op.gml"),
    ] {
        let header = header(&data(krate, name)).unwrap();
        assert_eq!(header.transform.scale, [1e-9, 1e-9, 1e-3], "{krate}");
        let metadata = header.metadata.unwrap();
        assert_eq!(
            metadata.reference_system.unwrap().to_url(),
            "https://www.opengis.net/def/crs/EPSG/0/6697"
        );
    }
}

#[test]
fn a_projected_header_quantises_every_axis_at_a_millimetre() {
    let header = header(&data("citygml2", "b1_lod2_cs_w_sem.gml")).unwrap();
    assert_eq!(header.transform.scale, [1e-3; 3]);
}

#[test]
fn a_writer_writes_the_version_it_is_given() {
    let path = data("citygml2", "b1_lod2_cs_w_sem.gml");
    let header = header(&path).unwrap();
    for version in [Version::V2_0, Version::V3_0] {
        let mut writer =
            Writer::new(&version, Vec::new(), &header, WriterOptions::default()).unwrap();
        for feature in FeatureReader::open(&path, &header.transform).unwrap() {
            writer.write_feature(&feature.unwrap()).unwrap();
        }
        let (out, report) = writer.finish().unwrap();
        assert!(report.objects > 0);
        assert_eq!(sniff_from(out.as_slice()), Some(version));
    }
}

#[test]
fn a_version_without_a_writer_is_refused() {
    let header = header(&data("citygml2", "b1_lod2_cs_w_sem.gml")).unwrap();
    let version = Version::Other("1.0".into());
    let refused = Writer::new(&version, Vec::new(), &header, WriterOptions::default());
    assert!(refused.is_err());
}

#[test]
fn text_before_the_root_is_not_a_citygml_document() {
    // The head of a document published as the repr of a Python bytes object,
    // `b'<?xml …'`: no XML parser reads it.
    let path = data("citygml3", "ingolstadt_python_bytes_head.gml");
    assert_eq!(sniff(&path), None);
}

/// Counts the bytes a reader hands out.
struct Counted<R> {
    inner: R,
    read: std::rc::Rc<std::cell::Cell<usize>>,
}

impl<R: std::io::Read> std::io::Read for Counted<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let n = self.inner.read(buf)?;
        self.read.set(self.read.get() + n);
        Ok(n)
    }
}

#[test]
fn a_file_that_does_not_start_with_a_tag_is_refused_without_reading_it() {
    // A CityJSONSeq file holds no `<`, so an XML parser asked for its first
    // event would buffer the whole file as one text node before refusing it.
    let path = data("citygml2", "3dbag/delft_100.city.jsonl");
    let size = std::fs::metadata(&path).unwrap().len() as usize;
    let read = std::rc::Rc::new(std::cell::Cell::new(0));
    let input = std::io::BufReader::new(Counted {
        inner: std::fs::File::open(&path).unwrap(),
        read: read.clone(),
    });
    assert_eq!(sniff_from(input), None);
    assert!(
        read.get() <= 64 * 1024 && read.get() < size,
        "read {} of {size} bytes",
        read.get()
    );
}

/// A document held in memory, as a caller without a file system holds it,
/// that reaches the files beside it by name. It counts how often it is
/// opened.
struct InMemory {
    path: PathBuf,
    bytes: std::sync::Arc<Vec<u8>>,
    opened: std::sync::Arc<std::sync::atomic::AtomicUsize>,
}

impl InMemory {
    fn read(path: PathBuf) -> Self {
        let bytes = std::sync::Arc::new(std::fs::read(&path).unwrap());
        Self {
            path,
            bytes,
            opened: Default::default(),
        }
    }
}

impl citygml::Source for InMemory {
    fn name(&self) -> String {
        format!("memory:{}", self.path.display())
    }

    fn open(&self) -> std::io::Result<Box<dyn std::io::BufRead + Send>> {
        self.opened
            .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        Ok(Box::new(std::io::Cursor::new(self.bytes.to_vec())))
    }

    fn relative(&self, location: &str) -> Option<Box<dyn citygml::Source>> {
        let path = self.path.parent()?.join(location).canonicalize().ok()?;
        path.is_file()
            .then(|| Box::new(InMemory::read(path)) as Box<dyn citygml::Source>)
    }
}

#[test]
fn a_source_that_is_not_a_path_reads_what_the_path_reads() {
    // Between them: a CityModel-level appearance, an ADE whose schema the
    // document names by a relative path, groups and both versions.
    for (krate, name) in [
        ("citygml2", "b1_lod2_cs_w_sem.gml"),
        ("citygml2", "building_citymodel_appearance.gml"),
        ("citygml2", "plateau/udx/bldg/53394519_bldg_6697_op.gml"),
        ("citygml2", "railway_trees_fragment.gml"),
        ("citygml3", "b1_lod2_cs_w_sem.gml"),
        ("citygml3", "plateau/53394519_bldg_6697_op.gml"),
        ("citygml3", "railway_trees_fragment.gml"),
    ] {
        let path = data(krate, name);
        let memory = InMemory::read(path.clone());
        assert_eq!(sniff(&memory), sniff(&path), "{krate}/{name}");

        let (header_of_path, features_of_path) = open(&path).unwrap();
        let (header_of_memory, features_of_memory) = open(&memory).unwrap();
        assert_eq!(
            serde_json::to_string(&header_of_memory).unwrap(),
            serde_json::to_string(&header_of_path).unwrap(),
            "{krate}/{name}"
        );
        let expected = features(features_of_path);
        assert!(!expected.is_empty());
        assert_eq!(features(features_of_memory), expected, "{krate}/{name}");
    }
}

#[test]
fn an_ade_schema_is_read_through_the_source() {
    // The same document with and without the files beside it: the schema
    // decides how the ADE's values are typed, so the features differ.
    struct Alone(InMemory);
    impl citygml::Source for Alone {
        fn name(&self) -> String {
            self.0.name()
        }
        fn open(&self) -> std::io::Result<Box<dyn std::io::BufRead + Send>> {
            self.0.open()
        }
        fn relative(&self, _: &str) -> Option<Box<dyn citygml::Source>> {
            None
        }
    }
    let path = data("citygml2", "plateau/udx/bldg/53394519_bldg_6697_op.gml");
    let (_, with_schema) = open(&InMemory::read(path.clone())).unwrap();
    let (_, alone) = open(&Alone(InMemory::read(path))).unwrap();
    assert_ne!(features(with_schema), features(alone));
}
