# Statement Verification System for Accounting & Auditing

<p align="center">
  <img src="assets/banner.svg" alt="Statement Verification System banner" width="100%" />
</p>

A desktop application for finance and audit teams to convert bank statement PDFs into structured Excel reports, check transactions against running balances, and review exceptions. It is designed to work offline and reduce repetitive manual work.

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Offline-4CAF50.svg)]()

## Architecture at a glance

<p align="center">
  <a href="assets/client-architecture.svg">
    <img src="assets/client-architecture.svg" alt="Architecture diagram showing local PDF text extraction or OCR, transaction verification, staff review, and Excel or Tally export" width="100%" />
  </a>
</p>

<p align="center">
  <strong>PDF in → local extraction → balance checks → staff review → accounting-ready output</strong><br />
  <a href="assets/client-architecture.svg">View the full-size diagram</a> ·
  <a href="assets/client-architecture.drawio">Edit the diagram in draw.io</a> ·
  <a href="docs/CLIENT_ARCHITECTURE.md">Read the architecture details</a>
</p>

## Why this project matters

Bank statements are often messy, inconsistent, and difficult to interpret. Manual copying from PDF to Excel is slow and error-prone. This tool helps accounting teams:

- convert bank statement PDFs into structured Excel data
- validate every row against the bank's running balance
- detect incorrect, missing, duplicated, or suspicious transactions
- export clean outputs for audit and internal review
- work fully offline without sending data to the internet

## Core features

- PDF bank statement parsing for multiple banks and layouts
- OCR fallback for scanned or image-based statements
- Transaction extraction and classification
- Balance verification and error highlighting
- Client and password management for a configured office setup; remembered PDF passwords are encrypted
- Excel export with summary sheets and grouped transaction views
- Tally XML export support
- Staff review workflow for correcting flagged entries

## Data protection and confidentiality

Bank statements can contain sensitive personal and financial information. The application is designed to reduce unnecessary exposure during processing:

- **Offline processing:** statement reading, OCR, checking, and exports run on the user's computer. The application does not upload statement contents to a cloud service.
- **Local control of files:** staff choose the source PDFs and where to save the generated Excel or Tally files. Keep those locations within approved, access-controlled office storage.
- **Encrypted remembered PDF passwords:** passwords saved for reuse are encrypted using a key derived from the office code. Keep the office code private and protect the computers and application folder where the key is stored.
- **Review before sharing:** balance checks and warning flags help staff find inconsistencies before output is used or sent to a client, auditor, or accounting system.

### Important safeguards for CA and accounting firms

This tool is one part of a data-protection process; it does not by itself prevent every leak or provide legal compliance. For safer use:

1. Use office-managed computers with individual Windows accounts, screen locks, current security updates, and full-disk encryption where available.
2. Restrict access to the shared office folder to staff who need it. Apply the same access controls to backups and exported files.
3. Do not share the office code, copy the application folder to untrusted devices, or keep client PDFs and exports in public or personal cloud folders.
4. Use strong device and network protections, and securely remove temporary or no-longer-needed client files according to office retention procedures.
5. Review flagged transactions and verify the resulting workbook before relying on it or distributing it. The tool assists staff; it does not replace professional review.

For Indian CA practices, local/offline processing can help reduce reliance on external document-upload services and support client confidentiality practices. Firms remain responsible for deciding their lawful basis, access controls, retention, security measures, and client-handling procedures under the laws and professional requirements applicable to them, including applicable data-protection requirements. This software is not a certification of compliance; seek qualified advice for your firm's obligations.

## Typical workflow

1. Load a PDF bank statement
2. The tool reads and identifies the bank layout
3. Transactions are extracted and validated
4. Red/amber flags identify inconsistent rows
5. Staff confirm or correct doubtful entries
6. Final verified output is exported to Excel

## Example use cases

- Audit support and review of client bank accounts
- Monthly statement checking for CA/CPA firms
- Internal finance reconciliation
- Quick conversion of PDF statements into analysis-ready tables
- Working with scanned statement copies when text extraction is weak

## Project structure

```text
.
├── bankconv/                 # Core parsing, validation, and export logic
├── tests/                    # Validation and synthetic statement tests
├── windows_build/            # Windows packaging requirements and guidance
├── docs/                     # Client-facing architecture overview
├── assets/                   # Project branding and architecture diagrams
│   ├── banner.svg
│   ├── client-architecture.svg
│   └── client-architecture.drawio
├── BUILD_ON_ONE_PC.bat       # One-time local build helper
├── run_app.py                # App entry point
├── README.md                 # Project overview and setup
├── README.txt                # Built-project notes
├── LICENSE                   # Apache 2.0 license
```

## Installation and run

### Windows setup

1. Install Python 3.8+ (64-bit) and ensure it is added to PATH.
2. Install Tesseract OCR (recommended: official 64-bit build).
3. Download or unzip the repository.
4. Run `BUILD_ON_ONE_PC.bat` on the main office PC.
5. Copy the generated output folder to other office machines as needed.
6. Launch the app using the generated desktop shortcut or `run_app.py`.

### Running locally

```bash
python run_app.py
```

## Important design notes

- This project is built for trusted office use and works offline.
- Statement processing is local; office settings and client-related records may be held in the configured shared office folder.
- Remembered PDF passwords are encrypted, but office codes and the computers/application folders that store keys must still be protected.
- It is designed for accountants, audit teams, and finance operations rather than general consumer PDF tools.

## Screenshots / branding

The banner above represents the project identity. You can replace it later with real screenshots from the app UI once you capture them.

The architecture diagram is also featured near the top of this README, with links to the [full-size SVG](assets/client-architecture.svg), editable [draw.io source](assets/client-architecture.drawio), and [architecture details](docs/CLIENT_ARCHITECTURE.md).

## Roadmap

- improve bank layout coverage
- add more export formats
- strengthen OCR handling for low-quality scanned statements
- improve review UX for staff confirmation
- add better documentation and sample statement examples

## License

This project is licensed under the [Apache License 2.0](LICENSE).

## Contributing

Contributions are welcome. If you want to improve parsing for specific banks, add tests, or improve the export workflow:

1. fork the repository
2. create a feature branch
3. add tests for the behavior you change
4. open a pull request with a clear explanation

## Maintainer

Kushal Vishwakarma

## Why this is a strong open-source project

This tool solves a real operational problem in accounting and audit work: turning unreliable statement PDFs into trusted, reviewable, decision-ready data. That makes it valuable beyond a single office and gives it a practical business use case.
