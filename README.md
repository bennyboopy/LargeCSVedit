# LargeCSVedit v0.23.1 — MATLAB variable search

The MATLAB variable picker supports live case-insensitive name/path search, including multiple space-separated search terms (all must match). Selections remain selected when hidden by search; the count shows total selected and hidden selections. Select All Shown adds all current matches; Clear All Selections clears the entire selection. No variable is initially selected, preventing accidental imports. Selected variables still import in original inventory order. Alignment selection remains required.

# LargeCSVedit v0.23 — Frozen panes and data validation

In **All rows** mode, use View > Freeze top rows or Freeze panes at active cell. Select B4 to pin the first three data rows and column A. Frozen rows are viewport-limited (maximum 20 requested; at least one scrolling row remains). Frozen rows are suspended in filtered, hidden-row and paged views and restored when returning to an unfiltered virtual grid. This is a pinned leading pane, not independent split scrolling.

**Data > Column data validation** provides finite numerical range, integer range, permitted literal list and text length rules, with optional blank allowance. Rules attach to uniquely named columns. Journaled edits (including paste and fill) that change a value to an invalid literal roll back in full; formulas in constrained columns are rejected. Existing/imported values, unchanged cells, implicit blanks during row expansion and historical undo/redo can contain violations. Use Data > Audit validation rules for a complete count and the first 100 violations. Structural row/column edits, column rename and structural history changes are blocked while rules exist; remove rules before restructuring. Rules, frozen rows and column filter criteria persist in LCWB files and recovery snapshots, not plain CSVs. No data is deleted by filtering or validation audit. See ROADMAP.md for details.

# LargeCSVedit v0.22 — Workbook references and background save copies

Rename target worksheets uniquely using File > Rename worksheet before adding cross-sheet formulas. Use `=Run!A1`, `='Run 1'!A1`, `=SUM('Run 1'!A1:B10)` or `=SUM(@torque)` after Data > Name selected range. Names are case-insensitive, workbook-global, fixed address rectangles; use `@name` explicitly. A1 fill preserves `$` anchors and sheet prefixes. Circular, ambiguous, missing and out-of-bounds qualified references fail visibly (`#ERR`). Workbook/recovery snapshots preserve names. A single CSV cannot preserve workbook dependencies. Structural changes, physical sorts, worksheet replacement/rename/close, and structural history changes are conservatively blocked while current workbook references or names exist. This is not full Excel reference tracking. File > Save workbook copy in background / Export CSV copy in background writes an atomic cancellable copy with a modal progress window; editing is locked until completion. It does not change the current document path or saved/dirty state. Normal Save, close-save, and autosave remain synchronous. File > Manage recovery snapshots allows opening/deleting selected previous snapshots. See ROADMAP.md for details and remaining tasks.

# LargeCSVedit v0.20 — Batch analysis and automation

Open **Analysis → Batch analysis / templates…**. Choose a sample preset, edit the JSON template to match your exact CSV headers and measured sampling rate or timestamp channel, validate, and save the template for future runs. Choose multiple UTF-8 CSVs and an existing output directory, then run. Each CSV is processed independently, and no source file or open worksheet is changed. The presets contain illustrative sample rates and S–N parameters, not validated values for your component.

Supported steps: scaling/offset into derived channels, summary statistics, all v0.15 signal calculations (FFT, PSD, filters, moving statistics, differentiation/integration), original-channel fatigue using the v0.19 engine (power-law S–N, optional shaft stress, RPM/gear/speed), and export of selected original/derived channels. Steps execute in order; spectra are outputs only, not time-domain channels. Fatigue cannot consume derived channels. Use Acquisition first for native measurement formats or explicit synchronization. Results include per-file CSV/JSON/ZIP outputs, manifest.json and a simple HTML summary. Up to 50 steps, 2 million samples per file and 8 million selected/derived cells. See BATCH_TEMPLATE.md and ROADMAP.md for schema, usage and limitations.

# LargeCSVedit v0.19 — Advanced durability and reliability

