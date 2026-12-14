# LargeCSVedit development manual and queue

## v0.15 — Persistence, spreadsheet tools and signal-processing foundation

Based on the v0.14 source. The following changes are implemented:

- `.lcwb` native workbook: ZIP of a versioned manifest and UTF-8 JSON-lines data for each worksheet. Atomic replacement after all data is written; no source CSV paths carried into the opened workbook. Formulas are stored as text, not evaluated. Worksheet names, header flag, widths, frozen columns and hidden spans persist. No cross-sheet formulas or undo persistence yet. Loading stages all sheet databases before replacing the open workspace. Source CSV Save and Save As remain separate exports. Use File > Save workbook or Ctrl+Shift+S to save all sheets. Ctrl+S remains the current-sheet CSV save shortcut. If a workbook is open or multiple tabs exist, closing offers to save the whole workbook. Dirty detection is conservative (undo still counts as a change).
- Recovery: by default, every two minutes the application writes a changed-workspace snapshot to `%LOCALAPPDATA%/LargeCSVedit/recovery` (or the user state directory on Linux). No network transfer. File > Recover workbook opens a prior snapshot; File > Toggle automatic recovery disables future automatic snapshots for this session. Normal close removes the current session snapshot; older crash snapshots remain until explicitly deleted. Manual recovery is available. The interval is not a guarantee: modal dialogs defer saves and large saves are synchronous. Undo history remains session-only. Only use recovery with suitable disk space and data handling policies.
- Worksheet rename/duplicate, regular-expression search/replace (raw cell text, including formulas), stable multi-column sort (up to five keys in dialog), explicit decimal arithmetic numeric series fill. Bulk edits use disk-backed undo. Regex can be slow with complex patterns; no regex timeout. Series fill is a dialog, not automatic drag extrapolation.
- Analysis > Signal processing toolbox: raw numeric base-row selection, manual sample rate or seconds time channel, Hann-window FFT peak amplitude (mean removed), Welch PSD, fourth-order Butterworth zero-phase low/high/band-pass, notch (frequency and Q), moving average/RMS/peak-to-peak (centered, nearest edge extension), time derivative and cumulative trapezoidal integration. No implicit interpolation or gap filling. Max 2 million selected samples per operation; timestamp intervals must be positive and within 0.1% of median for time-channel mode. Modal dialog prevents sheet changes during background analysis. Cancellation is checked during acquisition and before/after SciPy calls; a running SciPy call cannot be interrupted. Plot uses min/max display decimation; CSV exports full results. Original samples remain unchanged. Signal tools require NumPy/SciPy; portable build bundles them.
- Windows build and workflow configured for v0.15, including a regression test step. Actual Windows compilation and signature remain unverified.

## Remaining approved queue

| Workstream | Remaining tasks |
|---|---|
| Spreadsheet | Filter dropdowns with distinct values and multi-column criteria; automatic numerical-series drag; conditional formatting; split panes/frozen rows; cell number formats; named ranges; cross-sheet formulas; validation |
| Signal processing | Cross-correlation/lag, coherence, STFT, peak/transient detection, angular resampling, rotational order tracking, Campbell plots |
| Acquisition | MDF/MF4, TDMS, Parquet, ASC/BLF, DBC decoding, TTDC Panel4 (needs representative sample/format specification), concatenate files, channel metadata, units, decimation, missing-data diagnostics; nearest/linear/hold/reference and fixed-frequency alignment |
| Charting | Multi-axis interactive plots, linked cursors and zoom, independent windows, event markers, XY scatter, 3D surfaces, contours, publication export |
| Durability | Load duration, rainflow residue between segments, equivalent damage torque, exposure normalization per hour/mile, damage vs RPM and gear, block cycles, component-specific Kt and torsional stress, Weibull analysis, comparison of duty cycles; preserve original sampling |
| Automation | Saved repeatable processing templates, batch processing, processing manifests and logs |
| Infrastructure | Background/cancellable workbook and CSV import/export, persisted application settings and recovery preference, better recovery discovery/retention, general task manager, update checker, configurable shortcuts, dark mode, scripting, trusted code signing (requires signing identity), verify Windows CI |

Sequence: complete advanced spreadsheet features and safe general I/O, extend signal analysis, add format adapters and alignment, then charting, durability, and batch automation. Keep the SQLite/virtual grid backend, avoid changing raw data silently, and add a numerical reference test for each new engineering calculation. No task is considered complete solely because its UI exists.

## Validation record (v0.15)

Local Linux/Tk virtual-display tests: 33 passed across separate test runs, including the 1,100,001-row virtual grid, 600,001-sample alignment/MATLAB tests, existing durability and history regressions, workbook roundtrip and recovery, known-amplitude sine FFT/PSD, filter attenuation and numerical differentiation/integration. The combined test sequence stalled at the million-row test; it passed under a fresh virtual display in isolation. The Windows workflow launches separate test modules. Windows execution, compiled portable executable and independent subagent review are not yet verified.
