"""Python bindings for CityParquet: convert, export and validate packages."""

from _typeshed import StrPath

__all__ = ["CityParquetError", "convert", "export", "validate"]

class CityParquetError(Exception):
    """An error from the CityParquet library, with its own message."""

def convert(
    inputs: list[StrPath],
    output: StrPath,
    *,
    overwrite: bool = False,
    row_group_size: int | None = None,
    datetime: str | None = None,
) -> None:
    """Converts `inputs` (CityJSON, CityJSONSeq or CityGML 2.0 and 3.0 files,
    directories or globs) into one package at `output`, as `cityparquet
    convert` does: several inputs are merged first. `row_group_size` and
    `datetime` are its `--row-group-size` and `--datetime`."""

def export(package: StrPath, output: StrPath) -> None:
    """Writes the package at `package` to `output`: CityJSONSeq for
    `.city.jsonl`, CityJSON for `.city.json`, CityGML 2.0 for `.gml`, as
    `cityparquet export` does."""

def validate(package: StrPath) -> list[str]:
    """The package's violations of the specification, each as
    `cityparquet validate` prints it; empty when the package conforms."""