Open **Analysis → Advanced durability toolbox…** for time-weighted signed torque distributions and absolute load exceedance, fatigue comparisons across ranges and up to ten named S–N curves, damage per hour/mile and damage by RPM/gear, circular-shaft torsional shear stress, and Miner-equivalent fully reversed amplitude blocks. Select original chronological torque in Nm; supply seconds timestamps or an explicitly measured sample rate. Choose independent ranges (default) or explicitly confirmed continuous sequence counting. Select optional speed in m/s, RPM and gear channels. Enter a power-law S–N model or named amplitude/cycles curves; in stress mode the S–N and optional ultimate inputs must be in MPa shear stress. In torque mode use Nm. Results are read-only; report ZIP contains CSV tables and JSON assumptions. **Analysis → Weibull reliability…** fits a two-parameter model to positive specimen lives with optional 1=failed/0=right-censored flags and outputs B-life quantiles. See ROADMAP.md for definitions, constraints and validation. Equivalent blocks are not a validated rig schedule, and Weibull point estimates are not a life certification.

# LargeCSVedit v0.18 — Interactive engineering charting

Open **Analysis → Interactive engineering chart…**. Choose a row range, X channel or base row, and up to eight numeric Y channels across left/right axes. Chart windows are independent, read-only snapshots; set the same nonblank link group in different 2D windows to synchronize numeric X limits and cursors (same units and origin required). Drag/zoom with the Matplotlib toolbar, and use Add event at cursor for labelled event lines. Line charts preserve extrema per display bucket and never join across blank Y gaps. Scatter is a bounded deterministic subsample. Surface and contour plots take exact X/Y/Z coordinates; duplicate pairs are rejected and 3D surfaces require complete grids. Export figures as PNG (300 dpi), SVG or PDF; export samples as full-resolution CSV. Source users need NumPy and Matplotlib (bundled in the portable package). See ROADMAP.md for limits and validation details.

# LargeCSVedit v0.17 — Measurement acquisition and synchronization

Open the new **Acquisition** menu for measurement formats, alignment, and channel management. Use the source launcher as before; optional formats need `requirements-acquisition.txt`, bundled by the portable build configuration. See ROADMAP.md for the development manual, clock semantics and validation limits. New imports and derived data always create separate worksheets, not destructive edits. Native optional-format fixtures are pending Windows CI; local tests passed for streaming CSV alignment, long-form channel processing, unit conversion and failure rollback. The following historical README sections document the previous features and versions.

# Large CSV Matrix Editor v0.16 — advanced signal analysis

Open **Analysis → Advanced signal analysis / NVH** for cross-correlation, coherence, STFT, peak and transient detection, angular resampling, order spectra, Campbell diagrams and order maps. Select a raw numeric signal, RPM or reference channel when required, base-row range and sampling rate or seconds channel. Calculations are read-only; CSV export retains full results. See ROADMAP.md for definitions, limits and the approved remaining queue. Order resampling is linear interpolation, not anti-alias filtering; use suitably band-limited measurements with strictly positive RPM. The legacy signal toolbox and original fatigue calculations remain available.

# v0.15 additions

See [ROADMAP.md](ROADMAP.md) for the current feature manual, implementation decisions, limitations and remaining development queue. File > Save workbook writes an `.lcwb` snapshot; use Recover workbook to open crash snapshots. Analysis > Signal processing toolbox requires `numpy` and `scipy` (included in the portable build). Edit > Regex find / replace and Fill numeric series; Data > Multi-column sort.

# Large CSV Matrix Editor — v0.13

A lightweight Windows desktop editor for large CSV and MATLAB matrices, with virtual scrolling, spreadsheet formulas, engineering signal analysis, rainflow counting and fatigue analysis. The working sheet and edit history use a temporary SQLite database. The viewport renders only visible rows and columns by default. Historical version notes below are retained for traceability; the newest version section supersedes older limits.

## Start

Double-click:

    RUN_CSV_MATRIX_EDITOR.bat

Python 3.11+ is recommended. No third-party Python packages are required.

