#!/usr/bin/env python3
"""Select and orchestrate the CityParquet benchmark suite.

The repository contains code and the dataset manifest. Prepared inputs, raw
results, and rendered output belong beneath the operator-owned data root.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_bucket  # noqa: E402

PREPARE_SCRIPT = REPO / "benchmark" / "scripts" / "readbench_prepare.sh"
# Which hosted manifest the prepared directory's artefacts came from, or
# "local" (benchmark/README.md, "The hosted corpus").
CORPUS_ORIGIN = ".corpus-origin.json"
# Every artefact the format and size families read; the bloom and database
# families need only the CityJSONSeq stream and the CityParquet package.
FULL_ARTEFACTS = ("citygml", "cityjson", "cityjsonseq", "flatcitybuf", "cityparquet")
STREAM_ARTEFACTS = ("cityjsonseq", "cityparquet")
# What `--no-cache` downloads; the rest it builds with the current code.
SOURCE_ARTEFACTS = ("cityjson", "citygml")
MANIFEST = REPO / "benchmark" / "manifest.toml"
FAMILIES = ("sizes", "formats", "bloom", "databases", "network")

# A run profile fixes which datasets are measured, how many repetitions and
# where the results go, so that a test run can never overwrite the paper's
# evidence:
#   full   the corpus and the 3DBAG slice, 25 read repetitions, results in each
#          family's own directory; the database family measures the slice;
#   quick  the same datasets as `full` at 7 repetitions, results under
#          `<family>/quick/`; a complete run in about a third of the time,
#          never the paper's evidence;
#   short  the corpus without the slice, the same repetitions, results under
#          `<family>/short/`; for iterating on the harness in an hour instead
#          of a day;
#   smoke  Vienna alone (the manifest's `small_database_dataset`), 1
#          repetition, `<family>/smoke/`; a pipeline check,
#          never a measurement.
# No profile selects the national dataset (the whole of 3DBAG): `--national`
# adds it to a profile's selection and `--datasets 3dbag-national` names it.
# Under `short` and `smoke` the database family measures the manifest's
# `small_database_dataset` (Vienna) in the slice's place. The bloom family
# measures the slice alone, so it runs under `full` and `quick` only.
PROFILES = ("full", "quick", "short", "smoke")
# The dataset roles that are format and size inputs.
INPUT_ROLES = frozenset({"corpus", "slice", "national"})
# The roles whose artefacts are always built on this host from the published
# source and never hosted in the corpus bucket: the national dataset's three
# artefacts are about 150 GB.
LOCAL_ONLY_ROLES = frozenset({"national"})
# The families that measure a local-only dataset. The network family would
# transfer its 66 GB stream once per sample, the bloom family measures the
# slice, and the database family would ingest it into three systems.
LOCAL_ONLY_FAMILIES = frozenset({"sizes", "formats"})
# The read recipes' shared-host isolation (benchmark/README.md, "Running on
# a shared host"): NUMA node, children's memory ceiling, load gate.
DEFAULT_ISOLATION = {"numa_node": os.environ.get("BENCH_NUMA_NODE", "auto"), "memory_max": None, "max_load": "auto", "max_load_wait_s": 600}


def slice_dataset(manifest: dict) -> str:
    """The manifest key of the 3DBAG slice."""
    return manifest["suite"]["slice_dataset"]


def national_dataset(manifest: dict) -> str | None:
    """The manifest key of the national dataset (the whole of 3DBAG), if any."""
    return manifest["suite"].get("national_dataset")


def dataset_formats(entry: dict) -> list[str] | None:
    """The formats a dataset can be produced in (`formats` in the manifest),
    in the canonical order; None when it is produced in all five."""
    own = entry.get("formats")
    if own is None:
        return None
    unknown = sorted(set(own) - set(FULL_ARTEFACTS))
    if unknown or not own:
        raise SystemExit(f"manifest: unknown or empty dataset formats: {', '.join(unknown) or own!r}")
    return [fmt for fmt in FULL_ARTEFACTS if fmt in own]


def database_dataset(manifest: dict, profile: str) -> str:
    """The manifest key of the dataset the database family measures."""
    if profile in {"full", "quick"}:
        return slice_dataset(manifest)
    return manifest["suite"]["small_database_dataset"]


def profile_subdir(profile: str) -> str:
    return "" if profile == "full" else profile


DEFAULT_DATA_ROOT = REPO / "benchmark" / "runs"
# Relative spread below which the database family's cross-system count
# check publishes an EXPLAINED deviation (status=ok-deviation, with the
# decomposition kept in `notes`) instead of failing the run. See
# `benchmark/databases/README.md`, "Count cross-check", and
# `citybench.runner.DEFAULT_COUNT_TOLERANCE`.
DATABASE_COUNT_TOLERANCE = 0.001


def load_manifest() -> dict:
    with MANIFEST.open("rb") as stream:
        return tomllib.load(stream)


def values(text: str) -> list[str]:
    return [value.strip() for value in text.split(",") if value.strip()]


def family_selection(text: str) -> list[str]:
    selected = list(FAMILIES) if text == "all" else values(text)
    unknown = sorted(set(selected) - set(FAMILIES))
    if unknown:
        raise SystemExit(f"unknown benchmark family: {', '.join(unknown)}")
    return list(dict.fromkeys(selected))


def dataset_alias(manifest: dict, item: str) -> str:
    """`3dbag` names the slice and `3dbag-national` the national dataset."""
    if item == "3dbag":
        return slice_dataset(manifest)
    if item == "3dbag-national" and national_dataset(manifest):
        return national_dataset(manifest)
    return item


def dataset_selection(manifest: dict, families: list[str], requested: str, profile: str, national: bool = False) -> list[str]:
    datasets = manifest["datasets"]
    if requested:
        result = [dataset_alias(manifest, item) for item in values(requested)]
    elif profile == "smoke":
        result = [manifest["suite"]["small_database_dataset"]]
    else:
        result = []
        if any(family in {"sizes", "formats", "network"} for family in families):
            result.extend(
                key for key, entry in datasets.items()
                if entry["role"] in INPUT_ROLES - LOCAL_ONLY_ROLES
                and (profile != "short" or entry["role"] != "slice")
            )
        # The bloom family measures the slice alone, and only under the
        # profiles that include it: a filter rules out whole row groups, and at
        # the writer's default 65,536 rows per group only the slice has enough
        # of them for a hit to skip any.
        if "bloom" in families and profile in {"full", "quick"}:
            result.append(slice_dataset(manifest))
        if "databases" in families:
            result.append(database_dataset(manifest, profile))
    if national:
        if not national_dataset(manifest):
            raise SystemExit("--national: the manifest names no national dataset")
        if not LOCAL_ONLY_FAMILIES.intersection(families):
            raise SystemExit(f"--national: the national dataset is measured by {', '.join(sorted(LOCAL_ONLY_FAMILIES))} only")
        result.append(national_dataset(manifest))
    unknown = sorted(set(result) - set(datasets))
    if unknown:
        raise SystemExit(f"unknown benchmark dataset: {', '.join(unknown)}")
    return list(dict.fromkeys(result))


def command(*args: str) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, cwd=REPO, check=True)


def just(*args: str) -> None:
    command(os.environ.get("JUST_CMD", "just"), *args)


def paths(root: Path) -> dict[str, Path]:
    return {
        "corpus": root / "data" / "benchmark",
        "3dbag": root / "data" / "3dbag",
        "prepared": root / "data" / "readbench",
        "formats": root / "formats",
        "databases": root / "databases",
        "network": root / "network",
        "summary": root / "summary",
        "work": root / "work",
    }


def source(entry: dict, locations: dict[str, Path]) -> Path:
    location = locations["corpus"] if entry["role"] == "corpus" else locations["3dbag"]
    return location / entry["source"]


def dataset_stem(path: Path) -> str:
    for suffix in (".city.jsonl", ".city.json", ".citygml", ".jsonl", ".json", ".gml", ".xml"):
        if path.name.endswith(suffix):
            return path.name[: -len(suffix)]
    # An extension nothing here knows is left alone, never half-stripped
    # (the shared table in benchmark/readbench/tests/strip_extension.rs).
    return path.name


def sizes_command(input_path: Path, prepared: Path, output: Path, formats: list[str] | None = None) -> list[str]:
    """The size script's argv; the suite names the dataset, the script never re-derives it.

    `formats` names the formats a dataset is produced in when that is not all five."""
    argv = [sys.executable, "benchmark/scripts/measure_sizes.py", "--dataset", dataset_stem(input_path), "--prepared", str(prepared), "--out", str(output)]
    return argv + (["--formats", ",".join(formats)] if formats else [])


COMPRESSION_TABLE = "compression.csv"


def compression_command(inputs: list[Path], prepared: Path, output: Path) -> list[str]:
    """The compression breakdown's argv: DuckDB comes from benchmark/databases' uv project."""
    argv = ["uv", "run", "--project", "benchmark/databases", "python", "benchmark/scripts/compression_contribution.py", "--prepared", str(prepared), "--out", str(output)]
    for input_path in inputs:
        argv.extend(["--dataset", dataset_stem(input_path)])
    return argv


def place_compression_table(results: Path, figures: Path) -> Path | None:
    """Copy the measured breakdown beside the renderer's ``formats/size_factors.csv``."""
    source_table = results / COMPRESSION_TABLE
    if not source_table.is_file():
        return None
    target = figures / "formats" / COMPRESSION_TABLE
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source_table, target)
    return target


