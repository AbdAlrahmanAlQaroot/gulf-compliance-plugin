---
name: gulf-pii-inventory
description: Inventory where personal-data fields (national IDs, civil IDs, phone numbers, names, emails, IBANs, tax and commercial registration numbers) appear in a codebase, in schemas, migrations, DTOs, models and config, using Gulf entity names. Use when the user asks for a personal data inventory, data map, or where PII lives in a Gulf-region (Saudi, UAE, Kuwait, Bahrain, Qatar, Oman) project. Not legal advice.
---

# Gulf PII inventory

Lists where personal-data fields are declared in a repo. It matches identifier names (column, property, field, key names) against a vocabulary of entity types. Entity names follow the `presidio-gulf` recognizers (`KW_CIVIL_ID`, `BH_CPR`, `QA_QID`, `OM_CIVIL_ID`, `AE_TRN`, `SA_CR_NUMBER`, `GCC_PHONE_NUMBER`) plus common Presidio built-ins (`PERSON`, `EMAIL_ADDRESS`, `PHONE_NUMBER`, `IBAN_CODE`, `CREDIT_CARD`, `LOCATION`, `DATE_TIME`, `IP_ADDRESS`) and Gulf identifiers covered by upstream Presidio pull requests (`SA_NATIONAL_ID`, `SA_IQAMA`, `AE_EMIRATES_ID`, `SA_VAT_NUMBER`).

This is an inventory, not a compliance assessment. Never state that the codebase is or is not compliant with the Saudi PDPL, UAE PDPL or any other law, and never give legal conclusions. Say what was found and where, and suggest the user take the inventory to their data protection or legal adviser.

## Steps

1. Run from the repo root (or pass the path):

   ```
   python3 -I ${CLAUDE_SKILL_DIR}/scripts/pii_inventory.py <repo-path> --markdown pii-inventory.md
   ```

   - `--json` prints machine-readable output.
   - `--entities KW_CIVIL_ID,AE_TRN` limits the entity types.
   - `--exclude node_modules,build` adds excluded directory names (defaults already skip `.git`, `node_modules`, `build`, `dist`, `target`, `.venv`, `vendor`).
   - It scans `.sql`, `.xml`, `.yaml`, `.yml`, `.json`, `.kt`, `.java`, `.py`, `.ts`, `.js`, `.go`, `.cs`, `.prisma`, `.graphql`, `.proto`.
2. Read the output. Matches are by name only, so some are false positives (for example `address` as an email address) and values are never inspected. Open the flagged files for the important hits and group them by entity and by layer (database, API model, config).
3. Write the report as markdown. Keep the disclaimer. Add a short "Not checked" list: data stored in values rather than named fields, logs, backups, third-party systems, data flows, retention, consent and cross-border transfer. Do not fill any of these in without evidence from the repo.

## Limits

- Name-based detection only; no runtime data is read, and no value is printed beyond the identifier and line.
- Vocabulary is in `vocab/entities.json`; extend it for project-specific names.
- Not legal advice. No PDPL compliance verdicts.
