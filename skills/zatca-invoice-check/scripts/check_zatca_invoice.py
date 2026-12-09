import argparse
import base64
import binascii
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
}
RULES_FILE = Path(__file__).resolve().parent.parent / "rules" / "zatca_rules.json"
CHECKS = {}
TOLERANCE = Decimal("0.011")


def rule(rule_id):
    def wrap(fn):
        CHECKS[rule_id] = fn
        return fn

    return wrap


def load_rules(path=RULES_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["rules"]}


def dec(text):
    try:
        return Decimal(text.strip())
    except (InvalidOperation, AttributeError):
        return None


class Doc:
    def __init__(self, root, today=None):
        self.root = root
        self.today = today or date.today()
        code = self.text("cbc:InvoiceTypeCode")
        self.type_code = code
        node = root.find("cbc:InvoiceTypeCode", NS)
        self.txn = (node.get("name") if node is not None else None) or ""
        self.supplier = root.find("cac:AccountingSupplierParty/cac:Party", NS)
        self.customer = root.find("cac:AccountingCustomerParty/cac:Party", NS)

    def text(self, path, base=None):
        node = (base if base is not None else self.root).find(path, NS)
        if node is None or node.text is None:
            return None
        value = node.text.strip()
        return value or None

    def nodes(self, path, base=None):
        return (base if base is not None else self.root).findall(path, NS)

    @property
    def subtype(self):
        return self.txn[:2]

    def flag(self, position):
        if len(self.txn) == 7 and self.txn[position - 1] in "01":
            return self.txn[position - 1] == "1"
        return None

    @property
    def standard(self):
        return self.subtype == "01"

    @property
    def simplified(self):
        return self.subtype == "02"


def party_text(doc, party, path):
    if party is None:
        return None
    return doc.text(path, party)


def seller_vat(doc):
    if doc.supplier is None:
        return None
    for ts in doc.nodes("cac:PartyTaxScheme", doc.supplier):
        value = doc.text("cbc:CompanyID", ts)
        if value:
            return value
    return None


def buyer_vat(doc):
    if doc.customer is None:
        return None
    for ts in doc.nodes("cac:PartyTaxScheme", doc.customer):
        value = doc.text("cbc:CompanyID", ts)
        if value:
            return value
    return None


def vat_shape_ok(value):
    return bool(re.fullmatch(r"3\d{13}3", value))


def required(doc, path):
    return doc.text(path) is not None


@rule("BR-02")
def br_02(doc):
    if not required(doc, "cbc:ID"):
        return ["cbc:ID is missing"]


@rule("BR-03")
def br_03(doc):
    if not required(doc, "cbc:IssueDate"):
        return ["cbc:IssueDate is missing"]


@rule("BR-05")
def br_05(doc):
    if not required(doc, "cbc:DocumentCurrencyCode"):
        return ["cbc:DocumentCurrencyCode is missing"]


@rule("BR-06")
def br_06(doc):
    if party_text(doc, doc.supplier, "cac:PartyLegalEntity/cbc:RegistrationName") is None:
        return ["seller cac:PartyLegalEntity/cbc:RegistrationName is missing"]


def line_sum(doc):
    total = Decimal(0)
    for line in doc.nodes("cac:InvoiceLine"):
        value = dec(doc.text("cbc:LineExtensionAmount", line) or "")
        if value is None:
            return None
        total += value
    return total


@rule("BR-CO-10")
def br_co_10(doc):
    stated = dec(doc.text("cac:LegalMonetaryTotal/cbc:LineExtensionAmount") or "")
    total = line_sum(doc)
    if stated is None or total is None:
        return ["LegalMonetaryTotal/LineExtensionAmount or a line amount is missing or not numeric"]
    if abs(stated - total) > TOLERANCE:
        return [f"LineExtensionAmount {stated} differs from sum of lines {total}"]