def renderer_dataset_ids(manifest: dict, selected: list[str]) -> list[str]:
    """Use the source identifiers retained in raw result CSV rows."""
    return [dataset_stem(Path(manifest["datasets"][key]["source"])) for key in selected]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def version(*args: str) -> str:
    try:
        return subprocess.check_output(args, cwd=REPO, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def code_identity() -> dict[str, object]:
    """Identify tracked and relevant untracked source used for this run."""
    tracked_diff = subprocess.check_output(["git", "diff", "HEAD", "--binary"], cwd=REPO)
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard"], cwd=REPO, text=True
    ).splitlines()
    ignored_parts = {"target", "data", "results", "summary", "work", ".venv", "__pycache__", "node_modules"}
    source_roots = ("benchmark/", "lib/cityparquet-rs/", "justfile")
    source_files: dict[str, str] = {}
    for relative in untracked:
        candidate = REPO / relative
        if not relative.startswith(source_roots) or ignored_parts.intersection(candidate.parts):
            continue
        if candidate.is_file():
            source_files[relative] = sha256(candidate)
    return {
        "git_head": version("git", "rev-parse", "HEAD"),
        # `git diff HEAD` covers both staged and unstaged tracked changes.
        "tracked_diff_sha256": hashlib.sha256(tracked_diff).hexdigest(),
        "untracked_sources_sha256": source_files,
    }


def write_run_manifest(source_path: Path, result_csv: Path, *, family: str, repeat: int, smoke: bool, fixed_configuration: str, profile: str = "full", cell_budget_s: float | None = None, min_repeat: int = 7, isolation: dict | None = None, corpus: dict | None = None) -> None:
    """Persist enough local evidence to identify one benchmark result exactly."""
    artefacts = [
        result_csv,
        Path(f"{result_csv}.samples.json"),
        Path(f"{result_csv}.params.json"),
    ]
    files = {str(path.name): sha256(path) for path in artefacts if path.is_file()}
    params = Path(f"{result_csv}.params.json")
    # What the run asked for beside what readbench recorded as applied.
    applied = json.loads(params.read_text()).get("isolation") if params.is_file() else None
    manifest = {
        "schema": 1,
        "family": family,
        "smoke": smoke,
        "profile": profile,
        "source": {"path": str(source_path.resolve()), "sha256": sha256(source_path)},
        "result": {"csv": str(result_csv.resolve()), "files_sha256": files, "params_sha256": sha256(params) if params.is_file() else None},
        "measurement": {"read_repeat": repeat, "cell_budget_s": cell_budget_s, "min_repeat": min_repeat, "fixed_configuration": fixed_configuration, "isolation": {"requested": isolation or DEFAULT_ISOLATION, "applied": applied}},
        "code": code_identity(),
        # Which hosted manifest (URL + sha256) the prepared artefacts came
        # from, or {"origin": "local"} when they were built here.
        "corpus": corpus or {"origin": "unrecorded"},
        "machine": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "processor": platform.processor(), "python": sys.version.split()[0]},
        "tools": {"rust": version("rustc", "--version"), "fcb": version("fcb", "--version"), "cjseq": version("cjseq", "--version"), "cityparquet": version("lib/cityparquet-rs/target/release/cityparquet", "--version")},
    }
    # A network run's own record (target, link or real path, cache headers).
    network = json.loads(params.read_text()).get("network") if params.is_file() else None
    if network is not None:
        manifest["network"] = network
    target = result_csv.with_suffix(".run.json")
    temporary = target.with_suffix(".run.json.tmp")
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    temporary.replace(target)


