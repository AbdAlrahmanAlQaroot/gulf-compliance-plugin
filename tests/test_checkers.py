import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FX = ROOT / "tests" / "fixtures"
Z = ROOT / "skills" / "zatca-invoice-check" / "scripts"
P = ROOT / "skills" / "pint-ae-invoice-check" / "scripts"
I = ROOT / "skills" / "gulf-pii-inventory" / "scripts"
for d in (Z, P, I):
    sys.path.insert(0, str(d))

import check_zatca_invoice as z
import pint_ae_check as p
import pii_inventory as i

RULES = z.load_rules()
TODAY = date(2026, 12, 10)


def ids(path, **kw):
    return {f["rule_id"] for f in z.check_file(path, RULES, today=TODAY, **kw)}


class ZatcaTests(unittest.TestCase):
    def test_every_rule_has_check_and_back(self):
        self.assertEqual(set(RULES), set(z.CHECKS))

    def test_rules_have_sources(self):
        for r in RULES.values():
            self.assertTrue(r["source"] and r["spec_ref"] and r["title"])

    def test_valid_samples_pass(self):
        self.assertEqual(ids(FX / "zatca/valid_standard.xml"), set())
        self.assertEqual(ids(FX / "zatca/valid_simplified.xml"), set())

    def test_signing_stage_optional(self):
        self.assertEqual(ids(FX / "zatca/valid_simplified.xml", include_signing=True), {"BR-KSA-27", "BR-KSA-60"})

    def test_bad_vat(self):
        self.assertEqual(ids(FX / "zatca/bad_vat.xml"), {"BR-KSA-40"})

    def test_bad_type(self):
        self.assertIn("BR-KSA-06", ids(FX / "zatca/bad_type_code.xml"))

    def test_missing_pih(self):
        self.assertIn("BR-KSA-61", ids(FX / "zatca/missing_pih.xml"))

    def test_line_vat(self):
        self.assertIn("BR-KSA-50", ids(FX / "zatca/bad_line_vat.xml"))

    def test_future_date(self):
        self.assertIn("BR-KSA-04", ids(FX / "zatca/future_date.xml"))

    def test_bad_inputs(self):
        self.assertEqual(ids(FX / "zatca/not_invoice.xml"), {"XML-ROOT"})
        self.assertEqual(ids(FX / "zatca/doctype.xml"), {"XML-PARSE"})
        self.assertEqual(ids(FX / "zatca/malformed.xml"), {"XML-PARSE"})
        self.assertEqual(ids(FX / "zatca/nope.xml"), {"XML-PARSE"})

    def test_cli_exit_codes(self):
        script = str(Z / "check_zatca_invoice.py")
        run = lambda *a: subprocess.run([sys.executable, "-I", script, *a], capture_output=True, text=True)
        self.assertEqual(run(str(FX / "zatca/valid_standard.xml")).returncode, 0)
        self.assertEqual(run(str(FX / "zatca/bad_vat.xml")).returncode, 1)
        self.assertEqual(run(str(FX / "zatca/not_invoice.xml")).returncode, 2)
        out = run(str(FX / "zatca/bad_vat.xml"), "--json").stdout
        self.assertEqual(json.loads(out)[0]["findings"][0]["rule_id"], "BR-KSA-40")

    def test_markdown_report(self):
        with tempfile.TemporaryDirectory() as t:
            target = Path(t) / "r.md"
            z.main([str(FX / "zatca/bad_vat.xml"), "--markdown", str(target), "--today", "2026-12-10"])
            body = target.read_text()
            self.assertIn("BR-KSA-40", body)
            self.assertIn("Not an official validation", body)


