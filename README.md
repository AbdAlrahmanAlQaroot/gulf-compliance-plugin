# gulf-compliance

A Claude Code plugin with three skills for Gulf-region projects: ZATCA e-invoice checks, UAE PINT-AE e-invoice checks, and a personal-data field inventory. Unofficial. Personal open-source project, not affiliated with ZATCA, the UAE Ministry of Finance, the Federal Tax Authority, Peppol or any employer.

## Disclaimers

- Not legal, tax or compliance advice. Nothing here says a system is or is not compliant with ZATCA rules, UAE e-invoicing rules, the Saudi PDPL, the UAE PDPL or any other law.
- The checkers are pre-checks over a subset of rules. The official ZATCA SDK or sandbox, the official PINT-AE Schematron and your accredited service provider are the authority.
- Not an Accredited Service Provider. Nothing is submitted to ZATCA, the UAE Federal Tax Authority or any network.
- Rule sets and mandate dates change. Check current official sources.

## Skills

- `zatca-invoice-check`: `scripts/check_zatca_invoice.py` (Python 3 standard library, offline). Checks ZATCA UBL invoice XML for Phase 2 required fields and 46 BR-KSA and EN 16931 rules (`--list-rules` prints them). Rule ids, titles, spec references and sources are in `skills/zatca-invoice-check/rules/zatca_rules.json`. The SKILL.md tells Claude when to run it on a repo's sample invoices and to write a markdown report. Rule coverage is a subset: no XSD, no full Schematron, no signature, hash or QR content checks.
- `pint-ae-invoice-check`: `scripts/pint_ae_check.py`. If the optional `uae-einvoice` CLI is found (`UAE_EINVOICE_CLI`, `--cli`, or `uae-einvoice` on `PATH`; needs JDK 21) it runs `uae-einvoice validate --json`, which applies the official PINT-AE XSD and Schematron rules. Without it, a field checklist (`rules/pint_ae_fields.json`) runs and the report says official validation did not run.
- `gulf-pii-inventory`: `scripts/pii_inventory.py`. Lists where personal-data field names appear in schemas, migrations, DTOs and config, using the entity names of `presidio-gulf` (`KW_CIVIL_ID`, `BH_CPR`, `QA_QID`, `OM_CIVIL_ID`, `AE_TRN`, `SA_CR_NUMBER`, `GCC_PHONE_NUMBER`) plus Presidio built-ins and entities from upstream Presidio pull requests. Name-based only; no values are read or printed; no compliance verdicts.

## Use

Not published or registered anywhere. To try it locally, point Claude Code at the directory:

```
claude --plugin-dir /path/to/gulf-compliance-plugin
```

The scripts also run on their own:

```
python3 skills/zatca-invoice-check/scripts/check_zatca_invoice.py samples/ --markdown zatca-report.md
python3 skills/pint-ae-invoice-check/scripts/pint_ae_check.py samples/ --checklist-only
python3 skills/gulf-pii-inventory/scripts/pii_inventory.py . --markdown pii-inventory.md
```

Exit codes: 0 clean, 1 findings, 2 unreadable input or tool failure.

## Safety

- DOCTYPE and ENTITY declarations in input XML are rejected.
- The scripts make no network calls and write only the report file you name.
- No PINT-AE artefacts (Schematron, code lists, examples) are included; they are the property of OpenPEPPOL and are downloaded by the uae-einvoice CLI, not by this plugin.

## Licence

Apache-2.0, see LICENSE.
