# Statement Verification System for Accounting & Auditing

<p align="center">
  <img src="assets/banner.svg" alt="Statement Verification System banner" width="100%" />
</p>

A desktop application for finance and audit teams to convert bank statement PDFs into verified Excel reports with strong validation, offline processing, and minimal manual effort.

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Offline-4CAF50.svg)]()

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
- Client and password management in a secure local office setup
- Excel export with summary sheets and grouped transaction views
- Tally XML export support
- Staff review workflow for correcting flagged entries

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
├── BUILD_ON_ONE_PC.bat       # One-time local build helper
├── run_app.py                # App entry point
├── README.md                 # Project overview and setup
├── README.txt                # Built-project notes
├── LICENSE                   # Apache 2.0 license
└── assets/
    └── banner.svg            # Project branding banner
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
- It keeps confidential financial data on local machines.
- It includes secure password handling and office-wide shared configuration.
- It is designed for accountants, audit teams, and finance operations rather than general consumer PDF tools.

## Screenshots / branding

The banner above represents the project identity. You can replace it later with real screenshots from the app UI once you capture them.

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