You can also drag a CSV onto the BAT file, or run:

    RUN_CSV_MATRIX_EDITOR.bat "C:\path\large_matrix.csv"

## Core editing

- Load / Save / Save As large CSV files.
- Direct cell editing by double-click, Enter, F2, or typing.
- Spreadsheet-style rectangular mouse selection.
- Shift-click / Shift-arrow range extension.
- Excel-compatible tab/newline clipboard format.
- Ctrl+C / Ctrl+X / Ctrl+V multi-cell copy, cut, and paste.
- Internal copy/paste shifts relative formulas like Excel.
- Add/delete rows and columns.
- Double-click a column header to rename it.
- Go To A1-style addresses such as `B500001`.
- Undo/redo for ordinary range edits and supported structural operations.
- 100 / 250 / 500 / 1000-row display pages.

## v0.3 additions

### Structural formula updates

A1 references are now rewritten when rows or columns are inserted/deleted.

Examples:

- Insert a row inside `=SUM(A1:A10)` → the range expands.
- Delete a row inside `=SUM(A1:A10)` → the range shrinks.
- Delete the exact row/column referenced by a single-cell formula → `#REF!`.
- `$A$1`, `A$1`, and `$A1` anchors affect copy/fill behavior, but structural insert/delete updates coordinates regardless of `$`, matching normal spreadsheet semantics.

Row deletion is undoable when the structural formula-change snapshot stays below the safety limit. Whole-column deletion still disables undo to avoid retaining an entire million-row column in memory.

### Find / Replace

- Ctrl+F or **Find / Replace**.
- Find Next with wraparound.
- Match case.
- Whole-cell matching.
- Replace current.
- Replace All using streaming SQLite-backed updates.

### Filter

- Filter one selected column by:
  - contains
  - equals
  - starts with
  - ends with
  - empty
  - not empty
- Optional case-sensitive matching.
- Filtering is non-destructive: displayed row numbers and formula coordinates continue to use the original sheet row numbers.
- Structural row/column edits are intentionally blocked while a filter is active.

### Sort

- Smart ascending / descending sort on the active column.
- Numeric-looking cells sort numerically; text sorts case-insensitively.
- Blank cells sort after numeric/text values.
- Sorting physically reorders rows. In v0.13 it is undoable.
- If formulas exist, the GUI warns before sorting because formulas move with rows while A1 references remain coordinate references.

### Column display controls

- Set active-column width manually.
- AutoFit active column using the currently loaded page.
- Freeze any number of leftmost columns.
- Row-number gutter and top header remain visually frozen while scrolling.

## Formula support

CSV has no standard formula datatype, so formulas are saved as literal text beginning with `=` and evaluated by this program.

Examples:

- `=A1+B1`
- `=A2*3.5`
- `=(B4-C4)/D4`
- `=SUM(A1:A10)`
- `=AVERAGE(B1:B10)`
- `=MIN(A1:C3)`
- `=MAX(A1:C3)`
- `=ABS(A1)`
- `=ROUND(A1/3,2)`
- `=SQRT(A1)`

Absolute/mixed references are supported for copy/fill:

- `=$A$1`
- `=A$1`
- `=$A1`

Use **Fill ↓** or **Fill →** after selecting a range.

## Scale / testing

v0.6 regression testing included:

- 600,000-row CSV generation/import.
- Tail-row access at row 600,000.
- Filter across all 600,000 rows.
- Find near the end of the file.
- Sparse whole-file structural formula rewrite.
- 600,000-row save.
- GUI smoke testing under a virtual display with filters, frozen columns, resizing, and cell editing.

## Current limits

- This remains a CSV editor: formatting, multiple sheets, merged cells, charts, etc. are intentionally out of scope.
- v0.13 records large edits and structural changes in the disk-backed history. See current limits at the end of this document.
- Filters currently support one column/condition at a time.
- Sorting formulas is intentionally conservative; references are not identity-tracked through a row sort.
- Column widths/freeze state are session display settings and are not stored in the CSV.


## MATLAB import (v0.6)

