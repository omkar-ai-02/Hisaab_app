"""
PDF Service — Devanagari-aware PDF generation using fpdf2 + uharfbuzz.
Generates wage dispute notices and receipts with correct Hindi/Marathi rendering.

Font: Noto Sans Devanagari (must be present at fonts/NotoSansDevanagari-Regular.ttf)
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

try:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    _FPDF_AVAILABLE = True
except ImportError:
    _FPDF_AVAILABLE = False

try:
    import uharfbuzz as hb

    _HB_AVAILABLE = True
except ImportError:
    _HB_AVAILABLE = False

_CANDIDATE_FONTS_DIRS = [
    Path(__file__).resolve().parents[4] / "fonts",  # local repo root
    Path(__file__).resolve().parents[2] / "fonts",  # Docker /app/fonts
    Path("fonts"),
]
FONTS_DIR = next((p for p in _CANDIDATE_FONTS_DIRS if p.exists()), _CANDIDATE_FONTS_DIRS[0])
DEVANAGARI_FONT = FONTS_DIR / "NotoSansDevanagari-Regular.ttf"
DEVANAGARI_BOLD_FONT = FONTS_DIR / "NotoSansDevanagari-Bold.ttf"
LATIN_FONT = FONTS_DIR / "NotoSans-Regular.ttf"

DISCLAIMER_EN = (
    "DISCLAIMER: This is a template document only and does not constitute legal advice. "
    "Please consult a qualified lawyer or your local Labour Commissioner's office "
    "before taking any legal action."
)
DISCLAIMER_HI = (
    "अस्वीकरण: यह केवल एक नमूना दस्तावेज़ है और कानूनी सलाह नहीं है। "
    "कोई भी कानूनी कार्रवाई करने से पहले कृपया किसी योग्य वकील या "
    "अपने स्थानीय श्रम आयुक्त कार्यालय से परामर्श करें।"
)


def _shape_devanagari(text: str, font_path: Path) -> str:
    """
    Use uharfbuzz to shape Devanagari text.
    Returns the shaped text string (glyph IDs handled by fpdf2 internally
    when using a proper Unicode TTF font).
    For fpdf2 with a TTF font that has embedded glyph maps, direct Unicode
    output is sufficient — uharfbuzz is used here for reordering validation.
    """
    if not _HB_AVAILABLE or not font_path.exists():
        return text  # graceful fallback

    blob = hb.Blob.from_file_path(str(font_path))
    face = hb.Face(blob)
    font = hb.Font(face)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    # Return original text — fpdf2 handles Devanagari glyph rendering
    # via the embedded TTF cmap. uharfbuzz validates shaping is possible.
    return text


class HisaabPDF(FPDF):
    """Custom FPDF class with Devanagari font support."""

    def __init__(self):
        super().__init__(orientation="P", unit="mm", format="A4")
        self._devanagari_available = False
        self._setup_fonts()

    def _setup_fonts(self):
        """Register Noto Sans fonts."""
        # Latin/Unicode font for headers and English text
        if LATIN_FONT.exists():
            self.add_font("NotoSans", "", str(LATIN_FONT))
            self._latin_font = "NotoSans"
        else:
            self._latin_font = "Helvetica"

        # Devanagari font for Hindi/Marathi text
        if DEVANAGARI_FONT.exists():
            self.add_font("Devanagari", "", str(DEVANAGARI_FONT))
            if DEVANAGARI_BOLD_FONT.exists():
                self.add_font("Devanagari", "B", str(DEVANAGARI_BOLD_FONT))
            self._devanagari_available = True

    def _get_font(self, bold: bool = False) -> str:
        """Return the best available Unicode font name."""
        if self._devanagari_available:
            return "Devanagari"
        return "Helvetica"

    def _write_text(self, text: str, size: int = 11, bold: bool = False, new_x=None, new_y=None):
        """Write text using a Unicode-capable font."""
        font_name = self._get_font(bold)
        has_bold = bold and self._devanagari_available and DEVANAGARI_BOLD_FONT.exists()
        style = "B" if has_bold else ""
        self.set_font(font_name, style, size)
        kw = {}
        if new_x is not None:
            kw["new_x"] = new_x
        if new_y is not None:
            kw["new_y"] = new_y
        self.multi_cell(0, 8, text, **kw) if "\n" in text else self.cell(0, 8, text, **kw)

    def header(self):
        self.set_font(self._latin_font, "", 10)
        self.set_text_color(30, 58, 95)  # brand navy
        self.cell(
            0, 10, "HISAAB | Wage Record / Hisaab", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
        self.ln(2)
        self.set_draw_color(30, 58, 95)
        self.set_line_width(0.5)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(4)

    def footer(self):
        self.set_y(-20)
        self.set_font(self._latin_font, "", 8)
        self.set_text_color(128, 128, 128)
        self.multi_cell(0, 5, DISCLAIMER_EN[:200] + "...", align="C")


def generate_dispute_notice(
    worker_name: str,
    employer_name: str,
    total_earned: float,
    total_paid: float,
    work_entries: list[dict],
    language: str = "hi",
) -> bytes:
    """
    Generate a wage dispute notice PDF.
    Returns raw PDF bytes.

    Args:
        worker_name: Name of the worker
        employer_name: Name of the employer
        total_earned: Total wages earned (INR)
        total_paid: Total wages paid (INR)
        work_entries: List of {date, hours, amount} dicts
        language: "hi" | "mr" | "en"
    """
    if not _FPDF_AVAILABLE:
        raise RuntimeError("fpdf2 is not installed. Run: pip install fpdf2")

    pending = total_earned - total_paid
    today = datetime.now().strftime("%d %B %Y")

    pdf = HisaabPDF()
    pdf.set_margins(20, 25, 20)
    pdf.add_page()

    # Use Devanagari font for all text — it covers Latin + Devanagari
    font = pdf._get_font()

    # ── Title ─────────────────────────────────────────────────────────────
    pdf.set_font(font, "", 16)
    pdf.set_text_color(30, 58, 95)
    pdf.cell(
        0,
        12,
        "WAGE DISPUTE NOTICE / Mazaduri Vivad Suchna",
        align="C",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    # ── Hindi / Marathi body ──────────────────────────────────────────────
    if pdf._devanagari_available and language in ("hi", "mr"):
        if language == "mr":
            notice_devanagari = (
                f"महोदय/महोदया,\n\n"
                f"ही नोटीस आपणास कळवण्यासाठी आहे की मी आपल्याकडे केलेल्या "
                f"कामाची Rs.{total_earned:,.0f} इतकी मजुरी अद्याप पूर्णपणे "
                f"मिळालेली नाही.\n\n"
                f"एकूण कमाई: Rs.{total_earned:,.0f}\n"
                f"एकूण मिळालेले: Rs.{total_paid:,.0f}\n"
                f"थकबाकी रक्कम: Rs.{pending:,.0f}\n\n"
                f"कृपया ही रक्कम 15 दिवसांच्या आत द्यावी "
                f"(वेतन संहिता, 2019 अंतर्गत वेळेवर वेतन देय आहे)."
            )
        else:
            notice_devanagari = (
                f"महोदय/महोदया,\n\n"
                f"यह सूचना आपको इस बात से अवगत कराने के लिए है कि मेरे द्वारा "
                f"आपके यहाँ किए गए कार्य के बदले में Rs.{total_earned:,.0f} की मज़दूरी "
                f"अभी तक पूरी तरह नहीं चुकाई गई है।\n\n"
                f"कुल अर्जित: Rs.{total_earned:,.0f}\n"
                f"कुल प्राप्त: Rs.{total_paid:,.0f}\n"
                f"बकाया राशि: Rs.{pending:,.0f}\n\n"
                f"कृपया यह राशि 15 दिनों के भीतर चुकाएं "
                f"(वेतन संहिता, 2019 के अंतर्गत समय पर भुगतान अपेक्षित है)।"
            )
        pdf.set_font(font, "", 11)
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 8, notice_devanagari, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(4)

    # ── Date and parties ──────────────────────────────────────────────────
    pdf.set_font(font, "", 10)
    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 7, f"Date: {today}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    pdf.set_font(font, "", 10)
    pdf.cell(0, 7, f"From / Worker: {worker_name}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(font, "", 10)
    pdf.cell(0, 7, f"To / Employer: {employer_name}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    # ── English body ──────────────────────────────────────────────────────
    pdf.set_font(font, "", 11)
    notice_en = (
        f"Dear {employer_name},\n\n"
        f"This notice informs you that wages of INR {pending:,.0f} remain unpaid.\n\n"
        f"Total earned: INR {total_earned:,.2f}\n"
        f"Total paid:   INR {total_paid:,.2f}\n"
        f"Balance due:  INR {pending:,.2f}\n\n"
        f"Please settle within 15 days. Non-payment of earned wages violates the "
        f"Code on Wages, 2019 and may be referred to the appropriate Labour Authority."
    )
    pdf.multi_cell(0, 7, notice_en, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(6)

    # ── Work log table ────────────────────────────────────────────────────
    if work_entries:
        pdf.set_font(font, "", 10)
        pdf.set_fill_color(30, 58, 95)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(50, 8, "Date", border=1, fill=True)
        pdf.cell(30, 8, "Hours", border=1, fill=True)
        pdf.cell(50, 8, "Amount (INR)", border=1, fill=True)
        pdf.ln()
        pdf.set_text_color(0, 0, 0)
        for entry in work_entries[:20]:
            pdf.set_fill_color(245, 240, 232)
            pdf.cell(50, 7, str(entry.get("date", "")), border=1)
            pdf.cell(30, 7, str(entry.get("hours", "")), border=1)
            pdf.cell(50, 7, f"{entry.get('amount', 0):,.0f}", border=1)
            pdf.ln()
        pdf.ln(6)

    # ── Signature ─────────────────────────────────────────────────────────
    pdf.set_font(font, "", 11)
    pdf.cell(0, 7, "Worker signature: __________________", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 7, f"Name: {worker_name}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 7, f"Date: {today}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(8)

    # ── Disclaimer ────────────────────────────────────────────────────────
    pdf.set_draw_color(192, 57, 43)
    pdf.set_line_width(0.3)
    pdf.line(20, pdf.get_y(), 190, pdf.get_y())
    pdf.ln(3)
    if pdf._devanagari_available:
        pdf.set_font(font, "", 8)
        pdf.set_text_color(100, 100, 100)
        pdf.multi_cell(0, 5, DISCLAIMER_HI, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())


def generate_wage_receipt(
    worker_name: str,
    employer_name: str,
    amount: float,
    work_date: str,
    hours: float | None = None,
) -> bytes:
    """Generate a simple wage receipt PDF."""
    if not _FPDF_AVAILABLE:
        raise RuntimeError("fpdf2 is not installed")

    pdf = HisaabPDF()
    pdf.set_margins(20, 25, 20)
    pdf.add_page()

    font = pdf._get_font()

    pdf.set_font(font, "", 16)
    pdf.set_text_color(45, 125, 70)  # green
    pdf.cell(
        0, 12, "WAGE RECEIPT / Mazaduri Raseed", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT
    )
    pdf.ln(6)

    pdf.set_font(font, "", 11)
    pdf.set_text_color(0, 0, 0)
    rows = [
        ("Worker", worker_name),
        ("Employer", employer_name),
        ("Date", work_date),
        ("Hours", str(hours) if hours else "N/A"),
        ("Amount Paid (INR)", f"INR {amount:,.2f}"),
    ]
    for label, value in rows:
        pdf.set_font(font, "", 11)
        pdf.cell(70, 9, label + ":", border="B")
        pdf.set_font(font, "", 11)
        pdf.cell(0, 9, value, border="B", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())
