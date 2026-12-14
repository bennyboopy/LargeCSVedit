@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".build-venv\Scripts\python.exe" (
    py -3.12 -m venv .build-venv
    if errorlevel 1 goto fail
)
set "PY=.build-venv\Scripts\python.exe"
"%PY%" -c "import struct; assert struct.calcsize('P') == 8, '64-bit Python required'"
if errorlevel 1 goto fail
"%PY%" -m pip install -r requirements-build.txt -r requirements-acquisition.txt
if errorlevel 1 goto fail
"%PY%" -m PyInstaller --noconfirm --clean --onedir --windowed --name LargeCSVedit --hidden-import engineering --hidden-import rainflow_tool --hidden-import fatigue_plus --hidden-import matlab_alignment --hidden-import excel_ui --hidden-import workbook_ui --hidden-import data_tools_ui --hidden-import signal_tools --hidden-import advanced_signal_ui --hidden-import advanced_signal --hidden-import matplotlib.backends.backend_tkagg --hidden-import mpl_toolkits.mplot3d --collect-all h5py --collect-all asammdf --collect-all pyarrow --collect-all nptdms --collect-all can --collect-all cantools --collect-all canmatrix csv_matrix_editor.py
if errorlevel 1 goto fail
copy /y README.md dist\LargeCSVedit\README.md >nul
if errorlevel 1 goto fail
copy /y CHANGELOG.txt dist\LargeCSVedit\CHANGELOG.txt >nul
if errorlevel 1 goto fail
copy /y ROADMAP.md dist\LargeCSVedit\ROADMAP.md >nul
if errorlevel 1 goto fail
copy /y BATCH_TEMPLATE.md dist\LargeCSVedit\BATCH_TEMPLATE.md >nul
if errorlevel 1 goto fail
"%PY%" -c "import shutil; shutil.make_archive('dist/LargeCSVedit_v0.23.1_Windows_x64','zip','dist','LargeCSVedit')"
if errorlevel 1 goto fail
echo Build complete: dist\LargeCSVedit\LargeCSVedit.exe
echo ZIP: dist\LargeCSVedit_v0.23.1_Windows_x64.zip
exit /b 0
:fail
echo Build failed. Review the output above.
exit /b 1