@rule("BR-CO-13")
def br_co_13(doc):
    base = "cac:LegalMonetaryTotal/"
    excl = dec(doc.text(base + "cbc:TaxExclusiveAmount") or "")
    total = line_sum(doc)
    if excl is None or total is None:
        return ["TaxExclusiveAmount or a line amount is missing or not numeric"]
    allow = dec(doc.text(base + "cbc:AllowanceTotalAmount") or "0") or Decimal(0)
    charge = dec(doc.text(base + "cbc:ChargeTotalAmount") or "0") or Decimal(0)
    expected = total - allow + charge
    if abs(excl - expected) > TOLERANCE:
        return [f"TaxExclusiveAmount {excl} differs from expected {expected}"]


def document_vat(doc):
    for tt in doc.nodes("cac:TaxTotal"):
        if doc.nodes("cac:TaxSubtotal", tt):
            return dec(doc.text("cbc:TaxAmount", tt) or "")
    return None


@rule("BR-CO-15")
def br_co_15(doc):
    incl = dec(doc.text("cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount") or "")
    excl = dec(doc.text("cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount") or "")
    vat = document_vat(doc)
    if incl is None or excl is None or vat is None:
        return ["TaxInclusiveAmount, TaxExclusiveAmount or the TaxTotal with TaxSubtotal is missing or not numeric"]
    if abs(incl - (excl + vat)) > TOLERANCE:
        return [f"TaxInclusiveAmount {incl} differs from {excl} + {vat}"]


@rule("BR-KSA-02")
def ksa_02(doc):
    if len(doc.txn) > 7:
        return [f"InvoiceTypeCode name has {len(doc.txn)} characters"]


@rule("BR-KSA-03")
def ksa_03(doc):
    value = doc.text("cbc:UUID")
    if value is None:
        return ["cbc:UUID is missing"]
    if len(value) > 36:
        return [f"cbc:UUID has {len(value)} characters"]


@rule("BR-KSA-04")
def ksa_04(doc):
    value = doc.text("cbc:IssueDate")
    if value is None:
        return None
    try:
        issued = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return [f"IssueDate {value} is not YYYY-MM-DD"]
    if issued > doc.today:
        return [f"IssueDate {value} is in the future"]


@rule("BR-KSA-05")
def ksa_05(doc):
    if doc.type_code not in {"388", "386", "383", "381"}:
        return [f"InvoiceTypeCode is {doc.type_code!r}"]


@rule("BR-KSA-06")
def ksa_06(doc):
    if not re.fullmatch(r"0[12][01]{5}", doc.txn):
        return [f"InvoiceTypeCode name is {doc.txn!r}"]


@rule("BR-KSA-07")
def ksa_07(doc):
    if doc.flag(5) and doc.flag(7):
        return ["export (position 5) and self-billed (position 7) are both 1"]


@rule("BR-KSA-08")
def ksa_08(doc):
    if doc.supplier is None:
        return ["AccountingSupplierParty is missing"]
    ids = doc.nodes("cac:PartyIdentification/cbc:ID", doc.supplier)
    if len(ids) != 1:
        return [f"{len(ids)} seller identification elements, expected 1"]
    node = ids[0]
    scheme = node.get("schemeID")
    value = (node.text or "").strip()
    out = []
    if scheme not in {"CRN", "MOM", "MLS", "SAG", "OTH"}:
        out.append(f"seller identification schemeID is {scheme!r}")
    if not re.fullmatch(r"[A-Za-z0-9]+", value):
        out.append("seller identification must be alphanumeric")
    return out


SELLER_ADDRESS = [
    ("cbc:StreetName", "StreetName"),
    ("cbc:BuildingNumber", "BuildingNumber"),
    ("cbc:PlotIdentification", "PlotIdentification (additional number)"),
    ("cbc:PostalZone", "PostalZone"),
    ("cbc:CityName", "CityName"),
    ("cbc:CitySubdivisionName", "CitySubdivisionName"),
    ("cac:Country/cbc:IdentificationCode", "Country/IdentificationCode"),
]


def seller_address(doc):
    if doc.supplier is None:
        return None
    return doc.supplier.find("cac:PostalAddress", NS)


