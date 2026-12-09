import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
ROOTS = {
    "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice": "invoice",
    "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote": "credit-note",
}
FIELDS_FILE = Path(__file__).resolve().parent.parent / "rules" / "pint_ae_fields.json"
CLI_TIMEOUT = 300


def load_fields(path=FIELDS_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {f["id"]: f for f in data["fields"]}


def find_cli(explicit=None):
    candidate = explicit or os.environ.get("UAE_EINVOICE_CLI")
    if candidate:
        return candidate if Path(candidate).is_file() and os.access(candidate, os.X_OK) else None
    return shutil.which("uae-einvoice")


def text(base, path):
    node = base.find(path, NS)
    if node is None or node.text is None:
        return None
    value = node.text.strip()
    return value or None


def parse(path):
    raw = Path(path).read_bytes()
    if re.search(rb"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("DOCTYPE and ENTITY declarations are not accepted")
    return ET.fromstring(raw)


def checklist(root, kind):
    out = []

    def fail(rule_id, message):
        out.append((rule_id, message))

    if text(root, "cbc:CustomizationID") != "urn:peppol:pint:billing-1@ae-1":
        fail("PINT-AE-F01", f"CustomizationID is {text(root, 'cbc:CustomizationID')!r}")
    if text(root, "cbc:ProfileID") != "urn:peppol:bis:billing":
        fail("PINT-AE-F02", f"ProfileID is {text(root, 'cbc:ProfileID')!r}")
    pe = text(root, "cbc:ProfileExecutionID")
    if pe is None or not re.fullmatch(r"[01]{8}", pe):
        fail("PINT-AE-F03", f"ProfileExecutionID is {pe!r}")
    if text(root, "cbc:ID") is None:
        fail("PINT-AE-F04", "cbc:ID is missing")
    if text(root, "cbc:UUID") is None:
        fail("PINT-AE-F05", "cbc:UUID is missing")
    if text(root, "cbc:IssueDate") is None:
        fail("PINT-AE-F06", "cbc:IssueDate is missing")
    type_tag = "cbc:InvoiceTypeCode" if kind == "invoice" else "cbc:CreditNoteTypeCode"
    allowed = {"380", "480"} if kind == "invoice" else {"381", "81"}
    code = text(root, type_tag)
    if code not in allowed:
        fail("PINT-AE-F07", f"{type_tag} is {code!r}, expected one of {sorted(allowed)}")
    if text(root, "cbc:DocumentCurrencyCode") is None:
        fail("PINT-AE-F08", "cbc:DocumentCurrencyCode is missing")
    seller = root.find("cac:AccountingSupplierParty/cac:Party", NS)
    buyer = root.find("cac:AccountingCustomerParty/cac:Party", NS)
    if seller is None:
        fail("PINT-AE-F09", "AccountingSupplierParty is missing")
    else:
        ep = seller.find("cbc:EndpointID", NS)
        if ep is None or not (ep.text or "").strip() or not ep.get("schemeID"):
            fail("PINT-AE-F09", "seller EndpointID with schemeID is missing")
        if text(seller, "cac:PartyLegalEntity/cbc:RegistrationName") is None:
            fail("PINT-AE-F10", "seller RegistrationName is missing")
        trn = text(seller, "cac:PartyTaxScheme/cbc:CompanyID")
        if trn is None or not re.fullmatch(r"\d{15}", trn):
            fail("PINT-AE-F11", f"seller tax registration number is {trn!r}")
        addr = seller.find("cac:PostalAddress", NS)
        if addr is None:
            fail("PINT-AE-F12", "seller PostalAddress is missing")
        else:
            for path, label in [
                ("cbc:StreetName", "StreetName"),
                ("cbc:CityName", "CityName"),
                ("cbc:CountrySubentity", "CountrySubentity (emirate)"),
            ]:
                if text(addr, path) is None:
                    fail("PINT-AE-F12", f"seller address {label} is missing")
            country = text(addr, "cac:Country/cbc:IdentificationCode")
            if country is None:
                fail("PINT-AE-F12", "seller country code is missing")
    if buyer is None:
        fail("PINT-AE-F13", "AccountingCustomerParty is missing")
    else:
        if text(buyer, "cac:PartyLegalEntity/cbc:RegistrationName") is None:
            fail("PINT-AE-F13", "buyer RegistrationName is missing")
        addr = buyer.find("cac:PostalAddress", NS)
        if addr is None or text(addr, "cbc:CityName") is None or text(addr, "cac:Country/cbc:IdentificationCode") is None:
            fail("PINT-AE-F14", "buyer address needs CityName and Country/IdentificationCode")
    if text(root, "cac:TaxTotal/cbc:TaxAmount") is None:
        fail("PINT-AE-F15", "document TaxTotal/TaxAmount is missing")
    for name in ["LineExtensionAmount", "TaxExclusiveAmount", "TaxInclusiveAmount", "PayableAmount"]:
        if text(root, f"cac:LegalMonetaryTotal/cbc:{name}") is None:
            fail("PINT-AE-F16", f"LegalMonetaryTotal/{name} is missing")
    line_tag = "cac:InvoiceLine" if kind == "invoice" else "cac:CreditNoteLine"
    qty_tag = "cbc:InvoicedQuantity" if kind == "invoice" else "cbc:CreditedQuantity"
    lines = root.findall(line_tag, NS)
    if not lines:
        fail("PINT-AE-F17", f"no {line_tag} elements")
    for i, line in enumerate(lines, 1):
        for path, label in [
            ("cbc:ID", "ID"),
            (qty_tag, "quantity"),
            ("cbc:LineExtensionAmount", "LineExtensionAmount"),
            ("cac:Price/cbc:PriceAmount", "Price/PriceAmount"),
            ("cac:Item/cbc:Name", "Item/Name"),
            ("cac:Item/cac:ClassifiedTaxCategory/cbc:ID", "ClassifiedTaxCategory/ID"),
        ]:
            if text(line, path) is None:
                fail("PINT-AE-F17", f"line {i}: {label} is missing")
    for cat in root.findall("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:ID", NS):
        if (cat.text or "").strip() not in {"S", "E", "O", "AE", "Z", "N"}:
            fail("PINT-AE-F18", f"VAT category code {(cat.text or '').strip()!r}")
    if code in {"480", "81"}:
        cats = {(c.text or "").strip() for c in root.findall(".//cac:ClassifiedTaxCategory/cbc:ID", NS)}
        bad = sorted(cats - {"E", "O", "Z"})
        if bad:
            fail("PINT-AE-F20", f"type code {code} requires item VAT categories E, O or Z, found {bad}")
    if kind == "credit-note" and text(root, "cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID") is None:
        fail("PINT-AE-F19", "BillingReference/InvoiceDocumentReference/ID is missing")
    return out


def run_checklist(path, fields):
    try:
        root = parse(path)
    except (ET.ParseError, ValueError, OSError) as exc:
        return {"mode": "checklist", "fatal": True, "findings": [{"rule_id": "XML-PARSE", "severity": "error", "message": str(exc), "source": "input"}]}
    kind = ROOTS.get(root.tag)
    if kind is None:
        return {"mode": "checklist", "fatal": True, "findings": [{"rule_id": "XML-ROOT", "severity": "error", "message": f"root element is {root.tag}", "source": "input"}]}
    findings = []
    for rule_id, message in checklist(root, kind):
        meta = fields[rule_id]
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
    return {"mode": "checklist", "fatal": False, "findings": findings}


def run_cli(cli, path):
    try:
        proc = subprocess.run([cli, "validate", str(path), "--json"], capture_output=True, text=True, timeout=CLI_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"mode": "validator", "fatal": True, "findings": [{"rule_id": "CLI", "severity": "error", "message": str(exc), "source": "cli"}]}
    if proc.returncode not in (0, 1):
        message = (proc.stderr or proc.stdout).strip()[:500] or f"exit code {proc.returncode}"
        return {"mode": "validator", "fatal": True, "findings": [{"rule_id": "CLI", "severity": "error", "message": message, "source": "cli"}]}
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return {"mode": "validator", "fatal": True, "findings": [{"rule_id": "CLI", "severity": "error", "message": "validator output is not JSON", "source": "cli"}]}
    findings = [
        {
            "rule_id": f.get("rule", "?"),
            "severity": "error" if str(f.get("severity", "")).upper() in {"FATAL", "ERROR"} else "warning",
            "message": f"{f.get('message', '')} [{f.get('location', '')}]",
            "source": f.get("source", "validator"),
        }
        for f in data.get("findings", [])
    ]
    return {"mode": "validator", "fatal": False, "findings": findings}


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
    for file, res in results:
        errors = [f for f in res["findings"] if f["severity"] == "error"]
        lines.append(f"{file}: {'FAIL' if errors else 'PASS'} mode={res['mode']} ({len(res['findings'])} findings)")
        for f in res["findings"]:
            lines.append(f"  {f['severity'].upper()} {f['rule_id']}: {f['message']}")
    return "\n".join(lines)


def render_markdown(results):
    modes = sorted({r["mode"] for _, r in results})
    lines = [
        "# PINT-AE invoice check report",
        "",
        "Not an Accredited Service Provider check and not tax or legal advice.",
        "",
        f"Mode: {', '.join(modes)}",
    ]
    if "checklist" in modes:
        lines.append("")
        lines.append("Checklist mode ran for at least one file: official PINT-AE validation did not run for it.")
    lines.append("")
    for file, res in results:
        errors = [f for f in res["findings"] if f["severity"] == "error"]
        lines.append(f"## {file}")
        lines.append("")
        lines.append(f"Result: {'FAIL' if errors else 'PASS'} ({res['mode']}), {len(res['findings'])} findings")
        lines.append("")
        for f in res["findings"]:
            lines.append(f"- {f['rule_id']} ({f['severity']}): {f['message']}")
            if f.get("title"):
                lines.append(f"  - Field: {f['title']} [{f['spec_ref']}]")
                lines.append(f"  - Source: {f['source']}")
        if res["findings"]:
            lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check PINT-AE invoices with the uae-einvoice CLI or a field checklist")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--cli")
    ap.add_argument("--checklist-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", metavar="FILE")
    ap.add_argument("--fields", default=str(FIELDS_FILE))
    args = ap.parse_args(argv)
    try:
        fields = load_fields(args.fields)
    except (OSError, ValueError, KeyError) as exc:
        print(f"cannot read fields file: {exc}", file=sys.stderr)
        return 2
    cli = None if args.checklist_only else find_cli(args.cli)
    files = collect(args.paths)
    if not files:
        print("no XML files found", file=sys.stderr)
        return 2
    results = [(str(f), run_cli(cli, f) if cli else run_checklist(f, fields)) for f in files]
    if args.markdown:
        Path(args.markdown).write_text(render_markdown(results), encoding="utf-8")
    if args.json:
        print(json.dumps([{"file": f, **r} for f, r in results], indent=2, ensure_ascii=False))
    else:
        print(render_text(results))
    if any(r["fatal"] for _, r in results):
        return 2
    return 1 if any(f["severity"] == "error" for _, r in results for f in r["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
