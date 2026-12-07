"""Bridge the source registry and the existing rMATS parser."""

from pathlib import Path

from epitoperank.splicing.schema import StandardEvent

from .rmats import (
    _TABLE_MARKERS,
    RmatsSampleMismatchError,
    count_mode_from_filename,
    discover_rmats_tables,
    event_type_from_filename,
    event_type_from_header,
    parse_rmats_directory,
    parse_rmats_file,
)


def detect_table(headers: list[str], path: Path) -> tuple[str, str] | None:
    columns = {header.strip().lower() for header in headers}
    if not columns.intersection(_TABLE_MARKERS):
        return None
    event_type = event_type_from_header(headers)
    named_type = event_type_from_filename(path.name)
    if event_type == "A3SS/A5SS" and named_type in {"A3SS", "A5SS"}:
        event_type = named_type
    return (event_type or named_type or "unknown", count_mode_from_filename(path.name))


def has_directory_tables(path: Path) -> bool:
    return bool(discover_rmats_tables(path))


def parse(path: Path, group1: list[str], group2: list[str]) -> list[StandardEvent]:
    ids = [*group1, *group2]
    if len(ids) != len(set(ids)):
        raise RmatsSampleMismatchError("rMATS sample metadata contains duplicate sample IDs.")
    if path.is_dir():
        return parse_rmats_directory(path, group1, group2, strict_samples=True)
    return parse_rmats_file(path, group1_samples=group1, group2_samples=group2, strict_samples=True)