@rule("BR-KSA-09")
def ksa_09(doc):
    addr = seller_address(doc)
    if addr is None:
        return ["seller PostalAddress is missing"]
    return [f"seller address {label} is missing" for path, label in SELLER_ADDRESS if doc.text(path, addr) is None]


@rule("BR-KSA-37")
def ksa_37(doc):
    addr = seller_address(doc)
    value = doc.text("cbc:BuildingNumber", addr) if addr is not None else None
    if value is not None and not re.fullmatch(r"\d{4}", value):
        return [f"seller BuildingNumber is {value!r}"]


@rule("BR-KSA-38")
def ksa_38(doc):
    addr = seller_address(doc)
    value = doc.text("cac:Country/cbc:IdentificationCode", addr) if addr is not None else None
    if value is not None and value != "SA":
        return [f"seller country code is {value!r}"]


@rule("BR-KSA-39")
def ksa_39(doc):
    if seller_vat(doc) is None:
        return ["seller PartyTaxScheme/CompanyID is missing"]


@rule("BR-KSA-40")
def ksa_40(doc):
    value = seller_vat(doc)
    if value is not None and not vat_shape_ok(value):
        return [f"seller VAT number {value!r} is not 15 digits starting and ending with 3"]


@rule("BR-KSA-64")
def ksa_64(doc):
    addr = seller_address(doc)
    value = doc.text("cbc:PlotIdentification", addr) if addr is not None else None
    if value is not None and not re.fullmatch(r"\d{4}", value):
        return [f"seller PlotIdentification is {value!r}"]


@rule("BR-KSA-66")
def ksa_66(doc):
    addr = seller_address(doc)
    value = doc.text("cbc:PostalZone", addr) if addr is not None else None
    if value is not None and not re.fullmatch(r"\d{5}", value):
        return [f"seller PostalZone is {value!r}"]


def buyer_address(doc):
    if doc.customer is None:
        return None
    return doc.customer.find("cac:PostalAddress", NS)


@rule("BR-KSA-10")
def ksa_10(doc):
    if not doc.standard:
        return None
    addr = buyer_address(doc)
    if addr is None:
        return ["buyer PostalAddress is missing"]
    paths = [
        ("cbc:StreetName", "StreetName"),
        ("cbc:CityName", "CityName"),
        ("cbc:PostalZone", "PostalZone"),
        ("cac:Country/cbc:IdentificationCode", "Country/IdentificationCode"),
    ]
    return [f"buyer address {label} is missing" for path, label in paths if doc.text(path, addr) is None]


@rule("BR-KSA-14")
def ksa_14(doc):
    if doc.customer is None:
        return None
    ids = doc.nodes("cac:PartyIdentification/cbc:ID", doc.customer)
    if not ids:
        return None
    out = []
    if len(ids) > 1:
        out.append(f"{len(ids)} buyer identification elements, expected 1")
    node = ids[0]
    if node.get("schemeID") not in {"NAT", "IQA", "PAS", "CRN", "MOM", "MLS", "SAG", "GCC", "OTH"}:
        out.append(f"buyer identification schemeID is {node.get('schemeID')!r}")
    if not re.fullmatch(r"[A-Za-z0-9]+", (node.text or "").strip()):
        out.append("buyer identification must be alphanumeric")
    return out


@rule("BR-KSA-44")
def ksa_44(doc):
    value = buyer_vat(doc)
    if value is not None and not doc.flag(5) and not vat_shape_ok(value):
        return [f"buyer VAT number {value!r} is not 15 digits starting and ending with 3"]


@rule("BR-KSA-46")
def ksa_46(doc):
    if doc.flag(5) and buyer_vat(doc) is not None:
        return ["export invoice carries a buyer VAT number"]


def exemption_codes(doc):
    return {
        (n.text or "").strip()
        for n in doc.nodes("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:TaxExemptionReasonCode")
    }


@rule("BR-KSA-49")
def ksa_49(doc):
    if not exemption_codes(doc) & {"VATEX-SA-EDU", "VATEX-SA-HEA"}:
        return None
    if doc.customer is None:
        return ["buyer is missing"]
    schemes = {n.get("schemeID") for n in doc.nodes("cac:PartyIdentification/cbc:ID", doc.customer)}
    if "NAT" not in schemes:
        return ["buyer identification with schemeID NAT is missing"]