def chain_version() -> int:
    """`CHAIN_VERSION` of the prepare script: the hosted corpus's `v<chain>/`."""
    for line in PREPARE_SCRIPT.read_text().splitlines():
        if line.startswith("CHAIN_VERSION="):
            return int(line.split("=", 1)[1])
    raise SystemExit(f"no CHAIN_VERSION in {PREPARE_SCRIPT}")


def prep_mode(*, local: bool, no_cache: bool, rebuild_sources: bool, profile: str) -> str:
    """download (default), no-cache, rebuild-sources or local; smoke is always local."""
    chosen = [name for name, flag in (("local", local), ("no-cache", no_cache), ("rebuild-sources", rebuild_sources)) if flag]
    if len(chosen) > 1:
        raise SystemExit("choose one of --local, --no-cache, --rebuild-sources")
    if profile == "smoke":
        return "local"
    return chosen[0] if chosen else "download"


def fetched_source(entry: dict, path: Path) -> dict:
    """The published source an artefact chain derives from: where it is published and its sha256."""
    return {"url": entry.get("url") or published_source_url(path.name), "sha256": sha256(path)}


def published_source_url(name: str) -> str | None:
    """The URL `fetch_benchmark.sh` downloads `name` from (its `name|bytes|...|url|sha256` table)."""
    for line in (REPO / "benchmark" / "scripts" / "fetch_benchmark.sh").read_text().splitlines():
        fields = line.strip().strip('"').split("|")
        if len(fields) >= 5 and fields[0] == name:
            return fields[4]
    return None


def build_identity() -> dict:
    readbench = (REPO / "benchmark" / "readbench" / "Cargo.toml").read_text()
    fcb_core = next((line.split("=", 1)[1].strip().strip('"') for line in readbench.splitlines() if line.startswith("fcb_core")), "unknown")
    binary = REPO / "lib" / "cityparquet-rs" / "target" / "release" / "cityparquet"
    first = lambda *a: version(*a).splitlines()[0]
    return {
        "created_at": corpus_bucket.now(),
        "monorepo_commit": version("git", "rev-parse", "HEAD"),
        "monorepo_tree_dirty": bool(version("git", "status", "--porcelain", "--untracked-files=no")),
        "cityparquet_rs_commit": version("git", "log", "-1", "--format=%H", "--", "lib/cityparquet-rs"),
        "tools": {"citygml_tools": first("citygml-tools", "--version"), "cjseq": first("cjseq", "--version"), "fcb": first("fcb", "--version"), "fcb_core": fcb_core, "cityparquet_binary_sha256": sha256(binary) if binary.is_file() else "unavailable"},
    }


def build_tools(full_formats: bool) -> None:
    if full_formats:
        just("fetch-tools")
        command("cargo", "build", "--release", "--manifest-path", "lib/cityparquet-rs/Cargo.toml", "-p", "cityparquet-cli", "--bin", "cityparquet")
        # The read harness lives in its own workspace — a second manifest, a
        # second target directory. Building it here keeps compilation out of
        # the run.
        command("cargo", "build", "--release", "--manifest-path", "benchmark/readbench/Cargo.toml", "--bin", "cityparquet-readbench")


def write_origin(prepared: Path, origin: dict) -> None:
    prepared.mkdir(parents=True, exist_ok=True)
    (prepared / CORPUS_ORIGIN).write_text(json.dumps(origin, indent=2, sort_keys=True) + "\n")


def corpus_origin(prepared: Path) -> dict:
    path = prepared / CORPUS_ORIGIN
    return json.loads(path.read_text()) if path.is_file() else {"origin": "unrecorded"}


def variant_artefacts(entry: dict) -> list[str]:
    """The configuration-axis packages a dataset carries beside its main one
    (`variant_artefacts` in the manifest; the bloom axis's no-bloom package)."""
    return list(entry.get("variant_artefacts", []))


def variant_id(artefact: str) -> str:
    """The `--variants` id of a variant artefact: `cityparquet-nobloom` ->
    `cityparquet+nobloom`, the infix of its local `<id>.<variant>.parquet`."""
    return corpus_bucket.ARTEFACTS[artefact][2].removeprefix(".").removesuffix(".parquet")


def build_variants(prepared: Path, dataset_id: str, entry: dict) -> None:
    """Build the dataset's variant packages from its prepared CityJSONSeq with
    `variant-package` (a current one is kept)."""
    ids = [variant_id(a) for a in variant_artefacts(entry)]
    if ids:
        subprocess.run(["cargo", "run", "--release", "-q", "--manifest-path", str(REPO / "benchmark" / "readbench" / "Cargo.toml"), "--bin", "variant-package", "--", str(prepared), dataset_id, *ids], check=True)


