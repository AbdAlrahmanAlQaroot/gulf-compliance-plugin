---
name: zatca-invoice-check
description: Check a repository's sample or generated ZATCA (Saudi e-invoicing, Fatoora Phase 2) UBL invoice XML files for required fields and key BR-KSA rules, and write a markdown report. Use when the user asks to check, audit or validate ZATCA invoices, test fixtures, or an invoice generator's output before sending it to the official SDK or sandbox.
---

# ZATCA invoice check

Runs a deterministic, offline checker over UBL invoice XML files. It covers a subset of the official ZATCA validation rules (46 BR-KSA and EN 16931 rules (`--list-rules` prints them)). It is a pre-check: the official ZATCA SDK or sandbox is the authority. Never tell the user an invoice is "ZATCA compliant" or "will be accepted"; report which rules passed or failed.

## Steps

1. Find candidate invoice XML files in the repo (test resources, fixtures, samples, example output). Skip files that are not UBL `Invoice` documents. Use `git ls-files '*.xml'` or grep for `urn:oasis:names:specification:ubl:schema:xsd:Invoice-2`.
2. Run the checker on each file or directory:

   ```
   python3 -I ${CLAUDE_SKILL_DIR}/scripts/check_zatca_invoice.py <file-or-dir>... --markdown zatca-report.md
   ```

   - `--json` prints machine-readable findings.
   - `--include-signing` also checks the signing stage (QR code BR-KSA-27, signature presence BR-KSA-60). Leave it off for unsigned samples, add it for output that should already be signed and stamped.
   - `--list-rules` prints every implemented rule.
   - Exit codes: 0 no errors, 1 rule errors, 2 unreadable file, wrong root element or bad rules file.
3. Read the report. For each failing rule, open the source file, explain the finding in plain words, and cite the rule id, the spec reference (for example BT-31, KSA-2) and the source line from the report. Suggest a concrete fix in the invoice generator or fixture, not only in the XML.
4. Write the final report as markdown in the location the user names (default `zatca-report.md` in the working directory). Keep the checker's disclaimer at the top. Do not edit invoices unless asked.

## Limits to state in the report

- Not covered: XSD validation, the full official Schematron, certificate and signature verification, invoice hash and QR content, code lists, and API behaviour.
- Rules and messages come from `rules/zatca_rules.json`, with the source of each rule in its `source` field. The rule set is a subset and can lag the current ZATCA release.
- Only the `Invoice` root element is supported. ZATCA credit and debit notes use `Invoice` with `InvoiceTypeCode` 381 or 383.
- Passing here does not replace running the official ZATCA SDK validator or the sandbox compliance check.
