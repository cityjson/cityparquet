//! Where a document's bytes come from.
//!
//! A document is read more than once: sniffed, searched for what the up-front
//! pass reads, read for it, then streamed. A [`Source`] opens it from its
//! first byte each time. A path is one; a caller whose bytes are not a file
//! on this machine (an object store, a database's file system, a browser's
//! buffer) implements another.

use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};

use crate::{Error, Result};

/// A CityGML document, or a file one names, that can be opened any number of
/// times.
pub trait Source {
    /// What an error message calls the document, and what tells two
    /// documents apart.
    fn name(&self) -> String;

    /// The document from its first byte.
    fn open(&self) -> std::io::Result<Box<dyn BufRead + Send>>;

    /// The file `location` names relative to this one (an ADE's schema by
    /// its `xsi:schemaLocation`, a schema another includes), or `None` when
    /// there is no such file or this source cannot reach it.
    fn relative(&self, location: &str) -> Option<Box<dyn Source>>;
}

/// [`Source::open`] with the error a reader reports.
pub fn open(source: &dyn Source) -> Result<Box<dyn BufRead + Send>> {
    source
        .open()
        .map_err(|e| Error::io(format!("cannot open {}", source.name()), e))
}

impl Source for Path {
    fn name(&self) -> String {
        self.display().to_string()
    }

    fn open(&self) -> std::io::Result<Box<dyn BufRead + Send>> {
        Ok(Box::new(BufReader::new(File::open(self)?)))
    }

    fn relative(&self, location: &str) -> Option<Box<dyn Source>> {
        let path = self.parent().unwrap_or(Path::new("")).join(location);
        // Two spellings of one file are one source.
        let path = path.canonicalize().unwrap_or(path);
        path.is_file().then(|| Box::new(path) as Box<dyn Source>)
    }
}

impl Source for PathBuf {
    fn name(&self) -> String {
        self.as_path().name()
    }

    fn open(&self) -> std::io::Result<Box<dyn BufRead + Send>> {
        Source::open(self.as_path())
    }

    fn relative(&self, location: &str) -> Option<Box<dyn Source>> {
        self.as_path().relative(location)
    }
}

impl<S: Source + ?Sized> Source for &S {
    fn name(&self) -> String {
        (**self).name()
    }

    fn open(&self) -> std::io::Result<Box<dyn BufRead + Send>> {
        (**self).open()
    }

    fn relative(&self, location: &str) -> Option<Box<dyn Source>> {
        (**self).relative(location)
    }
}

impl Source for Box<dyn Source> {
    fn name(&self) -> String {
        (**self).name()
    }

    fn open(&self) -> std::io::Result<Box<dyn BufRead + Send>> {
        (**self).open()
    }

    fn relative(&self, location: &str) -> Option<Box<dyn Source>> {
        (**self).relative(location)
    }
}
