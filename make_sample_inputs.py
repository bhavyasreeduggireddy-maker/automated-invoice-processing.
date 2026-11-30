"""Generate text-based PDF and scanned-image copies of the synthetic fixtures."""

from pathlib import Path

import pymupdf as fitz


ROOT = Path(__file__).parent
FIXTURE_DIR = ROOT / "samples" / "text"
OUTPUT_DIR = ROOT / "samples" / "documents"


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for source in sorted(FIXTURE_DIR.glob("*.txt")):
        text = source.read_text(encoding="utf-8")
        pdf = fitz.open()
        page = pdf.new_page(width=612, height=792)
        page.insert_textbox(
            fitz.Rect(48, 48, 560, 744),
            text,
            fontsize=11,
            fontname="helv",
            lineheight=1.5,
        )
        pdf.save(OUTPUT_DIR / f"{source.stem}.pdf")
        pdf.close()

    source_pdf = fitz.open(OUTPUT_DIR / "invoice_clean.pdf")
    scan = source_pdf[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    scan.save(OUTPUT_DIR / "invoice_clean_scan.png")
    scanned_pdf = fitz.open()
    scanned_page = scanned_pdf.new_page(width=612, height=792)
    scanned_page.insert_image(scanned_page.rect, pixmap=scan)
    scanned_pdf.save(OUTPUT_DIR / "invoice_clean_scan.pdf")
    scanned_pdf.close()
    source_pdf.close()


if __name__ == "__main__":
    main()