class PintTests(unittest.TestCase):
    def setUp(self):
        self.fields = p.load_fields()

    def test_valid(self):
        self.assertEqual(p.run_checklist(FX / "pint/valid.xml", self.fields)["findings"], [])

    def test_invalid(self):
        found = {f["rule_id"] for f in p.run_checklist(FX / "pint/invalid.xml", self.fields)["findings"]}
        self.assertEqual(found, {"PINT-AE-F03", "PINT-AE-F07", "PINT-AE-F12"})

    def test_fake_cli(self):
        with tempfile.TemporaryDirectory() as t:
            cli = Path(t) / "uae-einvoice"
            cli.write_text('#!/bin/sh\necho \'{"valid":false,"findings":[{"rule":"ibr-002","severity":"FATAL","location":"/Invoice","message":"m","source":"SCHEMATRON"}]}\'\nexit 1\n')
            cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
            res = p.run_cli(str(cli), FX / "pint/valid.xml")
            self.assertEqual(res["mode"], "validator")
            self.assertEqual(res["findings"][0]["rule_id"], "ibr-002")
            self.assertEqual(res["findings"][0]["severity"], "error")

    def test_cli_failure(self):
        with tempfile.TemporaryDirectory() as t:
            cli = Path(t) / "uae-einvoice"
            cli.write_text("#!/bin/sh\necho boom >&2\nexit 2\n")
            cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
            self.assertTrue(p.run_cli(str(cli), FX / "pint/valid.xml")["fatal"])

    def test_real_cli_agrees_with_checklist(self):
        cli = p.find_cli() or p.find_cli(str(Path.home() / "projects/oss/uae-einvoice/uae-einvoice-cli/build/install/uae-einvoice/bin/uae-einvoice"))
        if not cli:
            self.skipTest("uae-einvoice CLI not available")
        probe = subprocess.run([cli, "validate", str(FX / "pint/valid.xml"), "--json"], capture_output=True, text=True)
        try:
            json.loads(probe.stdout)
        except ValueError:
            self.skipTest("uae-einvoice CLI not runnable (JDK 21 needed)")
        for name in ("valid.xml", "valid_credit_note.xml"):
            real = p.run_cli(cli, FX / "pint" / name)
            self.assertEqual(real["findings"], [], name)
            self.assertEqual(p.run_checklist(FX / "pint" / name, self.fields)["findings"], [], name)
        real = p.run_cli(cli, FX / "pint/invalid.xml")
        self.assertTrue([f for f in real["findings"] if f["severity"] == "error"])
        self.assertTrue(p.run_checklist(FX / "pint/invalid.xml", self.fields)["findings"])

    def test_type_480_requires_non_standard_categories(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "x.xml"
            f.write_text((FX / "pint/valid.xml").read_text().replace("<cbc:InvoiceTypeCode>380", "<cbc:InvoiceTypeCode>480"))
            found = {x["rule_id"] for x in p.run_checklist(f, self.fields)["findings"]}
            self.assertEqual(found, {"PINT-AE-F20"})

    def test_rule_counts_in_docs(self):
        n = len(RULES)
        for doc in (ROOT / "README.md", ROOT / "skills/zatca-invoice-check/SKILL.md"):
            self.assertIn(f"{n} BR-KSA", doc.read_text())

    def test_find_cli(self):
        self.assertIsNone(p.find_cli("/nonexistent/x"))

    def test_main_exit_codes(self):
        env = dict(os.environ, PATH="/usr/bin:/bin")
        env.pop("UAE_EINVOICE_CLI", None)
        script = str(P / "pint_ae_check.py")
        run = lambda f: subprocess.run([sys.executable, "-I", script, "--checklist-only", str(FX / f)], capture_output=True, text=True, env=env).returncode
        self.assertEqual(run("pint/valid.xml"), 0)
        self.assertEqual(run("pint/invalid.xml"), 1)
        self.assertEqual(run("zatca/not_invoice.xml"), 2)


class PiiTests(unittest.TestCase):
    def setUp(self):
        self.vocab = i.load_vocab()

    def test_tokens(self):
        self.assertEqual(i.tokens("civilId"), ["civil", "id"])
        self.assertEqual(i.tokens("EMIRATES_ID"), ["emirates", "id"])

    def test_scan(self):
        hits = i.scan(FX / "repo", self.vocab)
        names = {(h["file"], h["identifier"]) for h in hits}
        self.assertIn(("db/schema.sql", "civil_id"), names)
        self.assertIn(("db/schema.sql", "emirates_id"), names)
        self.assertIn(("src/Customer.kt", "nationalId"), names)
        self.assertIn(("src/Customer.kt", "mobileNumber"), names)
        self.assertFalse(any("node_modules" in h["file"] for h in hits))
        self.assertFalse(any(h["identifier"] == "status" for h in hits))

    def test_entity_filter(self):
        hits = i.scan(FX / "repo", self.vocab, {"KW_CIVIL_ID"})
        self.assertEqual({h["identifier"] for h in hits}, {"civil_id"})

    def test_report_disclaimer_and_no_verdict(self):
        body = i.render_markdown("x", i.scan(FX / "repo", self.vocab))
        self.assertIn("Not legal advice", body)
        self.assertNotIn("non-compliant", body.lower())


if __name__ == "__main__":
    unittest.main()
