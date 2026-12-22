import argparse
import datetime
import os
import re
import sys
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    BooleanObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

SKILL_DIR = Path(__file__).resolve().parent.parent
RESOURCES_DIR = SKILL_DIR / "resources"

CONSENT_PRESETS = {
    "hoa_dao": RESOURCES_DIR / "consent_hoa_dao_blank.pdf",
    "aqp_khanh_nguyen": RESOURCES_DIR / "consent_aqp_khanh_nguyen_blank.pdf",
}

SOA_CHECKBOX_CMDS = {
    "PPO": "q 2.0 w 1 J 1 j 0 0 0 RG 51.5 533.0 m 56.5 527.0 l 66.0 540.0 l S Q",
    "HMO": "q 2.0 w 1 J 1 j 0 0 0 RG 51.5 452.5 m 56.5 446.5 l 66.0 459.5 l S Q",
    "PDP": "q 2.0 w 1 J 1 j 0 0 0 RG 51.5 343.5 m 56.5 337.5 l 66.0 350.5 l S Q",
    "DENTAL": "q 2.0 w 1 J 1 j 0 0 0 RG 51.5 255.5 m 56.5 249.5 l 66.0 262.5 l S Q",
    "MEDIGAP": "q 2.0 w 1 J 1 j 0 0 0 RG 51.5 210.0 m 56.5 204.0 l 66.0 217.0 l S Q",
}

DEFAULT_CONSENT_BOTTOM_Y = {
    0: [120.0, 104.5, 89.2, 58.2, 42.7],
    1: [275.7, 260.2, 244.7, 213.9, 198.4],
}


def escape_pdf_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def format_phone(raw_phone: str, include_country_code: bool) -> str:
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        core = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
        return f"+1 {core}" if include_country_code else core
    return raw_phone.strip()


def ensure_fxf1(page, writer: PdfWriter):
    res = page.get("/Resources")
    if res is None:
        res = DictionaryObject()
        page[NameObject("/Resources")] = res
    else:
        res = res.get_object()
    fonts = res.get("/Font")
    if fonts is None:
        fonts = DictionaryObject()
        res[NameObject("/Font")] = fonts
    else:
        fonts = fonts.get_object()
    if NameObject("/FXF1") not in fonts:
        helv = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        })
        fonts[NameObject("/FXF1")] = writer._add_object(helv)
    return fonts[NameObject("/FXF1")]


def append_content_stream(page, writer: PdfWriter, stream_obj: DecodedStreamObject):
    stream_ref = writer._add_object(stream_obj)
    contents = page.get("/Contents")
    if contents is None:
        page[NameObject("/Contents")] = ArrayObject([stream_ref])
    elif isinstance(contents, ArrayObject):
        contents.append(stream_ref)
    else:
        page[NameObject("/Contents")] = ArrayObject([contents, stream_ref])


def make_text_stream(items) -> DecodedStreamObject:
    lines = ["q", "0 0 0 rg"]
    for x, y, size, text in items:
        lines.append(f"BT /FXF1 {size} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({escape_pdf_str(text)}) Tj ET")
    lines.append("Q")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(lines).encode("latin-1", errors="replace"))
    return stream


def make_sig_widget(name: str, rect, page_ref) -> DictionaryObject:
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Sig"),
        NameObject("/T"): TextStringObject(name),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in rect]),
        NameObject("/F"): NumberObject(4),
        NameObject("/P"): page_ref,
        NameObject("/Ff"): NumberObject(0),
    })


def make_date_widget(name: str, rect, page_ref) -> DictionaryObject:
    js_action = DictionaryObject({
        NameObject("/S"): NameObject("/JavaScript"),
        NameObject("/JS"): TextStringObject('AFDate_FormatEx("mm-dd-yyyy");'),
    })
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Tx"),
        NameObject("/T"): TextStringObject(name),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in rect]),
        NameObject("/F"): NumberObject(4),
        NameObject("/DA"): TextStringObject("/FXF1 11 Tf 0 g"),
        NameObject("/AA"): DictionaryObject({NameObject("/F"): js_action}),
        NameObject("/P"): page_ref,
        NameObject("/Ff"): NumberObject(0),
    })


