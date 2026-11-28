"""
Deterministic Python templates for spoken responses & Indian currency formatting.

Screen formatting uses exact Indian grouping (`₹1,50,000`).
Spoken formatting translates large amounts into natural Indian phrasing for Bulbul TTS.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal


def _lang_bucket(lang: str) -> str:
    val = (lang or "hi").lower()
    if val.startswith("mr"):
        return "mr"
    if val.startswith("en"):
        return "en"
    if val == "hi-mix":
        return "hi-mix"
    return "hi"


def format_inr_screen(amount: Decimal | int | float) -> str:
    """Format an amount with Indian digit grouping on screen, e.g. ₹1,50,000."""
    dec = Decimal(str(amount)).quantize(Decimal("0.01"))
    sign = "-" if dec < 0 else ""
    abs_dec = abs(dec)
    whole_str, frac_str = f"{abs_dec:.2f}".split(".")
    if len(whole_str) > 3:
        last3 = whole_str[-3:]
        rest = whole_str[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last3
    else:
        grouped = whole_str
    if frac_str == "00":
        return f"{sign}₹{grouped}"
    return f"{sign}₹{grouped}.{frac_str}"


def format_inr_spoken(amount: Decimal | int | float, lang: str = "hi") -> str:
    """
    Format rupee amounts naturally for Bulbul TTS in hi/mr/en/hi-mix using Indian grouping.
    E.g., 150000 -> "1 लाख 50 हजार रुपये" (hi/mr) or "1 lakh 50 thousand rupees" (en).
    """
    dec = abs(Decimal(str(amount)))
    whole = int(dec)
    b = _lang_bucket(lang)

    if b == "en":
        if whole >= 100_000:
            lakhs, rem = divmod(whole, 100_000)
            thousands = rem // 1_000
            parts = [f"{lakhs} lakh"]
            if thousands:
                parts.append(f"{thousands} thousand")
            if rem % 1_000:
                parts.append(str(rem % 1_000))
            return " ".join(parts) + " rupees"
        return f"{whole:,} rupees"

    # Devanagari / Hinglish phrasing tested cleanly with Bulbul v3 & v4-flash
    if b == "hi-mix":
        if whole >= 100_000:
            lakhs, rem = divmod(whole, 100_000)
            thousands = rem // 1_000
            parts = [f"{lakhs} lakh"]
            if thousands:
                parts.append(f"{thousands} hazaar")
            if rem % 1_000:
                parts.append(str(rem % 1_000))
            return " ".join(parts) + " rupaye"
        return f"{whole} rupaye"

    # hi and mr (Devanagari units sound clearest in Bulbul)
    if whole >= 100_000:
        lakhs, rem = divmod(whole, 100_000)
        thousands = rem // 1_000
        parts = [f"{lakhs} लाख"]
        if thousands:
            parts.append(f"{thousands} हजार")
        if rem % 1_000:
            parts.append(str(rem % 1_000))
        return " ".join(parts) + " रुपये"
    if whole >= 1_000 and whole % 1_000 != 0:
        th, rem = divmod(whole, 1_000)
        return f"{th} हजार {rem} रुपये"
    return f"{whole} रुपये"


def _fmt_date(d: date, lang: str) -> str:
    b = _lang_bucket(lang)
    if b == "en":
        return d.strftime("%d %b %Y")
    return d.strftime("%d-%m-%Y")


def readback_draft(
    *,
    lang: str,
    entry_type: str,
    employer_name: str,
    work_date: date,
    amount: Decimal,
    hours: Decimal | None = None,
    days: Decimal | None = None,
    date_flag: str | None = None,
    duplicate_warning: bool = False,
) -> str:
    """Deterministic spoken read-back for a proposed/corrected draft."""
    b = _lang_bucket(lang)
    amt_str = format_inr_spoken(amount, lang)
    date_str = _fmt_date(work_date, lang)

    dur = ""
    if hours is not None:
        h_clean = f"{hours.normalize():f}"
        dur = (
            f"{h_clean} घंटे, "
            if b == "hi"
            else f"{h_clean} तास, "
            if b == "mr"
            else f"{h_clean} hours, "
            if b == "en"
            else f"{h_clean} ghante, "
        )
    elif days is not None:
        d_clean = f"{days.normalize():f}"
        dur = (
            f"{d_clean} दिन, "
            if b == "hi"
            else f"{d_clean} दिवस, "
            if b == "mr"
            else f"{d_clean} days, "
            if b == "en"
            else f"{d_clean} din, "
        )

    prefix_warn = ""
    if duplicate_warning:
        prefix_warn += {
            "hi": "इस तारीख़ की ऐसी ही एंट्री पहले से है। ",
            "mr": "या तारखेची अशीच नोंद आधीपासून आहे. ",
            "en": "A similar entry already exists for this date. ",
            "hi-mix": "Is tarikh ki aisi entry pehle se hai. ",
        }[b]
    if date_flag == "future_date":
        prefix_warn += {
            "hi": "ध्यान दें, यह आगे की तारीख़ है। ",
            "mr": "लक्ष द्या, ही पुढची तारीख आहे. ",
            "en": "Note, this is a future date. ",
            "hi-mix": "Dhyan dein, yeh aage ki tarikh hai. ",
        }[b]
    elif date_flag == "older_than_60_days":
        prefix_warn += {
            "hi": "ध्यान दें, यह 60 दिन से पुरानी तारीख़ है। ",
            "mr": "लक्ष द्या, ही 60 दिवसांपेक्षा जुनी तारीख आहे. ",
            "en": "Note, this date is over 60 days old. ",
            "hi-mix": "Dhyan dein, yeh 60 din se purani tarikh hai. ",
        }[b]

    if entry_type == "payment":
        body = {
            "hi": f"{employer_name} से {date_str} को {amt_str} मिले — क्या यह सही है?",
            "mr": f"{employer_name} कडून {date_str} ला {amt_str} मिळाले — हे बरोबर आहे का?",
            "en": f"Received {amt_str} from {employer_name} on {date_str} — is this correct?",
            "hi-mix": f"{employer_name} se {date_str} ko {amt_str} mile — kya yeh sahi hai?",
        }[b]
    elif entry_type == "opening_balance":
        body = {
            "hi": f"{employer_name} पर पुराना बकाया {amt_str} दर्ज करूँ — क्या यह सही है?",
            "mr": f"{employer_name} कडे जुनी बाकी {amt_str} नोंदवू का?",
            "en": f"Record opening dues of {amt_str} for {employer_name} — is this correct?",
            "hi-mix": f"{employer_name} par purana baaki {amt_str} likhun — kya yeh sahi hai?",
        }[b]
    elif entry_type == "adjustment":
        body = {
            "hi": f"{employer_name} का हिसाब सुधारकर {amt_str} का एडजस्टमेंट लिखूँ — क्या यह सही है?",
            "mr": f"{employer_name} चा हिशोब जुळवून {amt_str} चा बदल नोंदवू का?",
            "en": f"Add a balance adjustment of {amt_str} for {employer_name} — is this correct?",
            "hi-mix": f"{employer_name} ka hisaab adjust karke {amt_str} likhun — sahi hai?",
        }[b]
    else:
        body = {
            "hi": f"{employer_name} के लिए {date_str} को {dur}{amt_str} — क्या यह सही है?",
            "mr": f"{employer_name} कडे {date_str} ला {dur}{amt_str} — हे बरोबर आहे का?",
            "en": f"{employer_name} on {date_str}: {dur}{amt_str} — is this correct?",
            "hi-mix": f"{employer_name} ke liye {date_str} ko {dur}{amt_str} — kya yeh sahi hai?",
        }[b]

    return (prefix_warn + body).strip()


def confirmed_speech(lang: str, employer_name: str, pending_after: Decimal) -> str:
    b = _lang_bucket(lang)
    pend_str = format_inr_spoken(pending_after, lang)
    return {
        "hi": f"लिख लिया। अब {employer_name} का कुल बकाया {pend_str} है।",
        "mr": f"नोंदवले. आता {employer_name} कडे एकूण बाकी {pend_str} आहे.",
        "en": f"Saved. Total pending from {employer_name} is now {pend_str}.",
        "hi-mix": f"Save kar diya. Ab {employer_name} ka total baaki {pend_str} hai.",
    }[b]


def dues_speech(
    *,
    lang: str,
    employer_name: str | None,
    earned: Decimal,
    paid: Decimal,
    pending: Decimal,
    period_key: str,
) -> str:
    b = _lang_bucket(lang)
    e_s = format_inr_spoken(earned, lang)
    p_s = format_inr_spoken(paid, lang)
    pend_s = format_inr_spoken(pending, lang)

    if employer_name:
        if period_key == "this_month":
            return {
                "hi": f"इस महीने {employer_name} के यहाँ {e_s} में से {p_s} मिले, {pend_s} बाकी हैं।",
                "mr": f"या महिन्यात {employer_name} कडे {e_s} पैकी {p_s} मिळाले, {pend_s} बाकी आहेत.",
                "en": (
                    f"This month with {employer_name}: "
                    f"earned {e_s}, paid {p_s}, pending {pend_s}."
                ),
                "hi-mix": (
                    f"Is mahine {employer_name} ke yahan {e_s} mein se "
                    f"{p_s} mile, {pend_s} baaki hain."
                ),
            }[b]
        return {
            "hi": f"{employer_name} के यहाँ कुल {e_s} में से {p_s} मिले, {pend_s} बाकी हैं।",
            "mr": f"{employer_name} कडे एकूण {e_s} पैकी {p_s} मिळाले, {pend_s} बाकी आहेत.",
            "en": f"With {employer_name}: total {e_s}, paid {p_s}, pending {pend_s}.",
            "hi-mix": (
                f"{employer_name} ke yahan total {e_s} mein se {p_s} mile, {pend_s} baaki hain."
            ),
        }[b]

    return {
        "hi": f"सभी मालिकों पर कुल कमाई {e_s}, मिला {p_s}, और बाकी {pend_s} है।",
        "mr": f"सर्व मालकांकडे एकूण कमाई {e_s}, मिळाले {p_s}, आणि बाकी {pend_s} आहे.",
        "en": f"Across all employers: earned {e_s}, received {p_s}, total pending {pend_s}.",
        "hi-mix": f"Sabhi employers par total {e_s}, mila {p_s}, aur baaki {pend_s} hai.",
    }[b]


def balance_mismatch_speech(
    *,
    lang: str,
    employer_name: str,
    db_pending: Decimal,
    stated_balance: Decimal,
    diff: Decimal,
) -> str:
    b = _lang_bucket(lang)
    db_s = format_inr_spoken(db_pending, lang)
    st_s = format_inr_spoken(stated_balance, lang)
    diff_s = format_inr_spoken(abs(diff), lang)
    return {
        "hi": (
            f"रिकॉर्ड में {employer_name} का बाकी {db_s} दिख रहा है, "
            f"पर आपने {st_s} कहा। क्या {diff_s} का सुधार लिखूँ?"
        ),
        "mr": (
            f"नोंदीत {employer_name} कडे {db_s} बाकी दिसत आहे, "
            f"पण तुम्ही {st_s} सांगितले. {diff_s} चा बदल नोंदवू का?"
        ),
        "en": (
            f"Records show {db_s} pending for {employer_name}, "
            f"not {st_s}. Should I log a {diff_s} adjustment?"
        ),
        "hi-mix": (
            f"Record mein {employer_name} ka baaki {db_s} hai, "
            f"par aapne {st_s} kaha. Kya {diff_s} ka adjustment likhun?"
        ),
    }[b]