def buyer_in_sa(doc):
    addr = buyer_address(doc)
    return addr is not None and doc.text("cac:Country/cbc:IdentificationCode", addr) == "SA"


@rule("BR-KSA-63")
def ksa_63(doc):
    if not buyer_in_sa(doc):
        return None
    addr = buyer_address(doc)
    return [f"buyer address {label} is missing" for path, label in SELLER_ADDRESS if doc.text(path, addr) is None]


@rule("BR-KSA-67")
def ksa_67(doc):
    if not buyer_in_sa(doc):
        return None
    value = doc.text("cbc:PostalZone", buyer_address(doc))
    if value is not None and not re.fullmatch(r"\d{5}", value):
        return [f"buyer PostalZone is {value!r}"]


def supply_dates(doc):
    return doc.text("cac:Delivery/cbc:ActualDeliveryDate"), doc.text("cac:Delivery/cbc:LatestDeliveryDate")


@rule("BR-KSA-15")
def ksa_15(doc):
    if doc.type_code == "388" and doc.standard and supply_dates(doc)[0] is None:
        return ["Delivery/ActualDeliveryDate is missing"]


@rule("BR-KSA-35")
def ksa_35(doc):
    start, end = supply_dates(doc)
    if end is not None and start is None:
        return ["LatestDeliveryDate exists without ActualDeliveryDate"]


@rule("BR-KSA-36")
def ksa_36(doc):
    start, end = supply_dates(doc)
    if start and end:
        try:
            if datetime.strptime(end, "%Y-%m-%d") <= datetime.strptime(start, "%Y-%m-%d"):
                return [f"LatestDeliveryDate {end} is not after ActualDeliveryDate {start}"]
        except ValueError:
            return ["supply dates are not YYYY-MM-DD"]


@rule("BR-KSA-16")
def ksa_16(doc):
    codes = [(n.text or "").strip() for n in doc.nodes("cac:PaymentMeans/cbc:PaymentMeansCode")]
    if not codes and doc.standard:
        return ["PaymentMeans/PaymentMeansCode is missing"]
    bad = [c for c in codes if c not in {"10", "30", "42", "48", "1"}]
    if bad:
        return [f"PaymentMeansCode {c!r} is not allowed" for c in bad]


@rule("BR-KSA-17")
def ksa_17(doc):
    if doc.type_code in {"381", "383"} and doc.text("cac:PaymentMeans/cbc:InstructionNote") is None:
        return ["PaymentMeans/InstructionNote (reason) is missing"]


@rule("BR-KSA-56")
def ksa_56(doc):
    if doc.type_code in {"381", "383"} and doc.text("cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID") is None:
        return ["BillingReference/InvoiceDocumentReference/ID is missing"]


def doc_ref(doc, name):
    for ref in doc.nodes("cac:AdditionalDocumentReference"):
        if doc.text("cbc:ID", ref) == name:
            return ref
    return None


@rule("BR-KSA-33")
def ksa_33(doc):
    ref = doc_ref(doc, "ICV")
    if ref is None or doc.text("cbc:UUID", ref) is None:
        return ["AdditionalDocumentReference ICV with cbc:UUID is missing"]


@rule("BR-KSA-34")
def ksa_34(doc):
    ref = doc_ref(doc, "ICV")
    value = doc.text("cbc:UUID", ref) if ref is not None else None
    if value is not None and not re.fullmatch(r"\d+", value):
        return [f"ICV value is {value!r}"]


def pih_value(doc):
    ref = doc_ref(doc, "PIH")
    if ref is None:
        return None
    return doc.text("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", ref)


@rule("BR-KSA-61")
def ksa_61(doc):
    if pih_value(doc) is None:
        return ["AdditionalDocumentReference PIH with EmbeddedDocumentBinaryObject is missing"]


