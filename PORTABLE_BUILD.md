# Portable Windows build (v0.19)

Run BUILD_WINDOWS.bat on Windows with 64-bit Python 3.12 and internet access. An isolated build environment is created. Distribute the entire dist/LargeCSVedit folder, or dist/LargeCSVedit_v0.19_Windows_x64.zip. Keep _internal beside LargeCSVedit.exe. Recipients do not need Python installed. The application requires writable temporary storage. The executable is unsigned; Windows SmartScreen may warn. The GitHub workflow can build and upload a portable artifact; release publication is opt-in.


The portable build installs requirements-acquisition.txt alongside requirements-build.txt, including PyArrow, npTDMS, asammdf, python-can and cantools. The CI workflow checks imports in both the build Python environment and the frozen executable, then runs fixture tests. v0.17 and v0.18 Windows builds and regression workflows succeeded. Matplotlib 3.10.1, SciPy and NumPy remain bundled; the new durability and reliability functions require no new dependencies. v0.19 build remains unverified. For source usage, install these optional packages using `python -m pip install -r requirements-acquisition.txt` in the intended Python environment.
