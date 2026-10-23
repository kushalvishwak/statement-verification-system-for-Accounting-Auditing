BANK STATEMENT TOOL v1 (Phase 1) - M A A R G & Associates
==========================================================
Offline bank statement PDF -> checked Excel (+ Tally XML). Nothing leaves the office.

Folder contents
  bankconv\            the program
  run_app.py           starts the program (used by the build)
  windows_build\       BUILD_ON_ONE_PC.bat, versions list, STAFF_GUIDE.txt
  tests\               self-tests (run automatically during the build if a 'samples' folder exists)

Installation (once)
  1. On ONE office PC with internet install:  Python 3.8.10 (64-bit, tick "Add Python to PATH")
     and Tesseract OCR (64-bit, UB Mannheim build, default folder C:\Program Files\Tesseract-OCR).
  2. Unzip this folder, double-click  BUILD_ON_ONE_PC.bat (in the main folder)  and wait (about 10 minutes).
  3. Copy the folder  dist\BankStatementTool  to every PC (e.g. C:\BankStatementTool) and put a
     desktop shortcut to BankStatementTool.exe. No internet or admin rights are needed after this.
  4. First start on each PC: choose the SHARED office folder and type the office code
     (the CA chooses it on the first PC; the same code on every other PC).
  5. Settings menu: add staff names; optional Tally ledger names for each group.

Optional: put the sample statements in a folder named 'samples' next to this README before the
build to run the 17 self-tests on that PC.
