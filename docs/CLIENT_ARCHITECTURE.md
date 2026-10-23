# Statement Verification System — Architecture

This overview reflects the current repository implementation. It is intended to help clients understand the workflow, the main software components, and where information is handled.

## Architecture diagram

![Repository-based architecture diagram](../assets/client-architecture.svg)

Editable source: [client-architecture.drawio](../assets/client-architecture.drawio). Open it in the draw.io desktop app or import it into diagrams.net. The diagram uses native flowchart decisions, document and data-store shapes, directional process arrows, and dashed persistence links.

## The problem it addresses

Accounting and audit staff often receive bank statements as PDFs, while their review and accounting work needs structured transactions. Manual copying is repetitive and makes it easy to miss entries, transpose figures, or put a transaction on the wrong debit/credit side.

The application automates the reading and preparation work, then checks transaction movement against the bank's running balance. It surfaces unclear or inconsistent entries for staff review before Excel export. It is an assistive verification workflow, not an automatic audit opinion or a replacement for professional review.

## Runtime workflow

1. **Select the work.** A staff member chooses their name, client, PDF files, and optional date range in the Tkinter desktop app.
2. **Read pages locally.** Each page is read as text when it has usable PDF text; otherwise, it is rendered by `pypdfium2` and processed with Tesseract OCR. Image cleanup, orientation correction, and photo handling use Pillow, NumPy, and OpenCV where available.
3. **Interpret the statement.** The parser groups positioned words into lines and rows, reads date and amount formats, identifies table headings, and applies general or bank-specific rules.
4. **Reconcile and enrich.** Related statements can be grouped and merged; overlapping rows are removed. Debit/credit direction and balances are checked. Party names and transaction groups are suggested from narration.
5. **Review exceptions.** Staff can inspect the row and its source page, edit or add rows, or confirm an exception with a reason. Export stays disabled while unresolved red issues remain.
6. **Export.** The application writes an Excel workbook with transaction and summary sheets and can optionally create Tally XML. Staff choose the output folder.

## Components and technologies

| Area | Implementation | Role |
| --- | --- | --- |
| Desktop workflow | Python 3, Tkinter (`bankconv/app.py`) | Client/staff selection, file and period input, progress, review UI, and export coordination. PDF processing runs in a worker thread while the UI remains responsive. |
| PDF reading | `pdfplumber`, `pdfminer.six` | Reads text and positioned words from digital PDFs. |
| Scanned pages | `pypdfium2`, Tesseract via `pytesseract`, Pillow, NumPy, OpenCV | Renders pages, performs local OCR, improves scan orientation/contrast, and re-reads uncertain figures. |
| Statement interpretation | `banks.py`, `layout.py`, `rows.py`, `tokens.py`, `photo.py` | Detects supported bank layouts; groups words into lines and transaction rows; parses dates, amounts, debit/credit marks, headings, and photo-based tables. |
| Verification and enrichment | `statement.py`, `enrich.py` | Handles ordering, merging, duplicate detection, opening/closing and running-balance checks, exception levels, party extraction, and suggested transaction groups. |
| Office records | `store.py`; JSON and CSV files | Stores client records, settings, encrypted remembered-PDF-password entries, and a conversion log in the configured office folder. Per-PC configuration and key material are stored locally. |
| Excel output | `openpyxl` (`excel_out.py`) | Creates Info, Transactions, Monthly, Cash, Party, and Group summary sheets, with review notes and validation formatting. |
| Tally output | Python standard-library XML escaping (`tally_out.py`) | Creates optional Tally voucher XML using configured company, bank, and ledger names. |

## Data locations and boundaries

- **No application server or cloud processing tier:** PDF reading, OCR, checks, and export generation run on the workstation. The application does not send statement contents to an external processing service.
- **Input PDFs:** read from paths selected by staff. The application does not place the original PDFs in its office data folder.
- **Generated files:** written to the output directory selected in the app. Excel workbooks and Tally XML can contain sensitive client financial details.
- **Shared office folder:** stores `office.json`, `clients.json`, `passwords.json`, `settings.json`, and `conversion_log.csv`. This can be a shared network location; its permissions and backups must be controlled by the office.
- **Per-PC files:** `%APPDATA%\BankStatementTool\this_pc.json` stores local configuration/key material. Setup also writes `office_link.json` alongside the program so the folder can be copied to other PCs; protect that program folder as sensitive too.
- **Password protection scope:** remembered PDF passwords are encrypted using an office-code-derived key. This does not mean all office records, PDFs, exports, or local configuration are encrypted at rest.
- **Operational security:** offline processing reduces exposure to online converters but does not prevent unauthorized device access, copying, malware, insecure backups, or unsafe sharing. Device security, folder access, retention, and staff procedures remain necessary.

## Build, testing, and distribution

- `BUILD_ON_ONE_PC.bat` creates a Python 3.8 virtual environment, installs pinned Windows dependencies, optionally runs the scenario tests when sample PDFs are present, and uses PyInstaller to package the desktop app. It can bundle a local Tesseract installation.
- After packaging, the `dist\BankStatementTool` folder is copied to office PCs. Normal statement processing does not require internet access; initial dependency installation/build does.
- `tests\make_synthetic.py` and `tests\make_variations.py` generate synthetic PDFs. The test runners exercise bank-layout and edge-case behavior; real sample statements are optional and are not included in the repository.
- `.github/workflows/python-app.yml` configures GitHub Actions to run Python 3.10 linting and pytest on pushes and pull requests targeting `main`.

## Business value

- Reduces repeated manual copying from PDF to spreadsheet.
- Checks transaction amounts against running balances and makes exceptions visible.
- Supports more than one statement file and common statement-format variations.
- Gives staff a review step and produces Excel summaries for handoff.
- Offers optional Tally XML generation.
- Keeps statement processing local, reducing the need to upload client statements to third-party conversion sites.

## Important limits

OCR and layout parsing can misread unusual or poor-quality statements; flagged rows need human attention. A row that balances is not proof that its narration or business classification is correct. Staff should compare the result with the source PDF and review the workbook before using or sharing it. The product does not itself guarantee data security, legal compliance, or audit accuracy.

## Repository map

- `run_app.py`, `bankconv/__main__.py` — application launchers
- `bankconv/app.py` — desktop workflow and review screens
- `bankconv/extract.py`, `bankconv/photo.py` — PDF, OCR, scan, and photo reading
- `bankconv/banks.py`, `bankconv/layout.py`, `bankconv/rows.py`, `bankconv/tokens.py` — layout interpretation
- `bankconv/statement.py`, `bankconv/enrich.py` — verification, merging, and classification
- `bankconv/store.py` — office and per-PC data
- `bankconv/excel_out.py`, `bankconv/tally_out.py` — output generation
- `tests/` — synthetic statement generation and scenario runners
- `windows_build/`, `BUILD_ON_ONE_PC.bat` — Windows dependencies, staff instructions, and packaging
- `.github/workflows/` — repository CI workflow