def attach_acroform(writer: PdfWriter, page_widgets, font_ref):
    all_refs = []
    for page, wrefs in page_widgets:
        annots = page.get("/Annots")
        if annots is None:
            page[NameObject("/Annots")] = ArrayObject(wrefs)
        else:
            annots_obj = annots.get_object()
            for ref in wrefs:
                annots_obj.append(ref)
        all_refs.extend(wrefs)

    dr = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/FXF1"): font_ref})})
    acroform = DictionaryObject({
        NameObject("/Fields"): ArrayObject(all_refs),
        NameObject("/NeedAppearances"): BooleanObject(True),
        NameObject("/DR"): dr,
        NameObject("/DA"): TextStringObject("/FXF1 11 Tf 0 g"),
    })
    writer._root_object[NameObject("/AcroForm")] = writer._add_object(acroform)


def detect_consent_coords(page, page_idx: int):
    top_underlines = []
    bottom_ys = []

    def visitor(text, cm, tm, font_dict, font_size):
        t = text.strip()
        if "_____" not in t:
            return
        x, y = float(tm[4]), float(tm[5])
        if y > 550:
            # Handle lines exported either as "I,  ____" or standalone "____"
            if t.startswith("I,"):
                top_underlines.append((x + 14.0, y))
            else:
                top_underlines.append((x, y))
        elif y < 310 and (x > 250 or "Date:" in t):
            if not any(abs(y - existing) < 3.0 for existing in bottom_ys):
                bottom_ys.append(y)

    page.extract_text(visitor_text=visitor)
    top_x, top_y = top_underlines[0] if top_underlines else (88.0 if page_idx == 0 else 90.0, 632.9)
    bottom_sorted = sorted(bottom_ys, reverse=True)
    if len(bottom_sorted) >= 5:
        ys = bottom_sorted[-5:]
    else:
        ys = DEFAULT_CONSENT_BOTTOM_Y.get(page_idx, DEFAULT_CONSENT_BOTTOM_Y[0])
    return (top_x, top_y), ys


def build_consent(args):
    src_path = Path(args.blank_pdf) if args.blank_pdf else CONSENT_PRESETS[args.preset]
    if not src_path.exists():
        raise FileNotFoundError(f"Blank Consent PDF not found: {src_path}")

    reader = PdfReader(str(src_path))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    phone_fmt = format_phone(args.phone, include_country_code=True)
    email = args.email.strip()
    name = args.name.strip()
    date_str = args.date.strip() if args.date else datetime.date.today().strftime("%m/%d/%Y")

    page_widgets = []
    font_ref = None
    for idx in range(min(2, len(writer.pages))):
        page = writer.pages[idx]
        fxf1 = ensure_fxf1(page, writer)
        if font_ref is None:
            font_ref = fxf1

        (top_x, top_y), (y_name, y_phone, y_email, y_sig, y_date) = detect_consent_coords(page, idx)
        items = [
            (top_x + 2.0, top_y + 2.6, 11, name),
            (298.0, y_name + 2.7, 11, name),
            (298.0, y_phone + 2.7, 11, phone_fmt),
            (298.0, y_email + 2.7, 11, email),
            (298.0, y_date + 2.7, 11, date_str),
        ]
        append_content_stream(page, writer, make_text_stream(items))

        page_ref = page.indirect_reference
        sig_ref = writer._add_object(make_sig_widget(f"Signature{idx + 1}", [297, y_sig - 0.5, 475, y_sig + 21.5], page_ref))
        page_widgets.append((page, [sig_ref]))

    attach_acroform(writer, page_widgets, font_ref)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        writer.write(f)

    vr = PdfReader(str(out_path))
    print(f"Wrote {out_path} ({out_path.stat().st_size} bytes)")
    print("Parsed AcroForm fields:", list((vr.get_fields() or {}).keys()))


def detect_soa_plan_type(plan_text: str, explicit_type: str) -> str:
    if explicit_type and explicit_type != "AUTO":
        return explicit_type
    upper = plan_text.upper()
    if "PPO" in upper:
        return "PPO"
    if "HMO" in upper:
        return "HMO"
    if "PDP" in upper or "RX" in upper:
        return "PDP"
    if "DENTAL" in upper or "VISION" in upper:
        return "DENTAL"
    if "MEDIGAP" in upper or "SUPPLEMENT" in upper:
        return "MEDIGAP"
    raise ValueError(
        "Cannot auto-detect SOA plan type (PPO/HMO/PDP/DENTAL/MEDIGAP) from --plan. "
        "Please pass --plan-type explicitly or include PPO/HMO/PDP in --plan."
    )