def prepare(manifest: dict, locations: dict[str, Path], families: list[str], datasets: list[str], profile: str, mode: str = "local", force_upload: bool = False) -> None:
    """Fill the prepared directory with the flat layout `bench-run` reads.

    local: fetch the published sources and build every artefact here, no
    bucket. download: fetch every artefact from the hosted corpus, verified.
    no-cache: fetch the hosted normalised CityJSON and CityGML, build the
    rest with the current code and upload it. rebuild-sources: build
    everything from the published sources and upload it all."""
    # A local-only dataset (the national one) is built here whatever the
    # mode and never uploaded; everything up to its own block below is about
    # the hosted datasets.
    local_only = [key for key in datasets if manifest["datasets"][key]["role"] in LOCAL_ONLY_ROLES]
    datasets = [key for key in datasets if key not in local_only]
    selected = [manifest["datasets"][key] for key in datasets]
    prepared = locations["prepared"]
    full_formats = any(family in {"sizes", "formats"} for family in families)
    artefacts = list(FULL_ARTEFACTS if full_formats or mode in {"no-cache", "rebuild-sources"} else STREAM_ARTEFACTS)
    cfg, chain = corpus_bucket.config(), chain_version()
    # Variant packages are built, uploaded and fetched for the bloom family,
    # and always when the hosted corpus is (re)built.
    with_variants = "bloom" in families or mode in {"no-cache", "rebuild-sources"}

    def variants_of(entry: dict) -> list[str]:
        return variant_artefacts(entry) if with_variants else []

    prepared.mkdir(parents=True, exist_ok=True)
    hosted = None
    if mode in {"download", "no-cache"} and datasets:
        try:
            hosted, url, digest = corpus_bucket.fetch_manifest(cfg, chain)
            for key in datasets:
                dataset_id = dataset_stem(source(manifest["datasets"][key], locations))
                variants = variants_of(manifest["datasets"][key]) if mode == "download" else []
                corpus_bucket.download_dataset(cfg, chain, hosted, dataset_id, artefacts + variants if mode == "download" else list(SOURCE_ARTEFACTS), prepared)
                stamp = prepared / ".readbench-chain" / dataset_id
                stamp.parent.mkdir(parents=True, exist_ok=True)
                stamp.write_text(f"{chain}\n")
                # A downloaded variant package is current: a `--variants` run reuses it.
                for artefact in variants:
                    (stamp.parent / f"{dataset_id}.{variant_id(artefact)}").write_text(f"{chain}\n")
        except corpus_bucket.CorpusError as error:
            raise SystemExit(f"bench-prep: {error}") from error
        if mode == "download":
            write_origin(prepared, {"origin": "bucket", "manifest_url": url, "manifest_sha256": digest, "chain_version": chain, "config": cfg})
        # The run also reads each dataset's raw source (its staged input and
        # the run manifest's sha256), which no hosted artefact replaces. Only
        # a missing one is fetched: `fetch_benchmark.sh` re-fetches a present
        # file that has no fetch receipt.
        if any(entry["role"] == "corpus" and not source(entry, locations).is_file() for entry in selected):
            just("fetch-data", str(locations["corpus"]))
    if mode in {"local", "rebuild-sources"}:
        if any(entry["role"] == "corpus" for entry in selected):
            just("fetch-data", str(locations["corpus"]))
        if any(entry["role"] == "slice" for entry in selected):
            just("fetch-3dbag", str(locations["3dbag"]))
    tools_built = mode != "download" and (full_formats or mode != "local")
    if mode != "download":
        build_tools(tools_built)
        work = locations["work"] / "no-cache"
        for key in datasets:
            entry = manifest["datasets"][key]
            input_path = source(entry, locations)
            if mode == "no-cache":
                # The hosted normalised CityJSON is the input; a copy, so
                # the chain never reads and writes the same path.
                work.mkdir(parents=True, exist_ok=True)
                input_path = work / f"{dataset_stem(input_path)}.city.json"
                shutil.copyfile(prepared / input_path.name, input_path)
                just("readbench-prepare", str(input_path), str(prepared), "cityjsonseq,flatcitybuf,cityparquet")
                build_variants(prepared, dataset_stem(input_path), {"variant_artefacts": variants_of(entry)})
                continue
            if not input_path.is_file():
                raise SystemExit(f"prepared source missing after fetch: {input_path}")
            just("readbench-prepare", str(input_path), str(prepared), "" if full_formats or mode != "local" else "cityparquet,cityjsonseq")
            build_variants(prepared, dataset_stem(input_path), {"variant_artefacts": variants_of(entry)})
    if mode in {"no-cache", "rebuild-sources"} and datasets:
        try:
            existing = corpus_bucket.remote_manifest(cfg, chain)
            built, entries = build_identity(), {}
            for key in datasets:
                entry = manifest["datasets"][key]
                dataset_id = dataset_stem(source(entry, locations))
                if mode == "no-cache":
                    origin = (hosted or {}).get("datasets", {}).get(dataset_id, {}).get("source", {})
                else:
                    origin = fetched_source(entry, source(entry, locations))
                record = corpus_bucket.dataset_entry(prepared, dataset_id, artefacts + variants_of(entry), origin, built)
                done = corpus_bucket.upload_dataset(cfg, chain, prepared, record, dataset_id, existing, force=force_upload)
                print(f"{dataset_id}: {len(done['uploaded'])} uploaded, {len(done['skipped'])} identical and skipped")
                if done["uploaded"] or not corpus_bucket.entry_unchanged(existing, dataset_id, record):
                    entries[dataset_id] = record
            if entries:
                corpus_bucket.publish_manifest(cfg, chain, entries)
                print(f"published {corpus_bucket.public_url(cfg, chain, corpus_bucket.MANIFEST_NAME)}")
            else:
                print("manifest unchanged: every artefact is identical to the hosted one")
        except corpus_bucket.CorpusError as error:
            raise SystemExit(f"bench-prep: {error}") from error
    if mode != "download" and datasets:
        write_origin(prepared, {"origin": "local"})
    if local_only:
        if not tools_built:
            build_tools(True)
        for key in local_only:
            entry = manifest["datasets"][key]
            # The published tiles, merged into one CityJSONSeq; a present
            # source is kept.
            just("fetch-3dbag-national", str(locations["3dbag"]))
            input_path = source(entry, locations)
            if not input_path.is_file():
                raise SystemExit(f"prepared source missing after fetch: {input_path}")
            just("readbench-prepare", str(input_path), str(prepared), ",".join(dataset_formats(entry) or []))
    if mode in {"download", "no-cache"}:
        missing_slice = [str(source(entry, locations)) for entry in selected if entry["role"] == "slice" and not source(entry, locations).is_file()]
        if missing_slice:
            raise SystemExit(slice_source_missing(missing_slice, locations))

    if "databases" in families:
        root = locations["formats"].parent
        command("uv", "run", "--project", "benchmark/databases", "python", "-m", "citybench.cli", "prep", "--data-root", str(root), "--prepared-dir", str(locations["databases"] / "prepared"))


def stage(locations: dict[str, Path], name: str, inputs: list[Path]) -> Path:
    directory = locations["work"] / name
    directory.mkdir(parents=True, exist_ok=True)
    wanted = {input_path.name for input_path in inputs}
    for input_path in inputs:
        link = directory / input_path.name
        if link.exists() or link.is_symlink():
            link.unlink()
        # A hard link is discoverable by the existing low-level `find` recipes
        # and does not duplicate a multi-gigabyte input.
        link.hardlink_to(input_path)
    for existing in directory.iterdir():
        if existing.name not in wanted:
            existing.unlink()
    return directory


def result_dir(locations: dict[str, Path], family: str, profile: str) -> Path:
    if profile is True or profile is False:  # the old boolean spelling
        profile = "smoke" if profile else "full"
    root = locations["formats"] / profile_subdir(profile) if profile_subdir(profile) else locations["formats"]
    names = {"formats": "results", "sizes": "results", "bloom": "bloom_results"}
    return root / names[family]


def network_profiles(manifest: dict, requested: str, bandwidth_mbps: float | None, latency_ms: float | None) -> list[tuple[str, float, float]]:
    """The network family's profiles: manifest data, or one custom profile from explicit numbers."""
    if (bandwidth_mbps is None) != (latency_ms is None):
        raise SystemExit("a custom network profile needs both --network-bandwidth-mbps and --network-latency-ms")
    if bandwidth_mbps is not None:
        return [("custom", float(bandwidth_mbps), float(latency_ms))]
    known = manifest.get("network_profiles", {})
    names = list(known) if requested == "all" else values(requested)
    unknown = [name for name in names if name not in known]
    if unknown or not names:
        raise SystemExit(f"unknown network profile {', '.join(unknown) or requested!r}; known: {', '.join(known)}, all")
    return [(name, float(known[name]["bandwidth_mbps"]), float(known[name]["latency_ms"])) for name in names]


