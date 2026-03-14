# Adaptive Single-Cell Cloning Pipeline — Implementation

This document describes the implementation of the adaptive dilution protocol for unknown bead concentrations.

## Overview

The pipeline addresses the challenge: **starting bead concentration is unknown**, so we can't pre-calculate the right dilution factor.

**Solution**: Use a **multi-dilution calibration plate** (columns 1-3) to estimate the concentration, then apply the optimal dilution for the main experiment (columns 4-12).

---

## Architecture

### Files Created/Modified

| File | Status | Purpose |
|------|--------|---------|
| `protocol.py` | ✏️ Modified | Robot control with `--phase` flag (calibration/main) |
| `estimate_concentration.py` | ✨ NEW | Poisson model to estimate C₀ and recommend dilution |
| `classify_wells.py` | ✏️ Modified | Added `--columns` filter and `density_by_column` output |
| `upload_results.py` | ✏️ Modified | Real MCP call handlers (framework ready) |
| `example_workflow.py` | ✨ NEW | Demo script with synthetic data |

---

## Phase 1: Adaptive Dilution Protocol

### `protocol.py` Changes

**Before**: Single hard-coded 5x dilution
**After**: Two-phase protocol with command-line control

#### Usage

```bash
# Phase 1: Calibration (columns 1-3)
export OT2_HOST=simulate
python protocol.py --phase calibration

# Phase 2: Main experiment (columns 4-12)
# (after estimating dilution from calibration results)
python protocol.py --phase main --dilution_factor 8.3
```

#### What Each Phase Does

**Phase `calibration`:**
- Plate 24 wells total (8 rows × 3 columns)
- Column 1: 1x dilution (50 µL undiluted sample)
- Column 2: 5x dilution (10 µL sample + 40 µL buffer)
- Column 3: 25x dilution (2 µL sample + 48 µL buffer)
- Returns control to user for imaging & classification

**Phase `main`:**
- Plate 72 wells (8 rows × 9 columns, columns 4-12)
- All at optimal dilution factor (from `estimate_concentration.py`)
- Ready for full imaging and analysis

### Implementation Details

- `plate_calibration_columns()`: Plates each calibration dilution into separate columns
- `plate_main_wells(dilution_factor)`: Calculates volumes and plates main experiment
- Both functions use same deck layout (stock plate, deepwell, flat bottom, tips)
- Modular design allows easy testing with `OT2_HOST=simulate`

---

## Phase 2: Improved Well Classifier

### `classify_wells.py` Changes

**Before**: Classified all wells, output bare classification results
**After**: Filter by columns, output density summary

#### Usage

```bash
# Classify only calibration columns (1-3)
python classify_wells.py --image_dir ./well_images --columns 1,2,3 \
                         --output ./results/calibration.json

# Classify full plate
python classify_wells.py --image_dir ./well_images \
                         --output ./results/classifications.json
```

#### Output Format

**Old format** (bare results):
```json
{
  "A1": {"label": "...", "blob_count": 3.2, ...}
}
```

**New format** (with density summary):
```json
{
  "classifications": {
    "A1": {"label": "...", "blob_count": 3.2, ...}
  },
  "density_by_column": {
    "1": 3.2,
    "2": 0.6,
    "3": 0.05
  }
}
```

#### Key Features

- `--columns 1,2,3`: Filter to only calibration wells
- `density_by_column`: Average blobs/well per column (used by `estimate_concentration.py`)
- Backward-compatible: Still accepts both old and new JSON formats

---

## Concentration Estimation

### `estimate_concentration.py` (NEW)

Uses a **Poisson model** to estimate the required dilution factor.

#### Mathematical Model

Given:
- λ_obs = observed average blobs/well at known dilution D
- λ_target = target average blobs/well (0.5 for single-cell)

The Poisson model: `λ = C × V`

For absolute dilution calculation:
```
D_target = (λ_obs × D_known) / λ_target
```

#### Usage

```bash
python estimate_concentration.py --input ./results/calibration.json \
                                  --target_lambda 0.5 \
                                  --output ./results/concentration_estimate.json
```

#### Output

**analysis** JSON file with:
```json
{
  "target_lambda": 0.5,
  "column_analysis": {
    "1": {
      "column": 1,
      "dilution_factor": 1.0,
      "lambda_observed": 3.2,
      "well_count": 8
    },
    ...
  },
  "recommendation": {
    "reference_column": 2,
    "reference_lambda": 0.60,
    "reference_dilution": 5.0,
    "recommended_dilution_factor": 5.0
  }
}
```

#### Algorithm

1. Groups classification results by column (from calibration wells)
2. Computes λ (average blob count) per column
3. Selects column closest to λ_target as reference
4. Calculates required dilution to reach target from reference

