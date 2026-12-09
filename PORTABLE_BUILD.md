# Portable Windows build

Run BUILD_WINDOWS.bat from a checkout on Windows with 64-bit Python 3.12 and internet access. The build creates an isolated .build-venv and installs pinned packaging dependencies.

Distribute the entire dist/LargeCSVedit folder, or dist/LargeCSVedit_v0.13_Windows_x64.zip. Keep _internal beside LargeCSVedit.exe. No Python installation is required on the recipient PC. The program still uses temporary SQLite working files and needs writable temporary storage.

The GitHub Actions Windows portable executable workflow builds the same folder, checks that the GUI starts, uploads an artifact and adds the ZIP to release v0.13. Existing release assets are not overwritten. This is an unsigned x64 executable; Windows SmartScreen may show a warning. A startup smoke test does not validate every analysis feature.