@rule("BR-KSA-26")
def ksa_26(doc):
    value = pih_value(doc)
    if value is None:
        return None
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return ["PIH is not valid base64"]
    if len(raw) == 32:
        return None
    if len(raw) == 64 and re.fullmatch(rb"[0-9a-fA-F]{64}", raw):
        return None
    return [f"PIH decodes to {len(raw)} bytes, expected a 32 byte SHA-256 or its 64 character hex text"]


@rule("BR-KSA-68")
def ksa_68(doc):
    if not required(doc, "cbc:TaxCurrencyCode"):
        return ["cbc:TaxCurrencyCode is missing"]


@rule("BR-KSA-69")
def ksa_69(doc):
    out = []
    for cat in doc.nodes("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory"):
        if doc.text("cbc:ID", cat) == "Z":
            if doc.text("cbc:TaxExemptionReasonCode", cat) is None:
                out.append("Z category without TaxExemptionReasonCode")
            if doc.text("cbc:TaxExemptionReason", cat) is None:
                out.append("Z category without TaxExemptionReason")
    return out


def line_label(line, index):
    return f"line {doc_text(line) or index}"


def doc_text(line):
    node = line.find("cbc:ID", NS)
    return node.text.strip() if node is not None and node.text else None


def line_rate(doc, line):
    return dec(doc.text("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", line) or "")


@rule("BR-KSA-50")
def ksa_50(doc):
    out = []
    for i, line in enumerate(doc.nodes("cac:InvoiceLine"), 1):
        net = dec(doc.text("cbc:LineExtensionAmount", line) or "")
        rate = line_rate(doc, line)
        vat = dec(doc.text("cac:TaxTotal/cbc:TaxAmount", line) or "")
        if net is None or rate is None or vat is None:
            continue
        expected = net * rate / 100
        if abs(vat - expected) > TOLERANCE:
            out.append(f"{line_label(line, i)}: TaxAmount {vat}, expected {expected.quantize(Decimal('0.01'))}")
    return out


@rule("BR-KSA-51")
def ksa_51(doc):
    out = []
    for i, line in enumerate(doc.nodes("cac:InvoiceLine"), 1):
        net = dec(doc.text("cbc:LineExtensionAmount", line) or "")
        vat = dec(doc.text("cac:TaxTotal/cbc:TaxAmount", line) or "")
        rounded = dec(doc.text("cac:TaxTotal/cbc:RoundingAmount", line) or "")
        if net is None or vat is None or rounded is None:
            continue
        if abs(rounded - (net + vat)) > TOLERANCE:
            out.append(f"{line_label(line, i)}: RoundingAmount {rounded}, expected {net + vat}")
    return out


@rule("BR-KSA-52")
def ksa_52(doc):
    if not doc.standard:
        return None
    return [
        f"{line_label(line, i)}: TaxTotal/TaxAmount is missing"
        for i, line in enumerate(doc.nodes("cac:InvoiceLine"), 1)
        if doc.text("cac:TaxTotal/cbc:TaxAmount", line) is None
    ]


@rule("BR-KSA-53")
def ksa_53(doc):
    if not doc.standard:
        return None
    return [
        f"{line_label(line, i)}: TaxTotal/RoundingAmount is missing"
        for i, line in enumerate(doc.nodes("cac:InvoiceLine"), 1)
        if doc.text("cac:TaxTotal/cbc:RoundingAmount", line) is None
    ]


def qr_value(doc):
    ref = doc_ref(doc, "QR")
    if ref is None:
        return None
    return doc.text("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", ref)


@rule("BR-KSA-27")
def ksa_27(doc):
    value = qr_value(doc)
    if value is None:
        return ["AdditionalDocumentReference QR is missing"]
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return ["QR is not valid base64"]


@rule("BR-KSA-60")
def ksa_60(doc):
    if doc.simplified and doc.root.find("ext:UBLExtensions", NS) is None:
        return ["ext:UBLExtensions with the signature is missing"]


SIGNING_GROUP = "signing"


