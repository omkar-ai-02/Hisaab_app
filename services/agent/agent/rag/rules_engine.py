"""
Deterministic Scheme Eligibility Rules Engine (Phase 4).

Reads `kb/rules/schemes_rules.json` (with fallback to bundled `agent/kb_data/rules/`).
Zero LLM calls: takes structured slots -> returns ranked outcomes (`likely_eligible`,
`may_eligible`, `not_eligible`) + next targeted follow-up question in hi/mr/en/hi-mix.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

EligibilityStatus = Literal["likely_eligible", "may_eligible", "not_eligible"]

_OCCUPATION_ALIASES: dict[str, str] = {
    "domestic": "domestic",
    "maid": "domestic",
    "cook": "domestic",
    "househelp": "domestic",
    "gharelu": "domestic",
    "घरेलू": "domestic",
    "घरकाम": "domestic",
    "construction": "construction",
    "majdoor": "construction",
    "mason": "construction",
    "carpenter": "construction",
    "plumber": "construction",
    "painter": "construction",
    "nirman": "construction",
    "बांधकाम": "construction",
    "निर्माण": "construction",
    "street_vendor": "street_vendor",
    "vendor": "street_vendor",
    "hawker": "street_vendor",
    "thela": "street_vendor",
    "फेरीवाला": "street_vendor",
    "gig": "gig",
    "delivery": "delivery",
    "driver": "gig",
    "agriculture": "agriculture",
    "farmer": "agriculture",
    "khet": "agriculture",
    "tailoring": "tailoring",
    "unorganized": "unorganized",
    "asangatit": "unorganized",
}


def resolve_kb_path(*rel: str) -> Path:
    """Resolve KB path from repo root first, falling back to bundled agent/kb_data."""
    repo_candidate = Path(__file__).resolve().parents[4] / "kb" / Path(*rel)
    if repo_candidate.exists():
        return repo_candidate
    bundled = Path(__file__).resolve().parent.parent / "kb_data" / Path(*rel)
    if bundled.exists():
        return bundled
    return repo_candidate


@lru_cache(maxsize=1)
def load_rules() -> dict:
    p = resolve_kb_path("rules", "schemes_rules.json")
    return json.loads(p.read_text(encoding="utf-8"))


def normalize_occupation(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    low = raw.strip().lower()
    for k, v in _OCCUPATION_ALIASES.items():
        if k in low:
            return v
    return "unorganized"


@dataclass
class EligibilityInput:
    age: int | None = None
    monthly_income: float | None = None
    occupation: str | None = None
    state: str | None = None
    epfo_esic_nps_member: bool | None = None
    tax_payer: bool | None = None
    has_bank_aadhaar: bool | None = None
    bocw_days_worked: int | None = None
    secc_listed: bool | None = None


@dataclass
class SchemeMatch:
    scheme_id: str
    scheme_name: str
    status: EligibilityStatus
    reason_en: str
    reason_hi: str
    reason_mr: str
    missing_slots: list[str]
    official_portal: str
    helpline: str
    last_verified: str
    verified: bool


@dataclass
class EligibilityOutcome:
    results: list[SchemeMatch] = field(default_factory=list)
    next_question_slot: str | None = None
    next_question_text: dict[str, str] = field(default_factory=dict)


_QUESTION_TEMPLATES: dict[str, dict[str, str]] = {
    "age": {
        "hi": "आपकी उम्र कितने साल है?",
        "mr": "तुमचे वय किती वर्षे आहे?",
        "en": "What is your age in years?",
        "hi-mix": "Aapki umar kitni saal hai?",
    },
    "occupation": {
        "hi": "आप किस तरह का काम करते हैं — जैसे घरेलू, निर्माण, डिलीवरी या फेरी?",
        "mr": "तुम्ही कोणते काम करता — घरकाम, बांधकाम, डिलिव्हरी की फेरीवाले?",
        "en": "What type of work do you do — domestic, construction, street vending, or gig?",
        "hi-mix": "Aap kis tarah ka kaam karte hain — domestic, construction, ya delivery?",
    },
    "monthly_income": {
        "hi": "आपकी महीने की अनुमानित कमाई कितनी रुपये है?",
        "mr": "तुमची महिन्याची अंदाजे कमाई किती रुपये आहे?",
        "en": "Roughly how much is your monthly income in rupees?",
        "hi-mix": "Aapki monthly income kitni hai?",
    },
    "epfo_esic_nps_member": {
        "hi": "क्या आपका PF (EPFO), ESIC या सरकारी NPS कटता है?",
        "mr": "तुमचे PF (EPFO), ESIC किंवा सरकारी NPS कापले जाते का?",
        "en": "Are you covered under EPFO, ESIC, or government NPS?",
        "hi-mix": "Kya aapka PF (EPFO), ESIC, ya sarkari NPS katta hai?",
    },
    "bocw_days_worked": {
        "hi": "पिछले 12 महीनों में आपने लगभग कितने दिन निर्माण कार्य किया है?",
        "mr": "मागील 12 महिन्यांत तुम्ही साधारण किती दिवस बांधकाम केले आहे?",
        "en": "About how many days did you do construction work in the last 12 months?",
        "hi-mix": "Pichle 12 mahine mein kitne din construction work kiya?",
    },
    "has_bank_aadhaar": {
        "hi": "क्या आपके पास आधार और अपना बचत बैंक खाता है?",
        "mr": "तुमच्याकडे आधार कार्ड आणि स्वतःचे बँक खाते आहे का?",
        "en": "Do you have Aadhaar and an active savings bank account?",
        "hi-mix": "Kya aapke paas Aadhaar aur bank account hai?",
    },
}


def evaluate_eligibility(inp: EligibilityInput) -> EligibilityOutcome:
    """Evaluate all loaded schemes deterministically against user-supplied slots."""
    data = load_rules()
    occ = normalize_occupation(inp.occupation)
    matches: list[SchemeMatch] = []
    missing_counter: dict[str, int] = {}

    for sc in data["schemes"]:
        sid = sc["id"]
        sname = sc["name"]
        disq_reasons: list[tuple[str, str, str]] = []
        missing: list[str] = []

        # Occupation check
        allowed_occs = sc.get("occupations_allowed") or ["any"]
        if "any" not in allowed_occs:
            if occ is None:
                missing.append("occupation")
            elif occ not in allowed_occs:
                disq_reasons.append(
                    (
                        f"Requires {allowed_occs[0]} work.",
                        "यह योजना केवल संबंधित कामगारों के लिए है।",
                        "ही योजना फक्त संबंधित कामगारांसाठी आहे.",
                    )
                )

        # Age check
        min_a = int(sc.get("min_age", 0))
        max_a = int(sc.get("max_age", 120))
        if inp.age is None:
            if sid != "ayushman_bharat":
                missing.append("age")
        else:
            if inp.age < min_a or inp.age > max_a:
                disq_reasons.append(
                    (
                        f"Age limit is {min_a}–{max_a} years (you said {inp.age}).",
                        f"उम्र सीमा {min_a} से {max_a} साल है।",
                        f"वयोमर्यादा {min_a} ते {max_a} वर्षे आहे.",
                    )
                )

        # Exclusions: EPFO/ESIC/NPS & income-tax payer
        if sc.get("excludes_epfo_esic_nps"):
            if inp.epfo_esic_nps_member is True:
                disq_reasons.append(
                    (
                        "EPFO, ESIC, and government NPS members are excluded.",
                        "EPFO, ESIC या NPS सदस्य पात्र नहीं हैं।",
                        "EPFO, ESIC किंवा NPS सदस्य पात्र नाहीत.",
                    )
                )
            elif inp.epfo_esic_nps_member is None:
                missing.append("epfo_esic_nps_member")

        if sc.get("excludes_tax_payer") and inp.tax_payer is True:
            disq_reasons.append(
                (
                    "Income-tax payers are excluded.",
                    "आयकर दाता पात्र नहीं हैं।",
                    "आयकर दाते पात्र नाहीत.",
                )
            )

        # Monthly income ceiling (e.g. PM-SYM <= 15,000)
        cap = sc.get("monthly_income_max")
        if cap is not None:
            if inp.monthly_income is None:
                missing.append("monthly_income")
            elif inp.monthly_income > float(cap):
                disq_reasons.append(
                    (
                        f"Monthly income limit is ₹{cap:,} or less.",
                        f"मासिक आय सीमा ₹{cap:,} या उससे कम है।",
                        f"मासिक उत्पन्न मर्यादा ₹{cap:,} किंवा कमी आहे.",
                    )
                )

        # BOCW 90-day construction work rule
        bocw_days = sc.get("bocw_min_days")
        if bocw_days is not None and (occ == "construction" or occ is None):
            if inp.bocw_days_worked is None:
                if occ == "construction":
                    missing.append("bocw_days_worked")
            elif inp.bocw_days_worked < int(bocw_days):
                disq_reasons.append(
                    (
                        f"Requires at least {bocw_days} construction days in the past 12 months.",
                        f"पिछले 12 महीनों में कम से कम {bocw_days} दिन निर्माण कार्य जरूरी है।",
                        f"मागील 12 महिन्यांत किमान {bocw_days} दिवस बांधकाम आवश्यक आहे.",
                    )
                )

        # Bank + Aadhaar check
        if sc.get("requires_bank_aadhaar"):
            if inp.has_bank_aadhaar is False:
                disq_reasons.append(
                    (
                        "Savings bank account and Aadhaar are needed.",
                        "बचत बैंक खाता और आधार जरूरी है।",
                        "बचत बँक खाते आणि आधार आवश्यक आहे.",
                    )
                )
            elif inp.has_bank_aadhaar is None and sid in ("pmjjby", "pmsby"):
                missing.append("has_bank_aadhaar")

        # Special PM-JAY rule: universal 70+ vs SECC under-70
        if sid == "ayushman_bharat":
            if inp.age is not None and inp.age >= int(sc.get("universal_senior_age", 70)):
                status: EligibilityStatus = "likely_eligible"
                r_en = "Senior citizens aged 70+ qualify regardless of income (up to ₹5L cover)."
                r_hi = "70 साल या अधिक आयु के सभी बुजुर्ग ₹5 लाख कवर के पात्र हैं।"
                r_mr = "70 वर्षांवरील सर्व ज्येष्ठ नागरिक ₹5 लाख कवचसाठी पात्र आहेत."
            elif inp.secc_listed is True:
                status = "likely_eligible"
                r_en = "Family qualifies under SECC PM-JAY criteria (up to ₹5L/family/year)."
                r_hi = "SECC सूची के अनुसार आपका परिवार पात्र है।"
                r_mr = "SECC यादीनुसार तुमचे कुटुंब पात्र आहे."
            else:
                status = "may_eligible"
                missing = list(dict.fromkeys([*missing, "secc_listed"]))
                r_en = "May qualify if family is in SECC list (check pmjay.gov.in with Aadhaar)."
                r_hi = "यदि परिवार SECC सूची में है तो पात्र हो सकते हैं (pmjay.gov.in जांचें)।"
                r_mr = "कुटुंब SECC यादीत असल्यास पात्र असू शकता (pmjay.gov.in तपासा)."
        elif disq_reasons:
            status = "not_eligible"
            r_en, r_hi, r_mr = disq_reasons[0]
        elif missing:
            status = "may_eligible"
            r_en = f"Needs confirmation on: {', '.join(missing)}."
            r_hi = "बाकी जानकारी मिलने पर सटीक पात्रता स्पष्ट होगी।"
            r_mr = "उरलेली माहिती मिळाल्यावर नेमकी पात्रता स्पष्ट होईल."
        else:
            status = "likely_eligible"
            r_en = "All key official criteria matched. Confirm at CSC or the official portal."
            r_hi = "मुख्य सरकारी शर्तें पूरी हैं। CSC या आधिकारिक पोर्टल पर पुष्टि करें।"
            r_mr = "मुख्य सरकारी अटी पूर्ण आहेत. CSC किंवा अधिकृत पोर्टलवर खात्री करा."

        for m in missing:
            if m in _QUESTION_TEMPLATES and status != "not_eligible":
                missing_counter[m] = missing_counter.get(m, 0) + 1

        matches.append(
            SchemeMatch(
                scheme_id=sid,
                scheme_name=sname,
                status=status,
                reason_en=r_en,
                reason_hi=r_hi,
                reason_mr=r_mr,
                missing_slots=missing,
                official_portal=sc["official_portal"],
                helpline=sc["helpline"],
                last_verified=sc["last_verified"],
                verified=bool(sc.get("verified", True)),
            )
        )

    order = {"likely_eligible": 0, "may_eligible": 1, "not_eligible": 2}
    matches.sort(key=lambda m: (order[m.status], len(m.missing_slots)))

    # Pick highest-impact next follow-up question
    next_slot: str | None = None
    if missing_counter:
        priority = [
            "age",
            "occupation",
            "monthly_income",
            "epfo_esic_nps_member",
            "bocw_days_worked",
            "has_bank_aadhaar",
        ]
        for slot in priority:
            if slot in missing_counter:
                next_slot = slot
                break

    q_texts = _QUESTION_TEMPLATES.get(next_slot, {}) if next_slot else {}
    return EligibilityOutcome(
        results=matches,
        next_question_slot=next_slot,
        next_question_text=q_texts,
    )
