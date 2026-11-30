# Automated Invoice Processing and Anomaly Detection

A prototype that extracts common invoice fields from PDFs, scanned images, and
plain-text fixtures, normalizes values, and writes an accounts-payable review
queue. Extraction uses layout-independent labels and regular expressions; it
is a review aid, not a substitute for human approval.

## Setup

Use Python 3.10 or newer:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

For scanned PDFs and image inputs, also install the Tesseract OCR application
for your operating system and make sure `tesseract` is available on `PATH`.
Text-based PDFs are read with PyMuPDF; pages without embedded text are sent to
the Tesseract command-line executable. An OCR setup problem is reported as a
review reason rather than silently treated as a successful extraction.

## Run

```powershell
python invoice_processor.py samples --output-dir output
```

The command recursively processes `.pdf`, `.png`, `.jpg`, `.jpeg`, `.tif`,
`.tiff`, and `.txt` files and writes:

- `output/invoice_records.csv` — extracted values, optional line items, and
  flags for every source file.
- `output/review_queue.csv` — source filename, fields to review, anomaly types,
  and plain-language reasons, only for records requiring attention.

Options: `--minimum-history` sets the number of comparable vendor invoices
needed (default `3`); `--high-amount-multiple` sets the high-total threshold
relative to the median of other same-vendor, same-currency records (default
`3`). At least one invoice beyond the minimum history is needed to evaluate a
record. Duplicate detection normalizes punctuation and case in the vendor and
invoice number. Arithmetic checks use a two-cent tolerance and calculate
subtotal + tax - discount + fees when the required fields are present.

Run the focused tests with:

```powershell
python -m unittest discover -s tests -v
```

## Sample inputs and evaluation

`samples/text/` contains synthetic fixtures for clean extraction, duplicate
submission, arithmetic mismatch, and missing fields. To create PDF and scanned
image copies for manual OCR checks, use `python make_sample_inputs.py`.

The evaluation summary, labeled targets, and scoring script are in
[`evaluation/REPORT.md`](evaluation/REPORT.md),
[`evaluation/ground_truth.csv`](evaluation/ground_truth.csv), and
[`evaluation/evaluate.py`](evaluation/evaluate.py). Run the scorer after
generating sample documents with `python -m evaluation.evaluate --format text`
or `python -m evaluation.evaluate --format pdf`. Heuristic label-based
extraction is sensitive to unfamiliar layouts, ambiguous dates, OCR errors,
and totals printed without labels.
