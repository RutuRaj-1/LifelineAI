"""Normalize dates explicitly attached to clinical evidence."""
from dataclasses import dataclass
from datetime import date
import re


MONTHS = {
    name.lower(): number
    for number, name in enumerate(
        "January February March April May June July August September October November December".split(), 1
    )
}
MONTHS.update({name[:3]: number for name, number in list(MONTHS.items())})
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
YEAR = r"(?:19|20)\d{2}"
DATE_PATTERN = (
    rf"(?:{YEAR}-\d{{2}}-\d{{2}}|\d{{1,2}}[./-]\d{{1,2}}[./-]{YEAR}|"
    rf"\d{{1,2}} (?:{MONTH}) {YEAR}|(?:{MONTH}) {YEAR}|"
    rf"{YEAR}\s*[–—-]\s*{YEAR}|{YEAR}|last year|(?:six|\d{{1,2}}) months? ago)"
)


@dataclass(frozen=True)
class ClinicalDate:
    original: str
    start: str | None = None
    end: str | None = None
    precision: str = "UNDATED"
    approximate: bool = False


def normalize_clinical_date(value: str, report_date: str | None = None) -> ClinicalDate:
    raw = value.strip()
    text = raw.lower()
    approximate = bool(re.match(r"^(?:around|circa|approximately) ", text))
    text = re.sub(r"^(?:around|circa|approximately) ", "", text)
    try:
        match = re.fullmatch(rf"({YEAR})\s*[–—-]\s*({YEAR})", text)
        if match and match[1] <= match[2]:
            return ClinicalDate(raw, match[1], match[2], "YEAR_RANGE", approximate)
        if re.fullmatch(YEAR, text):
            return ClinicalDate(raw, text, precision="YEAR", approximate=approximate)
        if re.fullmatch(rf"{YEAR}-\d{{2}}-\d{{2}}", text):
            return ClinicalDate(raw, date.fromisoformat(text).isoformat(), precision="DAY", approximate=approximate)
        match = re.fullmatch(rf"(?:(\d{{1,2}}) )?({MONTH}) ({YEAR})", text)
        if match:
            year, month = int(match[3]), MONTHS[match[2]]
            if match[1]:
                day = date(year, month, int(match[1]))
                return ClinicalDate(raw, day.isoformat(), precision="DAY", approximate=approximate)
            return ClinicalDate(raw, f"{year:04d}-{month:02d}", precision="MONTH", approximate=approximate)
        match = re.fullmatch(rf"(\d{{1,2}})([./-])(\d{{1,2}})\2({YEAR})", text)
        if match and int(match[1]) > 12:
            day = date(int(match[4]), int(match[3]), int(match[1]))
            return ClinicalDate(raw, day.isoformat(), precision="DAY", approximate=approximate)
        if report_date:
            reference = date.fromisoformat(report_date)
            if text == "last year":
                return ClinicalDate(raw, str(reference.year - 1), precision="YEAR", approximate=True)
            match = re.fullmatch(r"(six|\d{1,2}) months? ago", text)
            if match:
                months = 6 if match[1] == "six" else int(match[1])
                year, month = divmod(reference.year * 12 + reference.month - 1 - months, 12)
                return ClinicalDate(raw, f"{year:04d}-{month + 1:02d}", precision="MONTH", approximate=True)
    except ValueError:
        pass
    return ClinicalDate(raw)