def parse(path):
    raw = Path(path).read_bytes()
    if re.search(rb"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("DOCTYPE and ENTITY declarations are not accepted")
    return ET.fromstring(raw)


def check_file(path, rules, include_signing=False, today=None):
    findings = []
    try:
        root = parse(path)
    except (ET.ParseError, ValueError, OSError) as exc:
        return [{"rule_id": "XML-PARSE", "severity": "error", "message": str(exc), "source": "input"}]
    if root.tag != "{%s}Invoice" % NS["inv"]:
        return [
            {
                "rule_id": "XML-ROOT",
                "severity": "error",
                "message": f"root element is {root.tag}, expected a UBL Invoice (ZATCA also uses Invoice for credit and debit notes)",
                "source": "input",
            }
        ]
    doc = Doc(root, today)
    for rule_id, meta in rules.items():
        if meta["group"] == SIGNING_GROUP and not include_signing:
            continue
        fn = CHECKS.get(rule_id)
        if fn is None:
            continue
        for message in fn(doc) or []:
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": meta["severity"],
                    "message": message,
                    "title": meta["title"],
                    "spec_ref": meta["spec_ref"],
                    "source": meta["source"],
                }
            )
    return findings


def collect(paths):
    files = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            files.extend(sorted(x for x in path.rglob("*.xml") if x.is_file()))
        else:
            files.append(path)
    return files


def render_text(results):
    lines = []
    for file, findings in results:
        errors = [f for f in findings if f["severity"] == "error"]
        lines.append(f"{file}: {'FAIL' if errors else 'PASS'} ({len(findings)} findings)")
        for f in findings:
            lines.append(f"  {f['severity'].upper()} {f['rule_id']}: {f['message']}")
    return "\n".join(lines)


def render_markdown(results, rules_file):
    lines = [
        "# ZATCA invoice check report",
        "",
        "Subset of ZATCA Phase 2 rules checked locally. Not an official validation and not tax or legal advice. Run the official ZATCA SDK before relying on any result.",
        "",
        f"Files checked: {len(results)}",
        f"Rules file: {rules_file}",
        "",
    ]
    for file, findings in results:
        errors = [f for f in findings if f["severity"] == "error"]
        lines.append(f"## {file}")
        lines.append("")
        lines.append(f"Result: {'FAIL' if errors else 'PASS'}, {len(findings)} findings")
        lines.append("")
        for f in findings:
            lines.append(f"- {f['rule_id']} ({f['severity']}): {f['message']}")
            if f.get("title"):
                lines.append(f"  - Rule: {f['title']} [{f['spec_ref']}]")
                lines.append(f"  - Source: {f['source']}")
        if findings:
            lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check ZATCA UBL invoice XML files against a subset of Phase 2 rules")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", metavar="FILE")
    ap.add_argument("--include-signing", action="store_true")
    ap.add_argument("--rules", default=str(RULES_FILE))
    ap.add_argument("--list-rules", action="store_true")
    ap.add_argument("--today")
    args = ap.parse_args(argv)
    try:
        rules = load_rules(args.rules)
    except (OSError, ValueError, KeyError) as exc:
        print(f"cannot read rules file: {exc}", file=sys.stderr)
        return 2
    if args.list_rules:
        for r in rules.values():
            print(f"{r['id']}\t{r['severity']}\t{r['group']}\t{r['title']}")
        return 0
    if not args.paths:
        ap.error("no input files")
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else None
    files = collect(args.paths)
    if not files:
        print("no XML files found", file=sys.stderr)
        return 2
    results = [(str(f), check_file(f, rules, args.include_signing, today)) for f in files]
    if args.markdown:
        Path(args.markdown).write_text(render_markdown(results, args.rules), encoding="utf-8")
    if args.json:
        print(json.dumps([{"file": f, "findings": x} for f, x in results], indent=2, ensure_ascii=False))
    else:
        print(render_text(results))
    unreadable = any(x and x[0]["rule_id"] in {"XML-PARSE", "XML-ROOT"} for _, x in results)
    if unreadable:
        return 2
    return 1 if any(f["severity"] == "error" for _, x in results for f in x) else 0


if __name__ == "__main__":
    sys.exit(main())