**Example**: If column 2 (5x dilution) has λ=0.6 and we want λ=0.5:
- D_target = (0.6 × 5.0) / 0.5 = 6.0x
- Recommendation: Use 6.0x dilution for main experiment

---

## MCP Integration

### `upload_results.py` Changes

**Before**: TODO stubs, no actual MCP integration
**After**: Framework for real MCP calls

#### Design Pattern

Since MCP is available in Claude Code sessions (not in Python subprocesses), the recommended pattern is:

**Option A: Call from Claude Code REPL** (Recommended)

```python
# In Claude Code session with MCP enabled
from pathlib import Path
import json
from upload_results import MonometerUploader

# Use MCP tools directly (available in Claude Code)
cultures_list = mcp__monomer_cloud__list_cultures(plate_id="PLATE_ID")
statuses_list = mcp__monomer_cloud__list_culture_statuses()

# Define wrapper functions
def update_status(culture_id, status_id, wells):
    return mcp__monomer_cloud__update_culture_status(
        culture_id=culture_id, status_id=status_id, wells=wells
    )

def add_comment(entity_type, entity_id, content):
    return mcp__monomer_cloud__add_comment(
        entity_type=entity_type, entity_id=entity_id, content=content
    )

# Upload results
uploader = MonometerUploader(confidence_threshold=0.80)
result = uploader.upload_results(
    plate_id="PLATE_ID",
    results_file="results/classifications.json",
    cultures_list=cultures_list,
    statuses_list=statuses_list,
    update_culture_status_fn=update_status,
    add_comment_fn=add_comment,
    dry_run=False
)

print(f"Updated: {result['wells_updated']} wells")
print(f"Flagged: {result['wells_flagged']} wells for review")
```

**Option B: From Python (requires auth token management)**

```bash
# Not recommended; requires handling auth externally
python upload_results.py --plate_id PLATE_ID \
                         --results results/classifications.json \
                         --dry_run  # Always dry-run in subprocess
```

#### MCP Tools Available

All tools are available in Claude Code with the `mcp__monomer_cloud__` prefix:

- `list_cultures(plate_id=...)`: Get cultures for a plate
- `list_culture_statuses()`: Get available status IDs
- `update_culture_status(culture_id, status_id, wells)`: Update well status
- `add_comment(entity_type, entity_id, content)`: Add review comment

#### Features

- Handles both old and new JSON output formats
- Configurable confidence threshold for flagging reviews
- Dry-run mode for validation
- Graceful error handling per-well (skip on missing culture_id, etc.)

---

## Complete Workflow Examples

### Scenario 1: Unknown Concentration (Adaptive Calibration)

When starting bead concentration is **unknown**, use calibration to measure it:

```
1. Prepare stock bead suspension (concentration unknown)
   └─ Fill stock_plate A1 with 5 mL bead suspension
   └─ Fill stock_plate A2 with buffer (for dilution)

2. Run calibration phase
   └─ export OT2_HOST=192.168.1.1  # or "simulate"
   └─ python protocol.py --phase calibration
   └─ Result: 24 wells plated (cols 1-3 at 1x/5x/25x)
   └─ ⏰ ~10 minutes

3. Image calibration wells (columns 1-3 only)
   └─ Use Cephla Squid to image columns 1-3
   └─ Save images to ./well_images/

4. Classify calibration wells
   └─ python classify_wells.py --image_dir ./well_images \
                                --columns 1,2,3 \
                                --output ./results/calibration.json

5. Estimate optimal dilution
   └─ python estimate_concentration.py \
       --input ./results/calibration.json
   └─ Output: "Recommended dilution factor: 8.3x"

6. Run main phase with optimal dilution
   └─ python protocol.py --phase main --dilution_factor 8.3
   └─ Result: 72 wells plated (cols 4-12 at 8.3x)
   └─ ⏰ ~15 minutes

7. Image full plate
   └─ Cephla Squid captures all 96 wells

8. Classify all wells
   └─ python classify_wells.py --image_dir ./well_images \
                                --output ./results/classifications.json

9. Upload to Culture Monitor (from Claude Code)
   └─ Use Claude Code MCP integration
   └─ See "MCP Integration" section

10. Scientists review flagged wells in Culture Monitor UI
```

### Scenario 2: Known Concentration (Direct Plating)

When starting bead concentration is **known**, skip calibration:

```
1. Prepare stock bead suspension (concentration known)
   └─ Concentration: 1000 beads/mL (example)
   └─ Fill stock_plate A1 with known suspension
   └─ Fill stock_plate A2 with buffer

2. Pre-calculate dilution factor
   └─ Known: C₀ = 1000 beads/mL
   └─ Target: λ = 0.5 beads/well
   └─ Calculation: D = (C₀ × V) / λ_target
   └─ Example: D = 8.0x
   └─ (Or use estimate_concentration.py for reference)

3. Skip calibration, go straight to main phase
   └─ export OT2_HOST=192.168.1.1  # or "simulate"
   └─ python protocol.py --phase main --dilution_factor 8.0
   └─ Result: 96 wells plated (full plate at 8.0x)
   └─ ⏰ ~20 minutes

4. Image full plate
   └─ Cephla Squid captures all 96 wells

5. Classify all wells
   └─ python classify_wells.py --image_dir ./well_images \
                                --output ./results/classifications.json

6. Upload to Culture Monitor (from Claude Code)

7. Scientists review flagged wells
```

### Execution Time Comparison

| Scenario | Phases | Time | Wells |
|----------|--------|------|-------|
| Unknown (Adaptive) | Calibration + Main | ~40 min | 24 + 72 = 96 |
| Known (Direct) | Main only | ~20 min | 96 |

### Testing with Synthetic Data

Run the demo without real equipment:

```bash
python example_workflow.py
```

This generates:
- Synthetic calibration data (columns 1-3)
- Concentration estimates
- Synthetic main plate results
- Shows expected single-cell percentages

Output files:
- `results/demo_calibration.json`
- `results/demo_concentration_estimate.json`
- `results/demo_main_plate.json`

---

## Validation & Testing

### Unit Tests (Synthetic Data)

```bash
# Test concentration estimation
python estimate_concentration.py --input results/test_calibration.json

# Expected output:
# ✓ Recommended dilution factor: ~6.0x
```

### Integration Tests (with simulated robot)

```bash
# Test calibration phase
export OT2_HOST=simulate
python protocol.py --phase calibration
# Expected: Connects robot simulator, plates 24 wells

# Test main phase
python protocol.py --phase main --dilution_factor 8.3
# Expected: Plates 72 wells at 8.3x dilution
```

### Dry-Run Mode (for MCP)

```python
# In Claude Code
result = uploader.upload_results(
    ...,
    dry_run=True  # Prints actions without executing
)
```

---

## Key Design Decisions

### 1. Two-Phase Protocol

**Why**: Allows measurement before committing full plate
- Phase 1 uses only 24 wells (3 columns)
- Informs Phase 2 dilution for main experiment
- Reduces waste if initial estimate is way off

### 2. Poisson Model

**Why**: Appropriate for bead counting (discrete, independent events)
- λ = average count per unit (well)
- Allows prediction from single dilution point
- Robust to bead distribution variations

### 3. MCP Integration via Claude Code

**Why**: Avoids token management in Python subprocesses
- Auth token stays in Claude Code session
- Cleaner error handling
- Supports interactive workflows (pause for imaging, etc.)

### 4. Backward-Compatible Output Formats

**Why**: Allows gradual migration from old to new code
- `classify_wells.py` outputs new `{classifications, density_by_column}` format
- `estimate_concentration.py` accepts both formats
- `upload_results.py` accepts both formats

---

## Future Enhancements

- [ ] Auto-calculate confidence intervals on dilution recommendation
- [ ] Adaptive resampling (more measurements if variance is high)
- [ ] Real-time image feedback during plating
- [ ] Integration with Monomer Culture Monitor for status updates
- [ ] Multi-dilution main experiment (test 2-3 nearby dilutions)
- [ ] Plate layout optimization (minimize tip changes, etc.)

---

## Troubleshooting

### Issue: Recommend dilution seems wrong

**Check:**
1. Are calibration wells correctly identified? (`--columns 1,2,3`)
2. Is blob detection working? (Check `density_by_column` values)
3. Is buffer available in stock_plate A2?

### Issue: Robot plating fails mid-phase

**Recover:**
1. Resume from last successful phase checkpoint
2. Check tip availability and deck layout
3. Verify pipette volumes don't exceed tip capacity

### Issue: MCP upload fails

**Check:**
1. Plate ID exists in Culture Monitor
2. Well positions match culture IDs (A1-H12)
3. Status names exist (check via `list_culture_statuses()`)

---

## Summary

The adaptive pipeline is now ready for deployment:

✅ **Phase 1**: Calibration protocol with multiple dilutions
✅ **Phase 2**: Concentration estimation from calibration results
✅ **Phase 3**: Main experiment at optimal dilution
✅ **Phase 4**: Well classification with density aggregation
✅ **Phase 5**: MCP integration framework for Culture Monitor

All components are modular, testable, and documented for the hackathon!