def split_plan_lines(plan: str, plan_line2: str):
    p1 = plan.strip()
    if plan_line2:
        return p1, plan_line2.strip()
    if len(p1) <= 44:
        return p1, ""
    m = re.search(r"\s+([HSR]\d{4}-\d{3}(?:-\d{3})?)", p1)
    if m and m.start() > 12:
        return p1[:m.start()].strip(), p1[m.start():].strip()
    split_idx = p1.rfind(" ", 0, 44)
    if split_idx > 12:
        return p1[:split_idx].strip(), p1[split_idx:].strip()
    return p1, ""


def build_soa(args):
    src_path = Path(args.blank_pdf) if args.blank_pdf else (RESOURCES_DIR / "soa_med136_blank.pdf")
    if not src_path.exists():
        raise FileNotFoundError(f"Blank SOA PDF not found: {src_path}")

    full_plan_str = f"{args.plan} {args.plan_line2 or ''}".strip()
    plan_type = detect_soa_plan_type(full_plan_str, args.plan_type)
    line1, line2 = split_plan_lines(args.plan, args.plan_line2)

    date_str = args.date.strip() if args.date else datetime.date.today().strftime("%m-%d-%Y")
    phone_fmt = format_phone(args.phone, include_country_code=False)

    reader = PdfReader(str(src_path))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    p1 = writer.pages[0]
    p2 = writer.pages[1]
    fxf1_p2 = ensure_fxf1(p2, writer)

    p1_stream = DecodedStreamObject()
    p1_stream.set_data(SOA_CHECKBOX_CMDS[plan_type].encode("latin-1"))
    append_content_stream(p1, writer, p1_stream)

    p2_items = [
        (82.0, 696.0, 11, args.name.strip()),
        (352.0, 696.0, 11, phone_fmt),
        (90.0, 668.5, 11, args.address.strip()),
        (114.0, 476.0, 11, args.agent_name.strip()),
        (384.0, 476.0, 11, args.agent_phone.strip()),
        (384.0, 446.5, 11, args.contact_method.strip()),
        (144.0, 417.0, 11, args.agent_name.strip()),
        (200.0, 358.0, 11, date_str),
    ]
    if line2:
        p2_items.append((284.0, 391.5, 10, line1))
        p2_items.append((284.0, 378.5, 10, line2))
    else:
        p2_items.append((284.0, 386.0, 10.5, line1))

    append_content_stream(p2, writer, make_text_stream(p2_items))

    p2_ref = p2.indirect_reference
    sig1_ref = writer._add_object(make_sig_widget("Signature1", [102, 628, 348, 651], p2_ref))
    date1_ref = writer._add_object(make_date_widget("SignatureDate", [446, 628, 566, 643], p2_ref))

    attach_acroform(writer, [(p2, [sig1_ref, date1_ref])], fxf1_p2)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        writer.write(f)

    vr = PdfReader(str(out_path))
    print(f"Wrote {out_path} ({out_path.stat().st_size} bytes) [SOA {plan_type}]")
    print("Parsed AcroForm fields:", list((vr.get_fields() or {}).keys()))


def main():
    parser = argparse.ArgumentParser(description="Build filled ACA Consent or Medicare SOA AcroForm PDFs for PandaDoc.")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_c = sub.add_parser("consent", help="Build 2-page ACA Consent Form PDF")
    p_c.add_argument("--name", required=True)
    p_c.add_argument("--phone", required=True)
    p_c.add_argument("--email", required=True)
    p_c.add_argument("--date", default="", help="Override printed date (default: today MM/DD/YYYY)")
    p_c.add_argument("--out", required=True)
    src_grp = p_c.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--blank-pdf", help="Path to uploaded blank Consent PDF")
    src_grp.add_argument("--preset", choices=sorted(CONSENT_PRESETS.keys()), help="Bundled blank Consent template")

    p_s = sub.add_parser("soa", help="Build 2-page Medicare SOA MED-136 PDF")
    p_s.add_argument("--name", required=True)
    p_s.add_argument("--phone", required=True)
    p_s.add_argument("--address", required=True)
    p_s.add_argument("--plan", required=True)
    p_s.add_argument("--plan-line2", default="")
    p_s.add_argument("--plan-type", choices=["AUTO", "PPO", "HMO", "PDP", "DENTAL", "MEDIGAP"], default="AUTO")
    p_s.add_argument("--agent-name", default="Phuc Trinh")
    p_s.add_argument("--agent-phone", default="281-872-6116")
    p_s.add_argument("--contact-method", default="Inbound Call")
    p_s.add_argument("--date", default="")
    p_s.add_argument("--blank-pdf", default="")
    p_s.add_argument("--out", required=True)

    args = parser.parse_args()
    if args.mode == "consent":
        build_consent(args)
    else:
        build_soa(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