Use **Import MAT** to open MATLAB Level-5 MAT files (MATLAB v5/v6/v7 format, including compressed variables) without installing SciPy or NumPy.

Current importer supports:
- real numeric matrices and vectors
- logical/numeric storage represented as matrix values
- character arrays
- variable-selection dialog when the MAT file contains multiple importable variables
- MATLAB column-major ordering converted correctly into spreadsheet rows/columns

Current limitation:
- MATLAB v7.3 MAT files are HDF5-based and are detected with a clear message but are not imported in this dependency-free build.
- structs, cells, sparse arrays, complex arrays and N-D arrays with non-singleton dimensions above dimension 2 are not flattened automatically yet.

## MATLAB extensions in v0.6

- MATLAB v7.3/HDF5 dataset inventory and import when optional `h5py` is available.
- Classic v5/v6/v7 MAT import remains dependency-free.
- v7.3 importer supports directly stored scalar, vector and 2-D numeric/string datasets.
- Dataset selection works for hierarchical HDF5 dataset names.
- MATLAB/HDF5 orientation is converted to spreadsheet row/column orientation.

MATLAB structs, cells, timetables and timeseries often use reference graphs rather than simple HDF5 matrices. v0.6 inventories simple datasets safely; automatic flattening of those reference-heavy MATLAB objects is the next MATLAB-specific step.


## MATLAB nested object support in v0.6

For MATLAB v7.3/HDF5 files, top-level groups and reference-heavy datasets can now be imported. Simple matrices still open as normal rectangular data. Complex structs/cells and timeseries/timetable-like containers are flattened to a loss-minimizing long-form table with columns `Path`, `Index`, `Field`, `Value`, and `Type`.

Safeguards include recursion depth limits, repeated-reference detection, a 200,000-item flattening cap, and explicit truncation markers. The v7.3 path still requires optional `h5py`; classic MAT remains dependency-free.

## v0.7 Engineering Analysis
Open a CSV or MAT matrix, then click **Engineering Analysis** on the second toolbar. Select up to eight Y channels and a numeric X/time channel (or base row number), confirm time units, set first/last base row, optionally respect the current filter, and click Analyze / Plot. All selected rows contribute to channel statistics. The chart retains first/last/min/max values per 1,200 row buckets, up to 4,800 points per channel. Points are plotted without interpolation. Channels share a Y axis; select individually for different scales. Statistics use raw finite numeric cells only; formulas, text, blanks and NaN/Inf are counted as missing. Numeric X is interpreted as time in the chosen unit. Nominal rate is reciprocal mean interval between included valid time samples, not a measured acquisition rate; filtering can change it. Export statistics writes a separate CSV. No matrix data is changed.

MATLAB fixes: recognize v7.3 headers/HDF5 user blocks; handle consecutive unpadded compressed classic MAT variables. Existing MAT import still may consume substantial RAM and nested-object limits remain. TTDC Panel4 is not implemented pending a sample.

Validation: `python -m unittest -v test_engineering` (600,000 rows, peak preservation, filter, missing values, compressed MAT and HDF5 detection); Linux Tk GUI smoke test. Windows execution not tested in this environment. No new dependencies for analysis; optional h5py for v7.3.

## v0.8 — Torque rainflow fatigue

1. Load a CSV or MATLAB matrix. Set the CSV header option appropriately before loading.
2. Click the first numeric torque cell (e.g. D15) or drag a one-column range.
3. Click **Rainflow Fatigue**. The starting cell is populated automatically; the last row defaults to the bottom of the matrix for a single cell, or the end of the selected one-column range. Both are editable.
4. Enter optional S-N slope, reference torque amplitude and reference life (all three or none), and optional ultimate torque. Use consistent torque units.
5. Run rainflow. Choose a group to view the weighted amplitude histogram. Export nine CSV files plus analysis_metadata.json to a dedicated folder (existing files with the same names are overwritten).

