"""Heuristic invoice extraction and accounts-payable review queue."""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

FIELDS = (
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)
SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"}
AMOUNT_PATTERN = r"(?:USD|EUR|GBP|CAD|AUD|JPY|[$€£¥])?\s*\(?-?\d[\d,]*(?:\.\d{1,2})?\)?"
CURRENCY_CODES = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
}


def _read_document(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return path.read_text(encoding="utf-8")
    if suffix == ".pdf":
        try:
            import pymupdf as fitz
        except ImportError as exc:
            raise RuntimeError("PDF support requires PyMuPDF; install requirements.txt") from exc

        pages: list[str] = []
        with fitz.open(path) as document:
            for page in document:
                page_text = page.get_text("text").strip()
                if not page_text:
                    page_text = _ocr_bytes(page.get_pixmap(dpi=200).tobytes("png"))
                pages.append(page_text)
        return "\n".join(pages)
    if suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        return _ocr_file(path)
    raise ValueError(f"Unsupported file type: {suffix}")


def _tesseract_path() -> str:
    executable = shutil.which("tesseract")
    if executable is None:
        raise RuntimeError(
            "Tesseract OCR executable was not found; install Tesseract and ensure it is on PATH"
        )
    return executable


def _ocr_file(path: Path) -> str:
    try:
        result = subprocess.run(
            [_tesseract_path(), str(path), "stdout"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Tesseract failed to read {path.name}: {exc.stderr.strip()}") from exc
    return result.stdout


def _ocr_bytes(image_bytes: bytes) -> str:
    try:
        result = subprocess.run(
            [_tesseract_path(), "stdin", "stdout"],
            input=image_bytes,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Tesseract failed to read scanned PDF page: {message}") from exc
    return result.stdout.decode("utf-8", errors="replace")


def _parse_decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    cleaned = re.sub(r"\b(?:USD|EUR|GBP|CAD|AUD|JPY)\b|[$€£¥,\s]", "", value, flags=re.I)
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    cleaned = cleaned.strip("()")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def _normalize_date(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().rstrip(".,")
    formats = (
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%d/%m/%Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%d %B %Y",
        "%d %b %Y",
    )
    for date_format in formats:
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def _labeled_value(text: str, labels: str, value_pattern: str) -> str | None:
    match = re.search(
        rf"(?im)^\s*(?:{labels})\s*[:#-]?\s*({value_pattern})\s*$",
        text,
    )
    return match.group(1).strip() if match else None


def _extract_currency(text: str) -> str | None:
    explicit = re.search(
        r"(?i)\b(?:currency|currency code)\s*[:#-]?\s*(USD|EUR|GBP|CAD|AUD|JPY)\b",
        text,
    )
    if explicit:
        return explicit.group(1).upper()
    for symbol, code in CURRENCY_CODES.items():
        if symbol in text:
            return code
    # A currency code immediately preceding an amount is useful when there is
    # no dedicated currency label.
    code = re.search(r"\b(USD|EUR|GBP|CAD|AUD|JPY)\s+\d", text, re.I)
    return code.group(1).upper() if code else None


def _extract_amount(text: str, labels: str) -> Decimal | None:
    raw = _labeled_value(text, labels, AMOUNT_PATTERN)
    return _parse_decimal(raw)


def _extract_line_items(text: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for line in text.splitlines():
        match = re.match(
            r"^\s*(.+?)\s+(\d+(?:\.\d+)?)\s+"
            r"([$€£¥]?\s*-?\d[\d,]*(?:\.\d{1,2})?)\s+"
            r"([$€£¥]?\s*-?\d[\d,]*(?:\.\d{1,2})?)\s*$",
            line,
        )
        if match:
            quantity, unit_price, line_total = match.group(2), match.group(3), match.group(4)
            items.append(
                {
                    "description": match.group(1).strip(),
                    "quantity": quantity,
                    "unit_price": str(_parse_decimal(unit_price) or ""),
                    "line_total": str(_parse_decimal(line_total) or ""),
                }
            )
    return items


def extract_invoice(path: Path) -> dict[str, Any]:
    text = _read_document(path)
    vendor = _labeled_value(text, r"(?:vendor\s*name|supplier\s*name|vendor|supplier)", r".+?")
    if vendor is None:
        vendor = _labeled_value(text, r"(?:bill from|from)", r".+?")
    number = _labeled_value(
        text,
        r"(?:invoice\s*(?:number|no\.?|#)|invoice id|bill\s*(?:number|no\.?|#))",
        r"[A-Za-z0-9][A-Za-z0-9-]*",
    )
    date_raw = _labeled_value(text, r"(?:invoice date|date)", r".+?")
    subtotal = _extract_amount(text, r"(?:subtotal|sub-total)")
    tax = _extract_amount(text, r"(?:sales tax|tax)")
    total = _extract_amount(
        text,
        r"(?:grand total|invoice total|total due|amount due|balance due|total)",
    )
    discount = _extract_amount(text, r"(?:discount|less discount)")
    fees = _extract_amount(text, r"(?:fees|service fee|shipping|delivery fee)")

    record: dict[str, Any] = {
        "source_file": path.name,
        "vendor_name": vendor.strip() if vendor else None,
        "invoice_number": number,
        "invoice_date": _normalize_date(date_raw),
        "currency": _extract_currency(text),
        "subtotal": subtotal,
        "tax": tax,
        "discount": discount,
        "fees": fees,
        "total": total,
        "line_items": _extract_line_items(text),
        "flagged_fields": [],
        "anomaly_flags": [],
        "reasons": [],
    }

    for field in FIELDS:
        if record[field] is None:
            record["flagged_fields"].append(field)
            record["reasons"].append(f"{field.replace('_', ' ').capitalize()} is missing or unreadable.")
    if record["flagged_fields"]:
        record["anomaly_flags"].append("missing_fields")
    if date_raw and record["invoice_date"] is None:
        record["reasons"].append(f"Invoice date '{date_raw}' could not be normalized.")
    return record


def _add_flag(record: dict[str, Any], field: str, flag: str, reason: str) -> None:
    if field not in record["flagged_fields"]:
        record["flagged_fields"].append(field)
    if flag not in record["anomaly_flags"]:
        record["anomaly_flags"].append(flag)
    if reason not in record["reasons"]:
        record["reasons"].append(reason)


def flag_anomalies(
    records: list[dict[str, Any]],
    *,
    minimum_history: int = 3,
    high_amount_multiple: Decimal = Decimal("3"),
    rounding_tolerance: Decimal = Decimal("0.02"),
) -> None:
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        vendor = record["vendor_name"]
        number = record["invoice_number"]
        if vendor and number:
            key = (re.sub(r"\W+", "", vendor).casefold(), re.sub(r"\W+", "", number).casefold())
            if key in seen:
                _add_flag(
                    record,
                    "invoice_number",
                    "duplicate",
                    f"Duplicate invoice: vendor and invoice number match {seen[key]['source_file']}.",
                )
                _add_flag(
                    seen[key],
                    "invoice_number",
                    "duplicate",
                    f"Duplicate invoice: vendor and invoice number also appear in {record['source_file']}.",
                )
            else:
                seen[key] = record

        subtotal, tax, total = record["subtotal"], record["tax"], record["total"]
        if subtotal is not None and tax is not None and total is not None:
            discount = record["discount"] or Decimal("0")
            fees = record["fees"] or Decimal("0")
            expected = subtotal + tax - discount + fees
            if abs(expected - total) > rounding_tolerance:
                _add_flag(
                    record,
                    "total",
                    "arithmetic_mismatch",
                    f"Subtotal + tax - discount + fees is {expected:.2f}, but total is {total:.2f}.",
                )

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if record["vendor_name"] and record["currency"] and record["total"] is not None:
            key = (record["vendor_name"].casefold(), record["currency"])
            groups[key].append(record)

    for group in groups.values():
        if len(group) < minimum_history + 1:
            continue
        for record in group:
            peers = [item["total"] for item in group if item is not record]
            if len(peers) < minimum_history:
                continue
            ordered = sorted(peers)
            median = ordered[len(ordered) // 2] if len(ordered) % 2 else (
                ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]
            ) / Decimal("2")
            if median > 0 and record["total"] > median * high_amount_multiple:
                _add_flag(
                    record,
                    "total",
                    "unusually_high",
                    f"Total {record['total']:.2f} {record['currency']} is over "
                    f"{high_amount_multiple}x the comparable vendor median of "
                    f"{median:.2f} {record['currency']}.",
                )


def _csv_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (list, dict)):
        return str(value)
    return value


def process_directory(
    input_dir: Path,
    output_dir: Path,
    *,
    minimum_history: int = 3,
    high_amount_multiple: Decimal = Decimal("3"),
) -> tuple[Path, Path]:
    records: list[dict[str, Any]] = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        try:
            records.append(extract_invoice(path))
        except (OSError, RuntimeError, ValueError) as exc:
            record = {
                "source_file": path.name,
                **{field: None for field in FIELDS},
                "discount": None,
                "fees": None,
                "line_items": [],
                "flagged_fields": list(FIELDS),
                "anomaly_flags": ["read_error"],
                "reasons": [f"Could not read document: {exc}"],
            }
            records.append(record)

    flag_anomalies(
        records,
        minimum_history=minimum_history,
        high_amount_multiple=high_amount_multiple,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    record_columns = [
        "source_file",
        *FIELDS,
        "discount",
        "fees",
        "line_items",
        "flagged_fields",
        "anomaly_flags",
        "reasons",
    ]
    all_path = output_dir / "invoice_records.csv"
    review_path = output_dir / "review_queue.csv"
    with all_path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=record_columns)
        writer.writeheader()
        writer.writerows(
            {key: _csv_value(record.get(key)) for key in record_columns}
            for record in records
        )
    review_rows = [
        {
            "source_file": record["source_file"],
            "flagged_fields": "; ".join(record["flagged_fields"]),
            "anomaly_flags": "; ".join(record["anomaly_flags"]),
            "reasons": " ".join(record["reasons"]),
        }
        for record in records
        if record["flagged_fields"] or record["anomaly_flags"]
    ]
    review_columns = ["source_file", "flagged_fields", "anomaly_flags", "reasons"]
    with review_path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=review_columns)
        writer.writeheader()
        writer.writerows(review_rows)
    return all_path, review_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path, help="Directory containing invoice documents")
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--minimum-history", type=int, default=3)
    parser.add_argument("--high-amount-multiple", type=Decimal, default=Decimal("3"))
    args = parser.parse_args()
    if args.minimum_history < 1:
        parser.error("--minimum-history must be at least 1")
    if args.high_amount_multiple <= 1:
        parser.error("--high-amount-multiple must be greater than 1")
    if not args.input_dir.is_dir():
        parser.error(f"Input directory does not exist: {args.input_dir}")

    records_path, review_path = process_directory(
        args.input_dir,
        args.output_dir,
        minimum_history=args.minimum_history,
        high_amount_multiple=args.high_amount_multiple,
    )
    print(f"Wrote {records_path}")
    print(f"Wrote {review_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
