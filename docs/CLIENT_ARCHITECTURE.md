# Client Architecture Overview

## What the system is for

Accounting and audit teams often receive bank statements as PDFs. Copying transactions by hand into spreadsheets takes time and can introduce missed rows, wrong debit/credit sides, and balance errors.

The Statement Verification System turns those statements into structured, reviewable data. It extracts transactions, checks them against the running balance, highlights items that need attention, and exports approved results to Excel or Tally XML.

## Architecture diagram

![Client architecture diagram](../assets/client-architecture.svg)

## How a statement moves through the system

1. **Staff selects the work:** choose the client, one or more statement PDFs, and an optional date range.
2. **The desktop application reads the PDFs:** text-based pages are read directly. Scanned or photo pages use local OCR.
3. **The reader interprets bank layouts:** common parsing logic is combined with bank-specific rules to identify transaction rows and statement details.
4. **Transactions are checked and prepared:** overlapping files can be merged, repeated rows are handled, party/group details can be enriched, and running balances are checked.
5. **A staff member reviews exceptions:** unclear or inconsistent rows are marked. Staff can inspect, correct, or confirm them. The application blocks Excel export while unresolved red issues remain.
6. **The reviewed result is exported:** create an Excel workbook and, optionally, Tally XML. The user chooses where the output is saved.

## Main building blocks

| Building block | Purpose |
| --- | --- |
| Desktop application | Collects staff input, coordinates processing, shows progress, and provides the review and export screens. |
| PDF and OCR reader | Reads embedded PDF text or uses local OCR for scanned pages. |
| Bank layout reader | Applies general parsing and bank-specific rules to identify statement facts and transaction rows. |
| Verification and enrichment | Merges related files, classifies transaction details, and checks debit/credit movement against running balances. |
| Staff review | Makes uncertain results visible and allows staff to correct or confirm them before export. |
| Excel and Tally exporters | Produces a multi-sheet Excel workbook and optional Tally-compatible XML. |
| Office data store | Keeps client records, settings, remembered PDF passwords, and the conversion log in the configured office folder. |

## Data boundary and protection

- Statement reading, OCR, validation, and export generation run on the computer running the application. The application workflow does not upload statement contents to an external processing service.
- The original PDFs stay at their selected locations; generated files go to the output location chosen by staff.
- The configured shared office folder contains office data such as client records, settings, encrypted remembered-password entries, and the conversion log. It may be a network share, so it must be access-controlled like other confidential client records.
- Remembered PDF passwords are encrypted. Protect the office code and the computers and application folders where key material is stored.
- The client list, office settings, conversion log, source PDFs, and exported workbooks/XML should all be treated as sensitive. The application does not encrypt all of these files at rest.
- Offline processing reduces the need to send statements to third-party document services, but does not prevent copying, malware, unauthorized local access, or unsafe sharing. Device security, folder permissions, backups, retention, and staff practices remain important.

## Value for accounting and audit teams

- **Less manual data entry:** converts transaction tables into a structured workbook.
- **Earlier error detection:** balance checks flag inconsistencies for review instead of silently accepting them.
- **More reviewable work:** source references, check notes, and a review step help staff focus on exceptions.
- **Flexible accounting handoff:** Excel summaries support analysis; optional Tally XML supports import workflows.
- **Lower external exposure:** local processing avoids uploading statements to an external conversion service as part of the normal workflow.
- **Office workflow support:** client details and settings can be shared through a configured office folder.

## Scope and responsibility

The application assists with statement processing; it does not certify that extracted data is correct, replace professional review, or guarantee security or legal compliance. Staff should verify the PDF against the results before relying on or distributing an export. Each firm should apply its own access, retention, backup, and incident-response procedures and assess applicable legal and professional requirements.

## Implementation map

- `bankconv/app.py` — desktop workflow, review interface, and export coordination
- `bankconv/extract.py` — PDF text extraction and OCR
- `bankconv/banks.py`, `bankconv/layout.py`, `bankconv/rows.py` — bank and transaction layout interpretation
- `bankconv/statement.py`, `bankconv/enrich.py` — statement checks, merging, and transaction enrichment
- `bankconv/store.py` — office data and remembered-password storage
- `bankconv/excel_out.py`, `bankconv/tally_out.py` — Excel and Tally XML output