Data row numbers are spreadsheet data coordinates, excluding the optional CSV header. Analysis uses all base rows in the specified interval, regardless of the current filter. Sorting changes chronology; use an unsorted time history. Invalid/nonfinite/blank/formula cells are rejected by default; optional Split counts independent contiguous numeric segments without bridging gaps. No downsampling before counting. Half cycles count 0.5; full cycles count 1. Cross-zero cycles appear only in overall. Zero-range cycles are excluded. Histograms use separate amplitude ranges for each group. Mean correction follows the supplied absolute-mean Goodman-style torque model, not a validated material fatigue limit. A mean at or above ultimate torque yields infinite corrected amplitude and damage. Equivalent amplitude is for the same total weighted cycle count, not peak-to-peak range. Cycle exports include original data-row endpoints. Results are stored in a temporary SQLite database; the reversal stack remains in memory. Analysis is synchronous. No new Python dependencies. Engineering Analysis also initializes channel and row range from the active selection.

Validation: known load histories, gap handling, sign groups, infinite correction, 600,001 torque samples (300,000 equivalent cycles, Miner damage 0.3, equivalent amplitude 100), CSV export, existing engineering/MAT tests and Linux Tk GUI selection/run smoke test. Windows execution and actual component fatigue correlation remain unverified. Panel4 remains pending a sample file.

## v0.9 — Durability+

Open a chronological matrix, select the first torque sample, and click **Durability+** on the analysis toolbar. Enter one or multiple torque addresses (e.g. D15,F15), the last data row, optional time and RPM addresses (same starting row), and optional fatigue inputs. The existing Rainflow Fatigue window remains available. The new window processes each selected torque channel independently in one run. Switch channels and plots using the dropdowns. Export all creates one subfolder per channel, including the v0.8 outputs, matrices, exceedance tables, damage history and accelerated targets.

- Rainflow amplitude × mean torque matrix: weighted counts, half cycles included; overall spectrum, common bin bounds within each channel.
- Damage heatmap: exact cycle-level damage aggregated into the same bins, not damage estimated at bin centers.
- Cumulative damage: assigned to the later endpoint of each counted cycle (not its physical closure time), sampled at roughly 2,000 display/export points plus the final row. Optional time axis uses raw time units and requires strictly increasing finite values. Otherwise uses data-row number.
- Exceedance: absolute sample torque at or above threshold, plus weighted amplitude cycle exceedance. Sample weighting, not duration weighting.
- Torque-speed histogram: signed torque versus signed RPM, sample counts and percentages of valid paired samples. Equal sampling interval is required to interpret these as time fractions.
- Multiple torque channels: batch processing, separate results and exports; not a multiaxial fatigue model.
- Multi-point S-N: amplitude,cycles per line; positive values and strictly decreasing life. Log-log interpolation with end-segment extrapolation. Overrides power-law settings; optional absolute-mean correction retained. No endurance-limit assumption.
- Accelerated target: equivalent constant zero-mean amplitude for user-entered target cycles and repeated measured blocks. Overall, positive-only and negative-only are independent alternative targets, not additive test schedules. This preserves modeled scalar Miner damage only; it is not a physically validated test sequence or peak-load constraint. Infinite damage/target signals an invalid or extreme model condition, not a feasible test command.

All counting uses full-resolution chronological data. Blank/formula/nonfinite torque is rejected or split by the existing gap setting. Time is validated; invalid RPM pairs are excluded. No additional dependencies. Large analysis is synchronous; disk-backed cycle records are retained until the dialog closes. Do not sort the time history before counting. Existing MATLAB and Panel4 limitations remain. Windows execution has not been tested here.

## MATLAB multi-variable import (v0.10)

Use Import MAT, then Ctrl-click or Shift-click variables, or Select All / Clear Selection. Import Selected combines rectangular variables horizontally in list order. Single-column variables keep their names; matrices get suffixed column names. Numeric row vectors become sample columns by default; uncheck the option to retain their orientation. Unequal lengths require confirmation and are padded with blanks, never zeros. Alignment is by sample index, not timestamps. Nested HDF5 objects remain single-import only. HDF5 numeric matrices stream in bounded blocks; classic MAT files still load into RAM. Import failures preserve the prior working sheet. Optional h5py is required for v7.3. Tested with synthetic classic MAT and HDF5 files, including 600,001 rows, and a Linux GUI multi-selection smoke test. Native Windows not tested.

