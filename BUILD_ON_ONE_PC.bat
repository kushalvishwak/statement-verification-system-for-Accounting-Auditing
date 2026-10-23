@echo off
REM ==================================================================================
REM  Bank Statement Tool - one-time build (M A A R G & Associates)
REM  Run ONCE on one office PC that has internet. It makes the folder
REM  dist\BankStatementTool which is then copied to every PC.
REM  Needs: Python 3.8.10 (64-bit, "Add to PATH" ticked) and Tesseract OCR installed.
REM ==================================================================================
cd /d "%~dp0"
if not exist "%~dp0windows_build\requirements-win.txt" (
  echo.
  echo  The zip file has not been extracted fully.
  echo  Right-click BankStatementTool_v1.zip ^> "Extract All..." ^> Extract,
  echo  then open the extracted folder and double-click BUILD_ON_ONE_PC.bat again.
  echo.
  pause
  exit /b 1
)
echo Creating a private Python environment...
py -3.8 -m venv build_env 2>nul || python -m venv build_env || goto :fail
call build_env\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r windows_build\requirements-win.txt || goto :fail
if exist samples\icici.pdf (
  echo Running the self-tests...
  python tests\run_tests.py || echo WARNING: some tests failed - send the screen text to the CA office.
)
echo Building the program folder...
pyinstaller --noconfirm --windowed --name BankStatementTool --collect-all pdfplumber --collect-all pypdfium2 ^
  --collect-submodules cv2 run_app.py || goto :fail
if exist "C:\Program Files\Tesseract-OCR" xcopy /E /I /Y "C:\Program Files\Tesseract-OCR" "dist\BankStatementTool\tesseract" >nul
copy /Y windows_build\STAFF_GUIDE.txt dist\BankStatementTool\ >nul
echo.
echo DONE. Copy the folder  dist\BankStatementTool  to each PC (e.g. C:\BankStatementTool)
echo and make a desktop shortcut to BankStatementTool.exe
pause
exit /b 0
:fail
echo Build failed. Please send this window's text to the CA office.
pause
exit /b 1
