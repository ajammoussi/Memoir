"""Generate the binary part of the eval corpus deterministically.

    python scripts/make_eval_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

CORPUS = Path(__file__).resolve().parent.parent / "tests" / "eval" / "corpus"


def make_pdf(path: Path, title: str, paragraphs: list[str]) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    page.insert_text((72, y), title, fontsize=18)
    y += 32
    for paragraph in paragraphs:
        for line in _wrap(paragraph, 88):
            if y > 760:
                page = doc.new_page()
                y = 72
            page.insert_text((72, y), line, fontsize=11)
            y += 16
        y += 10
    doc.save(str(path))
    doc.close()


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current: list[str] = []
    for word in words:
        if sum(len(w) + 1 for w in current) + len(word) > width:
            lines.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        lines.append(" ".join(current))
    return lines


def make_docx(path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading("Vendor agreement — Helios Analytics", level=1)
    document.add_paragraph(
        "This agreement covers data processing services for the Memoir workspace. "
        "The term is twelve months starting 2026-01-01."
    )
    document.add_heading("Commercial terms", level=2)
    table = document.add_table(rows=1, cols=3)
    header = table.rows[0].cells
    header[0].text = "Item"
    header[1].text = "Amount"
    header[2].text = "Notes"
    for item, amount, note in (
        ("Platform fee", "$48,000", "Billed annually"),
        ("Support", "$6,000", "Business hours"),
        ("Overage", "$120/GB", "Above 2TB"),
    ):
        cells = table.add_row().cells
        cells[0].text = item
        cells[1].text = amount
        cells[2].text = note
    document.add_heading("Obligations", level=2)
    document.add_paragraph(
        "Helios must report a security incident within 24 hours. Either party may terminate "
        "with 60 days written notice."
    )
    document.add_paragraph("TODO: legal to confirm the liability cap by 2026-01-22.")
    document.save(str(path))


def make_image(path: Path) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1200, 700), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 1160, 660), outline="black", width=3)
    draw.text((80, 80), "Enterprise pricing dashboard — Q3 2025", fill="black")
    draw.text((80, 140), "Enterprise ARR: $2.9M", fill="black")
    draw.text((80, 180), "Churn rate: 4.2%", fill="black")
    draw.text((80, 220), "Net revenue retention: 118%", fill="black")
    draw.text((80, 260), "Accounts affected: 84", fill="black")
    draw.text((80, 320), "Month-to-month churn: 7.8%", fill="black")
    draw.text((80, 360), "Annual contract churn: 1.1%", fill="black")
    draw.text((80, 420), "Prepared by the revenue analytics team", fill="black")
    image.save(path)


def main() -> None:
    CORPUS.mkdir(parents=True, exist_ok=True)
    make_pdf(
        CORPUS / "q3_metrics.pdf",
        "Q3 2025 metrics pack",
        [
            "Revenue grew 12% year over year to $4.8M. Enterprise revenue grew 18% and reached "
            "$2.9M. Self-serve revenue declined 3%.",
            "Enterprise churn reached 4.2% after the July pricing increase. Accounts under 300 "
            "seats churned at 7.8%, while accounts above 500 seats churned at 1.3%.",
            "Net revenue retention stayed at 118%. Acme Corp remained the largest enterprise "
            "account with $310K ARR.",
            "Support cost per enterprise account rose 6% in the quarter. Two renewals above "
            "$200K are at risk in Q4.",
        ],
    )
    make_pdf(
        CORPUS / "security_review.pdf",
        "Workspace security review",
        [
            "The API accepts no arbitrary filesystem paths. Local ingest paths must resolve under "
            "the configured allowed roots.",
            "Ingested documents are untrusted input. Control characters, bidi overrides and agent "
            "control tokens are stripped at extraction time, and evidence is fenced in prompts.",
            "Postgres is the system of record. Vector payloads contain identifiers only; chunk text "
            "is hydrated from Postgres after retrieval.",
            "TODO: schedule the third-party penetration test by 2026-02-15.",
        ],
    )
    make_docx(CORPUS / "vendor_agreement.docx")
    make_image(CORPUS / "pricing_dashboard.png")
    print("wrote fixtures to", CORPUS)


if __name__ == "__main__":
    main()