## v0.11 — Required MATLAB alignment
Neither alignment mode is preselected. Sample # retains index-based concatenation and confirms unequal-length padding. Timestamp requires explicit assignment of a matching-length time vector for every selected variable (including clocks not selected for output). Time vectors must be numeric, finite, strictly increasing, and share units and origin. Exact outer join produces a Timestamp column and blank cells for unmatched samples; no interpolation, tolerance, or time-unit conversion is performed. For rainflow, blanks are not interpolated; select a continuous native channel or use sample alignment when appropriate. The timestamp join streams rows and leaves the previous sheet intact on import errors. Nested objects remain individually imported using sample mode. Tests cover unequal timebases, common clocks, invalid clocks and 600,001 samples. Native Windows GUI and independent subagent review were not available.

## v0.12 — Virtual grid and compact menus

Run RUN_CSV_MATRIX_EDITOR.bat. The default Display setting is All rows: the vertical scrollbar spans the complete (or filtered) dataset while only viewport-sized row data and visible/frozen columns are drawn. Select 100, 250, 500 or 1000 for the legacy paginated mode. Use Go To for exact navigation; Ctrl+Home/End goes to the first/last matrix cell, Ctrl+Arrow follows contiguous raw nonempty data boundaries (unfiltered mode), Shift extends selections, and Ctrl+Space selects the entire active column (unfiltered mode). Use View > Select entire column or View > Display diagnostics. The latter reports loaded rows, canvas item count, working DB disk size and indexed lookup status; it does not measure process RAM.

Menus: File (CSV/MATLAB, save, header option), Edit (clipboard, undo/redo, fill, find/replace), Insert / Delete, Data (filter/sort), View (navigation, sizing, freeze, formula display, diagnostics), and Analysis (Engineering, Rainflow, Durability+). The small toolbar retains Open, Save, Undo, Redo, Go To and Rainflow. Previous MATLAB alignment and analysis behavior is unchanged.

Virtual scrolling uses viewport-sized row windows, not a separate 500–2000 row cache. Indexed sort-key lookup is enabled on newly imported contiguous rows and conservatively falls back to OFFSET after structural row changes/sorting. Filter queries and formula evaluation can still slow navigation. The entire row is decoded from SQLite even when only some columns are visible. Scrolling is suspended while an inline cell editor is active; Enter commits or Escape cancels. Large fill/clear operations above 100,000 cells use 1,000-row batches in one transaction after confirmation, and cannot be undone. Copy/cut/paste remain bounded to 100,000 cells per action; paste also has a 16-million-character input limit. No claim of unlimited clipboard support or process memory measurement.

Validation: 15 unittest tests passed under Linux/Xvfb, including 1,100,001-row GUI navigation, scrollbar midpoint, entire-column selection, batched formula fill, edit/undo, filter and paginated-mode switching, 100-column horizontal navigation, and indexed-lookup fallback after row insertion. Run `python -m unittest discover -v` in a graphical environment. Native Windows execution and independent subagent review not performed. TTDC Panel4 remains pending a sample.


## v0.13 — Disk-backed history and large clipboard

