"""Spreadsheet and CSV extraction into Markdown table blocks with row ranges."""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from app.ingestion.extractors.base import Block, ExtractContext, ParsedDocument, build_parsed
from app.ingestion.extractors.office import table_to_markdown

log = logging.getLogger("memoir.extract.table")

MAX_ROWS = 500
TRUNCATED_HEAD = 50


def _rows_to_blocks(
    rows: list[list[str]], *, label: str, section: tuple[str, ...]
) -> list[Block]:
    blocks: list[Block] = []
    offset = 0
    total = len(rows)
    if total > MAX_ROWS:
        kept = [rows[0], *rows[1 : TRUNCATED_HEAD + 1]]
        note = (
            f"Table truncated: showing header and {TRUNCATED_HEAD} of {total - 1} data rows "
            f"from {label}."
        )
        rows = kept
    else:
        note = ""
    markdown = table_to_markdown(rows)
    if markdown:
        blocks.append(
            Block(
                kind="table",
                text=markdown,
                char_start=offset,
                char_end=offset + len(markdown),
                section_path=section,
                metadata={"rows": total, "label": label},
            )
        )
        offset += len(markdown) + 2
    if note:
        blocks.append(
            Block(
                kind="paragraph",
                text=note,
                char_start=offset,
                char_end=offset + len(note),
                section_path=section,
            )
        )
    return blocks


def extract_xlsx(path: Path, ctx: ExtractContext) -> ParsedDocument:
    from openpyxl import load_workbook

    workbook = load_workbook(str(path), read_only=True, data_only=True)
    blocks: list[Block] = []
    try:
        for sheet in workbook.worksheets:
            rows: list[list[str]] = []
            for row in sheet.iter_rows(values_only=True):
                rows.append(["" if value is None else str(value) for value in row])
                if len(rows) > MAX_ROWS:
                    break
            if not rows:
                continue
            blocks.extend(_rows_to_blocks(rows, label=sheet.title, section=("Sheet", sheet.title)))
    finally:
        workbook.close()
    text = "\n\n".join(b.text for b in blocks)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": "xlsx", "sheets": len(workbook.sheetnames)},
        warnings=("no_text",) if not text.strip() else (),
        partial=not text.strip(),
    )


def _read_csv_rows(path: Path, delimiter: str) -> list[list[str]]:
    try:
        import polars as pl

        frame = pl.read_csv(str(path), separator=delimiter, n_rows=MAX_ROWS + 1, infer_schema_length=500)
        return [[("" if v is None else str(v)) for v in row] for row in frame.iter_rows()]
    except Exception as exc:
        log.warning("polars failed for %s: %s; using csv module", path.name, exc)
        rows: list[list[str]] = []
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            for index, row in enumerate(reader):
                rows.append(row)
                if index > MAX_ROWS:
                    break
        return rows


def extract_csv(path: Path, ctx: ExtractContext) -> ParsedDocument:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = _read_csv_rows(path, delimiter)
    label = path.stem
    blocks = _rows_to_blocks(rows, label=label, section=("Table", label)) if rows else []
    text = "\n\n".join(b.text for b in blocks)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": path.suffix.lower().lstrip("."), "rows": len(rows)},
        warnings=("no_text",) if not text.strip() else (),
        partial=not text.strip(),
    )


__all__ = ["extract_csv", "extract_xlsx"]