WHOLE_FILE_SCENARIOS = ("full-read,id-lookup", "full-read", "all")


def whole_file_scenarios(manifest: dict, override: str | None, family: str = "network") -> str:
    """The scenarios the whole-file formats are measured on in the formats or network family (the rest reuse read all)."""
    value = override or manifest.get(family, {}).get("whole_file_scenarios", WHOLE_FILE_SCENARIOS[0])
    if value not in WHOLE_FILE_SCENARIOS:
        raise SystemExit(f"unknown whole-file scenarios {value!r}; accepted: {', '.join(WHOLE_FILE_SCENARIOS)}")
    return value


def network_dir(locations: dict[str, Path], profile: str, network_profile: str) -> Path:
    return locations["network"] / profile / network_profile


def write_model_times(result_csv: Path) -> None:
    """Beside a network CSV, each row's model time: bytes_read * 8 / bandwidth + http_requests * latency."""
    import csv
    params = json.loads(Path(f"{result_csv}.params.json").read_text())["network"]
    output = result_csv.with_suffix(".model.csv")
    with result_csv.open(newline="") as source, output.open("w", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(["dataset", "format", "scenario", "notes", "network_profile", "target", "bandwidth_mbps", "latency_ms", "bytes_read", "http_requests", "time_median_s", "model_s"])
        for row in csv.DictReader(source):
            if not row.get("bytes_read") or not row.get("http_requests") or "bandwidth_mbps" not in params:
                model = ""
            else:
                model = f"{int(row['bytes_read']) * 8 / (params['bandwidth_mbps'] * 1e6) + int(row['http_requests']) * params['latency_ms'] / 1e3:.6f}"
            writer.writerow([row["dataset"], row["format"], row["scenario"], row.get("notes", ""), params["profile"], params["target"], params.get("bandwidth_mbps", ""), params.get("latency_ms", ""), row.get("bytes_read", ""), row.get("http_requests", ""), row.get("time_median_s", ""), model])


def slice_source_missing(missing: list[str], locations: dict[str, Path]) -> str:
    """The refusal for a missing 3DBAG slice source, which `fetch-data` does not supply."""
    return f"3DBAG slice source missing; cut it with just fetch-3dbag {locations['3dbag']}: " + ", ".join(missing)


def national_source_missing(missing: list[str]) -> str:
    """The refusal for a missing national source, which only `bench-prep` builds."""
    return "national 3DBAG source missing; build it with just bench-prep --datasets 3dbag-national --families sizes,formats: " + ", ".join(missing)


def require_prepared(inputs: list[Path], locations: dict[str, Path], national: frozenset[Path] = frozenset()) -> None:
    """Refuse a run whose prepared artefacts or raw sources are missing, naming
    the command that supplies them."""
    if not locations["prepared"].is_dir():
        raise SystemExit(f"prepared artefacts missing: run just bench-prep first ({locations['prepared']})")
    national_missing = [str(item) for item in inputs if item in national and not item.is_file()]
    if national_missing:
        raise SystemExit(national_source_missing(national_missing))
    missing = [item for item in inputs if not item.is_file()]
    slice_missing = [str(item) for item in missing if item.is_relative_to(locations["3dbag"])]
    corpus_missing = [str(item) for item in missing if not item.is_relative_to(locations["3dbag"])]
    if corpus_missing:
        raise SystemExit(f"corpus sources missing; fetch them with just fetch-data {locations['corpus']}: " + ", ".join(corpus_missing))
    if slice_missing:
        raise SystemExit(slice_source_missing(slice_missing, locations))


def format_groups(selected: dict, locations: dict[str, Path], read_formats: str) -> list[tuple[str, list[Path]]]:
    """The formats family's `bench` invocations: (FORMATS argument, inputs).

    `bench` measures one format list over a whole folder, so the inputs are
    grouped by theirs: `read_formats` (empty: all five) for a dataset produced
    in every format, and for one that names its own `formats` those, narrowed
    to `read_formats` when one was asked for."""
    groups: dict[str, list[Path]] = {}
    asked = values(read_formats)
    for key, entry in selected.items():
        if entry["role"] not in INPUT_ROLES:
            continue
        own = dataset_formats(entry)
        chosen = read_formats if own is None else ",".join(fmt for fmt in own if not asked or fmt in asked)
        if own is not None and not chosen:
            print(f"formats: {key} skipped; it is produced in {', '.join(own)} only, none of which --read-formats names", file=sys.stderr, flush=True)
            continue
        groups.setdefault(chosen, []).append(source(entry, locations))
    return list(groups.items())


def ceiling_below_artefacts(prepared: Path, input_path: Path, memory_max: int | None) -> int | None:
    """The size of a dataset's largest prepared file when the memory ceiling
    is below it, else None. The pages a reader reads are charged to its
    cgroup, so such a ceiling evicts the warm cache inside every cell
    (benchmark/README.md, "Running on a shared host")."""
    if memory_max is None:
        return None
    stem = dataset_stem(input_path)
    sizes = [path.stat().st_size for path in (prepared / f"{stem}.city.jsonl", prepared / f"{stem}.fcb") if path.is_file()]
    largest = max(sizes, default=0)
    return largest if largest > memory_max else None


def read_repeat(profile: str) -> int:
    """Timed read repetitions per cell (each after one discarded warm-up)."""
    return {"smoke": 1, "quick": 7}.get(profile, 25)


#: The read families' default memory ceiling for the measured children, in
#: DECIMAL bytes (64 GB = 64,000,000,000 B), like every size in this
#: repository. Smoke runs default to no ceiling.
DEFAULT_MEMORY_MAX = 64_000_000_000


def memory_ceiling(requested: str | None, profile: str) -> int | None:
    """The memory ceiling a run applies: the profile's default when nothing
    was requested, ``None`` for ``off``, otherwise a byte count."""
    if requested is None:
        return None if profile == "smoke" else DEFAULT_MEMORY_MAX
    if requested == "off":
        return None
    if not requested.isdigit():
        raise SystemExit(f"--memory-max takes a byte count or off, not {requested!r}")
    return int(requested)


def run_suite(manifest: dict, locations: dict[str, Path], families: list[str], datasets: list[str], profile: str, read_formats: str = "", cell_budget_s: float | None = None, min_repeat: int = 7, isolation: dict | None = None, database_datasets: str = "", bloom_attributes: list[str] | None = None, network: dict | None = None, formats_whole_file_scenarios: str | None = None, database_only: str = "") -> None:
    smoke = profile == "smoke"
    repeat = read_repeat(profile)
    budget = "" if cell_budget_s is None else str(cell_budget_s)
    isolation = isolation or {**DEFAULT_ISOLATION, "memory_max": memory_ceiling(None, profile)}
    sampling = {"cell_budget_s": cell_budget_s, "min_repeat": min_repeat, "isolation": isolation}
    isolation_args = (str(isolation["numa_node"]), "off" if isolation["memory_max"] is None else str(isolation["memory_max"]), str(isolation["max_load"]), str(isolation["max_load_wait_s"]))
    selected = {key: manifest["datasets"][key] for key in datasets}
    inputs = [source(entry, locations) for entry in selected.values() if entry["role"] in INPUT_ROLES]
    # A local-only dataset (the national one) is a size and format input only.
    local_only = {source(entry, locations): entry for entry in selected.values() if entry["role"] in LOCAL_ONLY_ROLES}
    require_prepared(inputs, locations, frozenset(local_only))
    skipped = sorted(set(families) - LOCAL_ONLY_FAMILIES) if local_only else []
    if skipped:
        print(f"{', '.join(skipped)}: the national dataset is not measured by these families (benchmark/README.md, \"The national dataset\")", file=sys.stderr, flush=True)
    if any(family in {"sizes", "formats", "bloom", "network"} for family in families) and not inputs:
        raise SystemExit("formats, sizes, bloom and network need a corpus dataset or the 3DBAG slice")
    if "formats" in families:
        for input_path in local_only:
            largest = ceiling_below_artefacts(locations["prepared"], input_path, isolation["memory_max"])
            if largest is not None:
                raise SystemExit(f"{dataset_stem(input_path)}: its largest artefact is {largest} bytes, above the memory ceiling of {isolation['memory_max']}; the readers' page cache counts against the ceiling, so pass --memory-max above the artefact plus the readers' memory, or --memory-max off")
        # `bench` is the low-level format runner. It must be passed explicit
        # external output paths.
        output = result_dir(locations, "formats", profile)
        whole_file = whole_file_scenarios(manifest, formats_whole_file_scenarios, "formats")
        for chosen, group in format_groups(selected, locations, read_formats):
            staged = "formats" if chosen == read_formats else "formats-" + chosen.replace(",", "+")
            just("bench", str(stage(locations, staged, group)), str(output), chosen, str(locations["prepared"]), str(repeat), budget, str(min_repeat), *isolation_args, f"--whole-file-scenarios {whole_file}")
            for input_path in group:
                # A read subset is part of the run's identity: a CSV whose
                # read rows were measured for four formats must say so.
                configuration = f"CityParquet=Hilbert; whole_file_scenarios={whole_file}"
                if read_formats:
                    configuration += f"; read-formats={read_formats}"
                if input_path in local_only:
                    configuration += f"; dataset-formats={','.join(dataset_formats(local_only[input_path]))}"
                corpus = {"origin": "local"} if input_path in local_only else corpus_origin(locations["prepared"])
                write_run_manifest(input_path, output / f"{dataset_stem(input_path)}.csv", family="formats", repeat=repeat, smoke=smoke, fixed_configuration=configuration, profile=profile, **sampling, corpus=corpus)
    if "sizes" in families:
        output = result_dir(locations, "sizes", profile) / "sizes.csv"
        for entry in selected.values():
            if entry["role"] in INPUT_ROLES:
                command(*sizes_command(source(entry, locations), locations["prepared"], output, dataset_formats(entry)))
        # Where each package's bytes go, by column group and column; it reads
        # the same prepared packages the size rows above measured.
        command(*compression_command(inputs, locations["prepared"], output.parent))
    # Bloom inputs are the slice alone (see dataset_selection); a selection
    # without it runs no bloom cell rather than a corpus dataset whose single
    # row group no filter can skip.
    bloom_inputs = [source(entry, locations) for entry in selected.values() if entry["role"] == "slice"]
    if "bloom" in families and not bloom_inputs:
        print("bloom: skipped; the bloom family measures the 3DBAG slice alone, which this selection does not include", file=sys.stderr, flush=True)
    if "bloom" in families and bloom_inputs:
        output = result_dir(locations, "bloom", profile)
        attributes = ",".join(bloom_attributes or next((entry.get("bloom_attributes", []) for entry in selected.values() if entry["role"] == "slice"), []))
        just("bloom-bench", str(stage(locations, "bloom", bloom_inputs)), str(output), str(locations["prepared"]), str(repeat), budget, str(min_repeat), *isolation_args, attributes)
        for input_path in bloom_inputs:
            write_run_manifest(input_path, output / f"{dataset_stem(input_path)}.csv", family="bloom", repeat=repeat, smoke=smoke, fixed_configuration="bloom/hilbert/zstd-3/default-row-groups", profile=profile, **sampling, corpus=corpus_origin(locations["prepared"]))
    network_inputs = [item for item in inputs if item not in local_only]
    if "network" in families and network_inputs:
        run_network(manifest, locations, selected, network_inputs, profile, network or {}, budget, min_repeat, isolation_args, sampling, read_formats, bloom_attributes)
    if "databases" in families:
        # --database-datasets: `all`, or manifest ids (`3dbag` = the slice);
        # empty keeps the profile's one dataset (the slice under full/quick,
        # Vienna under short/smoke), which must then be selected.
        if database_datasets == "all":
            database_keys = [key for key, entry in manifest["datasets"].items() if entry["role"] not in LOCAL_ONLY_ROLES]
        elif database_datasets:
            database_keys = [dataset_alias(manifest, k) for k in values(database_datasets)]
            refused = [k for k in database_keys if manifest["datasets"].get(k, {}).get("role") in LOCAL_ONLY_ROLES]
            if refused:
                raise SystemExit(f"the database family does not measure the national dataset: {', '.join(refused)}")
        else:
            database_keys = [database_dataset(manifest, profile)]
            if database_keys[0] not in selected:
                raise SystemExit(f"the database family under --profile {profile} measures {database_keys[0]}; select it")
        for database_key in database_keys:
            database_entry = manifest["datasets"][database_key]
            database_input = source(database_entry, locations)
            if database_entry["role"] != "slice":
                # The database systems ingest CityJSONSeq; the prepared stream is
                # the same content the format family read.
                database_input = locations["prepared"] / f"{dataset_stem(database_input)}.city.jsonl"
            if not database_input.is_file():
                raise SystemExit("database input is not prepared; run just bench-prep --families databases first")
            output = locations["databases"] / (profile_subdir(profile) or "results")
            root = locations["formats"].parent
            # One invocation measures BOTH thread configurations — `single`
            # (the primary figure) and `parallel` — and then the write tier,
            # in that order: the write tier's mutations leave bloat behind that
            # a later read pass would measure as if it were the steady state.
            # The count tolerance is passed explicitly rather than left to the
            # CLI default so the suite's own choice is visible here and in the
            # run manifest.
            command("uv", "run", "--project", "benchmark/databases", "python", "-m", "citybench.cli", "smoke" if smoke else "run", "--data-root", str(root), "--prepared-dir", str(locations["prepared"]), "--dataset", str(database_input), "--output-dir", str(output), "--count-tolerance", str(DATABASE_COUNT_TOLERANCE),
                    *([] if smoke else ["--repeat", str(repeat)]),
                    *(["--only", database_only] if database_only else []),
                    # Recorded in the database manifest, not applied: see
                    # benchmark/databases/README.md "Host isolation".
                    *([] if isolation["memory_max"] is None else ["--memory-max", str(isolation["memory_max"])]))


def run_network(manifest: dict, locations: dict[str, Path], selected: dict, inputs: list[Path], profile: str, network: dict, budget: str, min_repeat: int, isolation_args: tuple, sampling: dict, read_formats: str, bloom_attributes: list[str] | None) -> None:
    """The format comparison (and, on the slice, the bloom pair) over HTTP, per network profile."""
    repeat = int(network.get("repeat", 3))
    target = network.get("target", "simulated")
    whole_file = whole_file_scenarios(manifest, network.get("whole_file_scenarios"))
    bloom_inputs = [source(entry, locations) for entry in selected.values() if entry["role"] == "slice"]
    attributes = ",".join(bloom_attributes or next((entry.get("bloom_attributes", []) for entry in selected.values() if entry["role"] == "slice"), []))
    if target == "real":
        if not network.get("base_url"):
            raise SystemExit("--network-target real needs --base-url")
        cells = [("real", None, None)]
    else:
        cells = network_profiles(manifest, network.get("profiles", "typical"), network.get("bandwidth_mbps"), network.get("latency_ms"))
    for name, bandwidth, latency in cells:
        output = network_dir(locations, profile, name)
        if target == "real":
            net_args = f"--transport http --network-profile real --base-url {network['base_url']} --key-layout {network.get('key_layout', 'bucket')}"
        else:
            net_args = f"--transport http --network-profile {name} --network-bandwidth-mbps {bandwidth} --network-latency-ms {latency}"
        net_args += f" --whole-file-scenarios {whole_file}"
        just("bench", str(stage(locations, "network", inputs)), str(output), read_formats, str(locations["prepared"]), str(repeat), budget, str(min_repeat), *isolation_args, net_args)
        if bloom_inputs:
            just("variant-bench", str(stage(locations, "network-bloom", bloom_inputs)), str(output / "bloom"), "cityparquet,cityparquet+nobloom", str(locations["prepared"]), str(repeat), budget, str(min_repeat), *isolation_args,
                 "id-lookup,feature-lookup,attr-lookup", "id-50pct,id-miss", "feature-50pct,feature-miss", attributes, "", net_args)
        configuration = f"network={name}; target={target}" + ("" if target == "real" else f"; bandwidth_mbps={bandwidth}; latency_ms={latency}")
        configuration += f"; whole_file_scenarios={whole_file}"
        for input_path in inputs:
            result_csv = output / f"{dataset_stem(input_path)}.csv"
            write_model_times(result_csv)
            write_run_manifest(input_path, result_csv, family="network", repeat=repeat, smoke=profile == "smoke", fixed_configuration=configuration, profile=profile, **sampling, corpus=corpus_origin(locations["prepared"]))


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("command", choices=("prep", "run", "summary"))
    result.add_argument("--families", default="all", help=f"comma-separated families from {','.join(FAMILIES)}, or all")
    result.add_argument("--datasets", default="", help="comma-separated manifest ids in place of the profile's selection (`3dbag` = the slice, `3dbag-national` = the national dataset)")
    result.add_argument("--national", action="store_true", help="add the national dataset (the whole of 3DBAG, about 10.8 million buildings) to the selection; the sizes and formats families measure it in CityJSONSeq, FlatCityBuf and CityParquet only, and bench-prep always builds it here from the published tiles (benchmark/README.md, \"The national dataset\")")
    result.add_argument("--database-datasets", default="", help="datasets the database family measures: `all` (every dataset but the national one), or comma-separated manifest ids (`3dbag` = the slice); default: the profile's own (the slice under full/quick, Vienna under short/smoke)")
    result.add_argument("--database-only", default="", help="run only: measure only these cells of the database family again, as comma-separated <configuration>:<scenario> for a read scenario (for example single:parts-per-building,parallel:geometry-scan) or `writes` for the whole write tier; they go to a `retake` directory beside the results, and `citybench.cli merge-retake` puts them in (benchmark/databases/README.md)")
    result.add_argument("--profile", choices=PROFILES, default="full", help="full: the corpus and the 3DBAG slice, 25 read repetitions, the families' own result directories (the paper's evidence); quick: the same datasets at 7 repetitions, under <family>/quick/, a faster complete run that is not the paper's evidence; short: the corpus without the slice, the same repetitions, under <family>/short/, for iterating on the harness; smoke: Vienna alone, 1 repetition, under <family>/smoke/. Under full and quick the database family measures the 3DBAG slice, under short and smoke Vienna")
    result.add_argument("--smoke", action="store_true", help="the same as --profile smoke")
    result.add_argument("--read-formats", default="", help="comma-separated subset of the format tags whose read rows are measured (forwarded to the bench recipe's FORMATS; default: all). The coordinator truncates the CSV per run, so a subset run replaces every read row; use it to re-measure one format into a separate results copy and merge deliberately")
    result.add_argument("--bloom-attributes", default="", help="run only: comma-separated text attribute columns for the bloom family's attr-lookup probes (default: the slice's bloom_attributes in manifest.toml); each must carry a Bloom filter or the run fails naming it")
    result.add_argument("--cell-budget-s", type=float, default=None, help="run only: optional per-cell time budget in seconds for the formats and bloom families (default: off); a cell stops sampling once its runs, warm-up included, took this long and at least --min-repeat samples exist")
    result.add_argument("--numa-node", default=DEFAULT_ISOLATION["numa_node"], help="run only: NUMA node for the read families' measured processes: an id, auto (most free memory; default, or $BENCH_NUMA_NODE) or off")
    result.add_argument("--memory-max", default=None, help="run only: memory ceiling in decimal bytes for the read families' measured processes, via systemd-run --user, or off (default: 64000000000 = 64 GB under full, quick and short; off under smoke). The database family records it but does not apply it")
    result.add_argument("--max-load", default="auto", help="run only: load gate before every read sample: the pinned node's load share against this threshold; auto = half the node's cores, off disables")
    result.add_argument("--max-load-wait-s", type=int, default=600, help="run only: the longest a read sample waits for the load to drop before it proceeds and its cell is tagged busy (default 600)")
    result.add_argument("--min-repeat", type=int, default=7, help="run only: the fewest timed samples a budgeted cell takes (default 7, clamped to the repetitions)")
    result.add_argument("--network-profile", default="typical", help="run only: the network family's simulated profiles from manifest.toml (fast, typical, slow), comma-separated, or all (default: typical)")
    result.add_argument("--network-bandwidth-mbps", type=float, default=None, help="run only: a custom simulated profile's bandwidth, shared by all connections (needs --network-latency-ms)")
    result.add_argument("--network-latency-ms", type=float, default=None, help="run only: a custom simulated profile's latency per request (needs --network-bandwidth-mbps)")
    result.add_argument("--network-target", choices=("simulated", "real"), default="simulated", help="run only: simulated (the local net-sim server; the primary measurement) or real (--base-url; a snapshot of one path at one time)")
    result.add_argument("--network-whole-file-scenarios", choices=WHOLE_FILE_SCENARIOS, help="run only: the scenarios the whole-file formats (citygml, cityjson, cityjsonseq) are measured on in the network family; the rest are derived from their read all (default: the manifest's [network] whole_file_scenarios, else full-read,id-lookup)")
    result.add_argument("--formats-whole-file-scenarios", choices=WHOLE_FILE_SCENARIOS, help="run only: the scenarios the whole-file formats (citygml, cityjson, cityjsonseq) are measured on in the formats family; on the rest each cell takes one check sample and reuses the time and memory of read all (default: the manifest's [formats] whole_file_scenarios, else full-read,id-lookup; all measures every cell)")
    result.add_argument("--network-repeat", type=int, default=3, help="run only: the network family's timed samples per cell, after one discarded warm-up (default 3; the simulated network is deterministic)")
    result.add_argument("--base-url", default="", help="run only: the object-storage base URL for --network-target real")
    result.add_argument("--key-layout", choices=("flat", "bucket"), default="bucket", help="run only: the key layout under --base-url (default bucket, the hosted corpus)")
    result.add_argument("--local", action="store_true", help="prep only: fetch the published sources and build every artefact here, with no bucket access (implied by --profile smoke)")
    result.add_argument("--no-cache", action="store_true", help="prep only: download the hosted normalised CityJSON and CityGML, build the other artefacts with the current code and upload them (needs the rclone credentials)")
    result.add_argument("--rebuild-sources", action="store_true", help="prep only: build everything from the published sources and upload it (needs the rclone credentials)")
    result.add_argument("--force-upload", action="store_true", help="prep only: let an upload replace a hosted key whose content differs (identical content is always skipped)")
    result.add_argument("--data-root", type=Path, default=Path(os.environ.get("CITYPARQUET_BENCH_ROOT", DEFAULT_DATA_ROOT)))
    result.add_argument("--out", type=Path)
    result.add_argument("--figures", type=Path)
    result.add_argument("--statistic", choices=("median", "mean"), default="median", help="summary only: the timing statistic the figures plot; median (spread q1-q3, the default) or mean (spread +-1 population std)")
    return result


def main() -> None:
    args = parser().parse_args()
    root = args.data_root.expanduser().resolve()
    allowed = DEFAULT_DATA_ROOT.resolve()
    if not root.is_absolute() or not root.is_relative_to(allowed):
        raise SystemExit(f"--data-root must be below {allowed}")
    data = load_manifest()
    families = family_selection(args.families)
    profile = "smoke" if args.smoke else args.profile
    datasets = dataset_selection(data, families, args.datasets, profile, args.national)
    locations = paths(root)
    # Low-level fetch and conversion recipes inherit this explicit root.
    os.environ["CITYPARQUET_BENCH_ROOT"] = str(root)
    if args.command == "prep":
        prepare(data, locations, families, datasets, profile, prep_mode(local=args.local, no_cache=args.no_cache, rebuild_sources=args.rebuild_sources, profile=profile), args.force_upload)
    elif args.command == "run":
        run_suite(data, locations, families, datasets, profile, args.read_formats, args.cell_budget_s, args.min_repeat, {"numa_node": args.numa_node, "memory_max": memory_ceiling(args.memory_max, profile), "max_load": args.max_load, "max_load_wait_s": args.max_load_wait_s}, args.database_datasets, [c for c in args.bloom_attributes.split(",") if c] if args.bloom_attributes else None, network={"profiles": args.network_profile, "bandwidth_mbps": args.network_bandwidth_mbps, "latency_ms": args.network_latency_ms, "target": args.network_target, "repeat": args.network_repeat, "whole_file_scenarios": args.network_whole_file_scenarios, "base_url": args.base_url, "key_layout": args.key_layout}, formats_whole_file_scenarios=args.formats_whole_file_scenarios, database_only=args.database_only)
    else:
        output = (args.out or locations["summary"] / profile).expanduser().resolve()
        figures = args.figures.expanduser().resolve() if args.figures else None
        # The summary HTML and JSON stay under the data root; the figures may be
        # exported anywhere the caller owns, which is how the paper checkout
        # writes them to paper/assets/bench/ (benchmark/README.md).
        if not output.is_relative_to(allowed):
            raise SystemExit(f"--out must be below {allowed}")
        bench_dir = locations["formats"] / profile_subdir(profile) if profile_subdir(profile) else locations["formats"]
        cmd = ["uv", "run", "--project", "benchmark/plot", "python", "-m", "benchviz", "summary", "--data-root", str(root), "--bench-dir", str(bench_dir), "--out", str(output)]
        # Render exactly the suite selection requested by the caller.  The
        # renderer filters its prepared payload before making figures and HTML.
        cmd.extend(["--families", ",".join(families), "--statistic", args.statistic])
        if args.datasets:
            cmd.extend(["--datasets", ",".join(renderer_dataset_ids(data, datasets))])
        if figures:
            cmd.extend(["--figures", str(figures)])
        command(*cmd)
        # The renderer derives its tables from results; the compression
        # breakdown is measured from the packages, so it is copied beside
        # them (the renderer's figures directory defaults to OUT/figures).
        placed = place_compression_table(result_dir(locations, "sizes", profile), figures or output / "figures")
        print(f"compression breakdown: {placed}" if placed else "compression breakdown: not measured (bench-run --families sizes writes it)")


if __name__ == "__main__":
    main()
