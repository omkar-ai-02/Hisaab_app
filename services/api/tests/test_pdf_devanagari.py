"""
Devanagari PDF render test — Phase 1.
Tests that fpdf2 + uharfbuzz can generate a PDF with Hindi/Marathi content
without raising exceptions, and that the output is a valid PDF.

Run standalone: python services/api/tests/test_pdf_devanagari.py
Or via pytest: pytest services/api/tests/test_pdf_devanagari.py -v
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "api"))

import pytest


HINDI_TEXTS = [
    "मज़दूरी विवाद सूचना",                      # Title
    "आज Sharma madam के यहाँ 4 घंटे काम किया",  # Mixed
    "कुल बकाया: ₹2,500",                        # Amount
    "कृपया 15 दिनों में भुगतान करें",             # Request
    "राधा देवी",                                 # Name
]

MARATHI_TEXTS = [
    "मजुरी वाद नोटीस",
    "आज Sharma बाईंकडे 4 तास काम केले",
    "एकूण थकबाकी: ₹2,500",
    "कृपया 15 दिवसांत पैसे द्या",
]

CONJUNCT_TEXTS = [
    "क्ष",   # ksha — common conjunct
    "त्र",   # tra
    "श्र",   # shra
    "ज्ञ",   # gya
    "द्ध",   # ddha
]


class TestDevanagariPDF:
    def test_fpdf2_importable(self):
        try:
            from fpdf import FPDF
        except ImportError:
            pytest.skip("fpdf2 not installed — run: pip install fpdf2")

    def test_uharfbuzz_importable(self):
        try:
            import uharfbuzz as hb
        except ImportError:
            pytest.skip("uharfbuzz not installed — run: pip install uharfbuzz")

    def test_dispute_notice_generates_valid_pdf(self, tmp_path):
        """Full dispute notice PDF must be generated without error."""
        try:
            from app.services.pdf_service import generate_dispute_notice
        except ImportError as e:
            pytest.skip(str(e))

        pdf = generate_dispute_notice(
            worker_name="Radha Devi / राधा देवी",
            employer_name="Sharma Madam",
            total_earned=5000.0,
            total_paid=2000.0,
            work_entries=[
                {"date": "2026-11-01", "hours": 8, "amount": 500},
                {"date": "2026-11-15", "hours": 6, "amount": 375},
            ],
            language="hi",
        )

        # Must be valid PDF
        assert pdf[:4] == b"%PDF", f"Invalid PDF header: {pdf[:8]!r}"
        assert len(pdf) > 1024, f"PDF too small: {len(pdf)} bytes"

        # Save for manual visual inspection
        out = tmp_path / "devanagari_notice.pdf"
        out.write_bytes(pdf)
        print(f"\n📄 PDF saved to: {out}")

    def test_marathi_dispute_notice_generates_valid_pdf(self, tmp_path):
        """Marathi dispute notice PDF must be generated with Devanagari shaping."""
        try:
            from app.services.pdf_service import generate_dispute_notice
        except ImportError as e:
            pytest.skip(str(e))

        pdf = generate_dispute_notice(
            worker_name="सुनीता पाटील",
            employer_name="शर्मा बाई",
            total_earned=6000.0,
            total_paid=2500.0,
            work_entries=[
                {"date": "2026-11-05", "hours": 6, "amount": 600},
            ],
            language="mr",
        )
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 1024
        (tmp_path / "marathi_notice.pdf").write_bytes(pdf)

    def test_wage_receipt_generates_valid_pdf(self, tmp_path):
        try:
            from app.services.pdf_service import generate_wage_receipt
        except ImportError as e:
            pytest.skip(str(e))

        pdf = generate_wage_receipt(
            worker_name="Ramesh Kumar / रमेश कुमार",
            employer_name="Verma Sir",
            amount=2500.0,
            work_date="2026-11-25",
            hours=8.0,
        )
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 512
        (tmp_path / "devanagari_receipt.pdf").write_bytes(pdf)

    def test_devanagari_shaping_no_crash(self):
        """
        Verify uharfbuzz can shape all test strings without raising.
        Does not assert on output — shaping quality is visually verified.
        """
        try:
            import uharfbuzz as hb
        except ImportError:
            pytest.skip("uharfbuzz not installed")

        fonts_dir = ROOT / "fonts"
        font_path = fonts_dir / "NotoSansDevanagari-Regular.ttf"

        if not font_path.exists():
            pytest.skip(f"Font not found at {font_path} — download Noto Sans Devanagari")

        for text in HINDI_TEXTS + MARATHI_TEXTS + CONJUNCT_TEXTS:
            try:
                blob = hb.Blob.from_file_path(str(font_path))
                face = hb.Face(blob)
                font = hb.Font(face)
                buf = hb.Buffer()
                buf.add_str(text)
                buf.guess_segment_properties()
                hb.shape(font, buf)
            except Exception as e:
                pytest.fail(f"uharfbuzz failed on '{text}': {e}")


if __name__ == "__main__":
    # Run as standalone script for quick visual check
    import tempfile as tf

    print("Testing Devanagari PDF generation...")
    try:
        sys.path.insert(0, str(ROOT / "services" / "api"))
        from app.services.pdf_service import generate_dispute_notice, generate_wage_receipt

        with tf.TemporaryDirectory() as d:
            path = Path(d)

            pdf1 = generate_dispute_notice(
                "Radha Devi / राधा देवी", "Sharma Madam",
                5000, 2000,
                [{"date": "2026-11-01", "hours": 8, "amount": 500}],
                language="hi",
            )
            (path / "notice.pdf").write_bytes(pdf1)
            print(f"✅ Notice PDF: {len(pdf1)} bytes")

            pdf2 = generate_wage_receipt(
                "Ramesh Kumar", "Verma Sir", 2500, "2026-11-25", 8
            )
            (path / "receipt.pdf").write_bytes(pdf2)
            print(f"✅ Receipt PDF: {len(pdf2)} bytes")

            # Keep files accessible
            import shutil
            out = ROOT / "tests" / "pdf_output"
            out.mkdir(exist_ok=True)
            shutil.copy(path / "notice.pdf", out / "notice.pdf")
            shutil.copy(path / "receipt.pdf", out / "receipt.pdf")
            print(f"📄 PDFs saved to {out}")

    except Exception as e:
        print(f"❌ Error: {e}")
        raise
