#!/usr/bin/env python3
"""Deterministic ATS-compliance validation for resume.optimized.docx.

This is the "ATS Compliance Validator" of the pipeline — implemented as a script,
not an agent, so the optimizer's pre-flight self-check and final-qa's gate run the
EXACT same code and can never drift.

Usage:  python scripts/validate_docx.py onboarding/<slug>/resume.optimized.docx
Output: JSON report on stdout. Exit 0 = no errors (warnings allowed), 1 = errors.
Requires: python-docx  (pip show python-docx || pip install python-docx)
"""
import json
import re
import sys

REQUIRED_HEADERS = ["Professional Summary", "Work Experience", "Skills", "Education"]
OPTIONAL_HEADERS = ["Certifications"]
STANDARD_HEADERS = set(REQUIRED_HEADERS + OPTIONAL_HEADERS)
ALLOWED_FONTS = {"Calibri", "Arial", "Times New Roman"}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"(\+?\d[\d\s().-]{7,}\d)")
MMYYYY_RE = re.compile(r"\b(0?[1-9]|1[0-2])/\d{4}\b")
MONTHYEAR_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}\b"
)


def validate(path):
    report = {
        "file": path,
        "opened_ok": False,
        "tables_found": 0,
        "textboxes_found": 0,
        "drawings_found": 0,
        "contact_in_body": False,
        "contact_in_header_footer": False,
        "headers_found": [],
        "nonstandard_headers": [],
        "missing_required_headers": [],
        "non_ats_fonts": [],
        "date_formats_seen": {"MM/YYYY": 0, "Month YYYY": 0},
        "mixed_date_formats": False,
        "errors": [],
        "warnings": [],
    }

    try:
        from docx import Document
        from docx.oxml.ns import qn
    except ImportError:
        report["errors"].append("python-docx is not installed (pip install python-docx)")
        return report

    try:
        doc = Document(path)
        report["opened_ok"] = True
    except Exception as e:  # corrupt / unreadable -> automatic open ATS issue
        report["errors"].append(f"DOCX could not be opened: {e}")
        return report

    # --- tables ---
    report["tables_found"] = len(doc.tables)
    if doc.tables:
        report["errors"].append(
            f"{len(doc.tables)} table(s) present — breaks Workday/iCIMS/Taleo parsing"
        )

    # --- text boxes and drawing objects (XML scan; python-docx has no direct API) ---
    body = doc.element.body
    textboxes = body.findall(".//" + qn("w:txbxContent"))
    drawings = body.findall(".//" + qn("w:drawing"))
    report["textboxes_found"] = len(textboxes)
    report["drawings_found"] = len(drawings)
    if textboxes:
        report["errors"].append(
            f"{len(textboxes)} text box(es) present — breaks strict-tier parsing"
        )
    if drawings:
        report["errors"].append(
            f"{len(drawings)} drawing/image object(s) present — remove for strict-tier safety"
        )

    # --- header/footer contact leak ---
    for i, section in enumerate(doc.sections):
        blob = " ".join(
            p.text for p in list(section.header.paragraphs) + list(section.footer.paragraphs)
        )
        if EMAIL_RE.search(blob) or PHONE_RE.search(blob) or "linkedin" in blob.lower():
            report["contact_in_header_footer"] = True
            report["errors"].append(
                f"contact info in header/footer of section {i} — parsers frequently drop it"
            )

    paragraphs = [p for p in doc.paragraphs if p.text.strip()]
    full_text = "\n".join(p.text for p in paragraphs)

    # --- contact block in body (email within the first 6 non-empty lines) ---
    if any(EMAIL_RE.search(p.text) for p in paragraphs[:6]):
        report["contact_in_body"] = True
    else:
        report["errors"].append(
            "no email found in the first lines of the body — contact block missing or misplaced"
        )

    # --- section headers: Heading styles OR short, fully bold paragraphs ---
    def is_fully_bold(p):
        runs = [r for r in p.runs if r.text.strip()]
        return bool(runs) and all(r.bold for r in runs)

    for idx, p in enumerate(paragraphs):
        text = p.text.strip()
        styled_heading = p.style.name.startswith("Heading")
        bold_heading = (
            len(text) <= 40
            and is_fully_bold(p)
            and not any(ch.isdigit() for ch in text)  # excludes bold role+date lines
            and idx != 0  # first bold line is the candidate's name
        )
        if styled_heading or bold_heading:
            report["headers_found"].append(text)

    report["nonstandard_headers"] = [
        h for h in report["headers_found"] if h not in STANDARD_HEADERS
    ]
    if report["nonstandard_headers"]:
        report["warnings"].append(
            f"non-standard section headers: {report['nonstandard_headers']}"
        )
    report["missing_required_headers"] = [
        h for h in REQUIRED_HEADERS if h not in report["headers_found"]
    ]
    if report["missing_required_headers"]:
        report["errors"].append(
            f"missing required section headers: {report['missing_required_headers']}"
        )

    # --- fonts ---
    seen = set()
    for p in doc.paragraphs:
        for r in p.runs:
            if r.font.name and r.font.name not in ALLOWED_FONTS:
                seen.add(r.font.name)
    report["non_ats_fonts"] = sorted(seen)
    if seen:
        report["warnings"].append(f"non-ATS-safe font(s): {sorted(seen)}")

    # --- date format consistency ---
    report["date_formats_seen"]["MM/YYYY"] = len(MMYYYY_RE.findall(full_text))
    report["date_formats_seen"]["Month YYYY"] = len(MONTHYEAR_RE.findall(full_text))
    if all(v > 0 for v in report["date_formats_seen"].values()):
        report["mixed_date_formats"] = True
        report["warnings"].append(
            "mixed date formats (MM/YYYY and 'Month YYYY') — normalize to MM/YYYY"
        )

    return report


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python scripts/validate_docx.py <path-to-docx>", file=sys.stderr)
        sys.exit(2)
    result = validate(sys.argv[1])
    print(json.dumps(result, indent=2))
    sys.exit(1 if result["errors"] else 0)
