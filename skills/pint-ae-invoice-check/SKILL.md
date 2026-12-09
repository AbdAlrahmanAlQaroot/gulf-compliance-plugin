---
name: pint-ae-invoice-check
description: Check UAE PINT-AE (Peppol e-invoicing) invoice or credit note XML files in a repository. Runs the uae-einvoice validator CLI when it is installed, otherwise a field checklist. Use when the user asks to check, audit or validate UAE e-invoices, PINT-AE samples or fixtures.
---

# PINT-AE invoice check

Two modes, chosen automatically by `scripts/pint_ae_check.py`.

1. Validator mode: if the `uae-einvoice` CLI is found, the script runs `uae-einvoice validate <file> --json` and reports its findings (XSD plus the official PINT Schematron rules). The CLI is an optional, separate project (`uae-einvoice`, JDK 21). It downloads the official PINT-AE resources on first use and checks them against a pinned SHA-256. Point to it with `UAE_EINVOICE_CLI=/path/to/uae-einvoice` or put it on `PATH`; `--cli <path>` also works.
2. Checklist mode: without the CLI, the script checks a short list of required PINT-AE fields from `rules/pint_ae_fields.json` (each with a business-term id and a source). This is much weaker than the official rules.

## Steps

1. Find candidate files: UBL `Invoice` or `CreditNote` XML whose `cbc:CustomizationID` contains `urn:peppol:pint:billing-1@ae-1`, or files the user names.
2. Run:

   ```
   python3 -I ${CLAUDE_SKILL_DIR}/scripts/pint_ae_check.py <file-or-dir>... --markdown pint-ae-report.md
   ```

   - `--checklist-only` skips the CLI.
   - `--json` prints findings as JSON.
   - Exit codes: 0 no errors, 1 findings, 2 unreadable input or CLI failure.
3. Report the mode used, at the top. If checklist mode ran, say plainly that official PINT-AE validation did not run and that the user should install the validator or use their accredited service provider's validation.
4. For each finding give the rule or field id, the source, the file and a concrete fix. Do not state that an invoice is accepted by the UAE tax authority or by Peppol.

## Limits

- Not an Accredited Service Provider and no submission to the Federal Tax Authority is involved.
- Mandate dates and rule sets change; the field list reflects the PINT-AE Billing 1.0.x documents as read when this plugin was written. Check the current Ministry of Finance guidance and the Peppol PINT-AE specification.
- Not legal or tax advice.
