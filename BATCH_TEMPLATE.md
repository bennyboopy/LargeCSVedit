# Batch template reference (schema 1)

Use Analysis > Batch analysis / templates. Edit and validate a preset; save it as JSON. Choose CSV files and an output directory. Files need identical required channel names, not necessarily identical column ordering. Extra columns are ignored. All named numeric channels must contain finite raw numbers. A gear channel is categorical. Each file is processed independently. Input time channel must increase strictly and signal operations require uniform sampling. Confirm units and rates for every dataset.

Example (illustrative parameters only):

```json
{
  "schema": 1,
  "name": "Example torque workflow",
  "time_channel": "Time_ms",
  "time_scale": 0.001,
  "steps": [
    {"id":"stats", "op":"statistics", "channel":"Torque"},
    {"id":"filter", "op":"signal", "channel":"Torque", "mode":"Low-pass", "p":50, "output":"Filtered"},
    {"id":"fft", "op":"signal", "channel":"Filtered", "mode":"FFT amplitude"},
    {"id":"fatigue", "op":"fatigue", "channel":"Torque", "slope":5, "reference":100, "reference_cycles":1000000, "rpm":"RPM", "gear":"Gear"},
    {"id":"export", "op":"export", "channels":["Time_ms","Torque","Filtered"]}
  ]
}
```

Use `sample_rate_hz` instead of `time_channel` and `time_scale` for a measured constant sampling rate. Required fields for each step: `id`, `op`, plus:

| op | Required | Optional |
|---|---|---|
| scale | channel, output, factor | offset (0) |
| statistics | channel | none |
| signal | channel, mode | p, q (0), output (time-domain modes only) |
| fatigue | channel, slope, reference, reference_cycles | rpm, gear, speed (m/s), ultimate, bins (20), repeats (1), retained (1), shaft |
| export | channels (list of unique names) | none |

Signal modes: `FFT amplitude`, `PSD (Welch)`, `Low-pass`, `High-pass`, `Band-pass`, `Notch`, `Moving average`, `Moving RMS`, `Moving peak-to-peak`, `Differentiate`, `Integrate`. p is cutoff (Hz) or integer window length; q is upper cutoff for band-pass or Q for notch. Spectra cannot become derived time channels. Filters use the existing zero-phase implementation; no automatic resampling. Scale creates a separate channel, not an in-place edit.

Fatigue uses original torque in Nm. Optional shaft object: `{ "outer_mm": 30, "inner_mm": 20, "kt": 1.2 }`; with shaft mode, reference and ultimate use MPa shear. Without shaft mode they use Nm. Speed must be nonnegative m/s. If no speed is given, damage per mile is unavailable. The source file's entire sequence is treated as a single continuous range; split acquisition gaps first. Equivalent blocks are not approved test schedules. Derived channels cannot feed fatigue.

Each run creates a unique output directory with `manifest.json`, `report.html` and one numbered directory per successful input. Step files use `step_<id>` prefixes. Manifests include template, source path and successful source SHA-256, row count, per-step summary, errors and unprocessed paths. Stop-on-error optional; otherwise continue to next file. The GUI reports progress and lets you cancel. A completed file is never removed by cancellation of a later file. There is no automated crash resume; incomplete staging may remain after process termination.

Limits: 50 steps, 2 million rows and 8 million selected/derived cells per file. Memory use may exceed raw array size. Cancellation is cooperative, not instantaneous during SciPy/NumPy or ZIP export. Native measurement format conversion and time alignment remain separate Acquisition tools. The HTML report is a summary, not a plotted engineering report. No arbitrary Python execution.