- Undo/redo records row inserts, deletes, value changes and sort-key changes with SQLite triggers, in the same transaction as each editing command. Header metadata and row indexing state are restored as part of each undo/redo. Up to 100 nonempty commands are retained in the temporary working database; editing after undo discards the redo branch.
- Bulk fill and clear, column deletion, row insertion/deletion, rename, sorting, replace-all and ordinary cell edits use the disk-backed history. Bulk edits are batched and remain one undoable operation.
- Copy, cut and paste allow up to 1,000,000 cells per operation, with a 64-million-character limit for clipboard text. Clipboard data is still materialized in memory; use smaller ranges for very wide or long-text data.
- GUI row insertion/deletion rebuilds contiguous indexed sort keys in the same transaction; sorting also produces contiguous keys. Index rebuilds and formula rewrites can be expensive for large sheets. Direct low-level structural calls do not automatically rebuild keys and may use OFFSET fallback. Filters still require scans.
- History is session-only; opening another sheet or closing the application discards the temporary journal. History is limited by command count, not bytes; large edits may substantially increase disk use, and old history pages may be reused rather than shrinking the file. Ensure sufficient free space.
- Undo/redo restores cell data and headers, not the previous view/selection or exact column widths. It clears any active filter. Saving continues to export CSV data, not the journal.

Validation: 14 existing non-virtual regression tests and three new disk history tests passed under Linux; the existing million-row virtual grid test passed separately. The history tests cover 120,001-row fill and clipboard operations with undo, row/column structure, expansion, sort, redo-branch invalidation, and transaction rollback. Native Windows execution and independent subagent review remain unverified. No new third-party dependencies for CSV/history; HDF5 MAT import still requires optional h5py.


## v0.14 — Excel-style interaction

- Click or Shift-click row/column headers; drag to extend a whole-row/column range; click the top-left corner or Ctrl+A to select all. Ctrl+Space selects a column and Shift+Space selects a row.
- Ctrl+click adds/removes cells or full rows/columns as disjoint ranges (up to 256 rectangles). Right-click a disjoint selection to clear all selected cells or delete full selected rows/columns in one undoable operation. Copy/cut/paste, fill, insertion, sorting and mixed-range structural operations require a single contiguous selection.
- Drag near a column-header right boundary to resize; double-click it to AutoFit from the current viewport. Double-click the header body to rename. Drag near the viewport edge in All Rows mode to auto-scroll.
- Drag the small blue fill handle to repeat a selected pattern within the existing matrix, shifting relative formula references; this is repeat-fill, not Excel's inferred numeric/date series. Ctrl+D and Ctrl+R fill down/right. Large fills use a single disk-backed transaction.
- Right-click offers Cut, Copy, Paste, Paste Special, row/column insertion or deletion, and arbitrary insertion quantities. Paste Special supports All, Values, Formulas only (other destination values retained), and Transpose. Formula values are snapshotted when copied; externally copied formula text without cached results cannot be pasted as evaluated values. Transpose shifts relative references per destination cell; it does not rotate the reference axes.
- Hide selected rows/columns and Unhide all rows/columns are view commands, not data edits. One contiguous row-hide interval is supported at a time; hidden rows use the filter view (single-cell selection). Clear Filter also unhides rows. Unfreeze before hiding frozen columns. Unhide before structural edits/sorting; edits spanning hidden columns and pasting into a hidden-column view are guarded. CSV exports retain hidden data and original coordinates.
- + Sheet and Close sheet manage independent worksheet tabs; each has its own temporary SQLite database, undo history, selection and unsaved state. Save each tab as its own CSV; CSV does not support a workbook, cross-sheet formulas or persistent hide state. Tab switching is disabled during editing/analysis dialogs. Sheet names reflect their saved file names. No linked workbook semantics.
- Run the BAT with Python or BUILD_WINDOWS.bat to build a portable x64 folder; see PORTABLE_BUILD.md. No extra dependency for core CSV features, optional h5py for MATLAB v7.3 in source mode.

Validation: Linux/Xvfb, six new GUI regression tests, 18 existing source tests across separate runs (including 1,100,001-row virtual grid and large clipboard). Windows native build/startup and independent subagent review remain unverified. TTDC Panel4 remains pending a representative sample. CSV is not an Excel workbook and no Excel binary format compatibility is claimed.


## v0.21: Advanced spreadsheet stage 1

Use column header arrows for multi-column filters and distinct-value selection; View > Column display format / highlighting for per-column presentation (save LCWB to persist); drag two or more numeric arithmetic seeds to extend a series; View > Save current preferences for page size, formula display and recovery. See ROADMAP.md for limitations and validation.
