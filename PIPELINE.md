# AI-Assisted Single-Cell Cloning Pipeline

Complete documentation for the 3-stage pipeline implementation.

---

## Overview

This pipeline automates the workflow for single-cell isolation and QC:

1. **Dilution & Plating (OT-2)** — Serialize dilute a bead suspension and seed a 96-well plate
2. **Image Classification (OpenCV)** — Detect and classify objects per well (empty/single/multiple/uncertain)
3. **Culture Monitor Upload (Monomer MCP)** — Push results to Culture Monitor with flagging for human review

### Key Design Decisions

- **OpenCV for classification** — No ML training required; fast heuristics using blob detection
- **Confidence thresholding** — Wells below 80% confidence automatically flagged for review
- **Comments for context** — Uncertain wells include algorithmic rationale for reviewer

---

## Stage 1: Dilution & Plating Protocol

**File:** `protocol.py`

### Overview

The protocol performs:
1. Serial dilution (5x) from stock plate to intermediate deepwell
2. Seeding of all 96 wells of a flat-bottom plate

### Parameters

| Parameter | Value | Rationale |
|---|---|---|
| Target bead density | 0.5 beads/well | Poisson distribution: ~30% singles, ~60% empty, ~10% multi |
| Dilution factor | 5x | Calibrate to achieve target density |
| Source well | 24-well plate A1 | Stock suspension |
| Intermediate | 96-deepwell A1 | Diluted stock for plating |
| Destination | 96-flat-bottom A1-H12 | Final plated wells |
| Plate volume | 50 µL/well | Sufficient for imaging + future culture |

### Liquid Handling Steps

```
Step 1: Serial Dilution
  P1000: Aspirate 200 µL from stock_plate A1
         Dispense to deepwell_plate A1
         Mix (3 cycles, 200 µL)

Step 2: Plating
  P300: For each of 96 wells:
    Aspirate 50 µL from deepwell_plate A1
    Dispense to flat_bottom_plate [well]
```

### Deck Layout

| Slot | Labware | Channel |
|---|---|---|
| 1 | 24-well deepwell (10 mL) | Source |
| 2 | 96-well deepwell (2.2 mL) | Intermediate |
| 3 | 96-well flat-bottom (360 µL) | Destination |
| 6 | 200 µL tip rack (P300) | Plating |
| 9 | 1000 µL tip rack (P1000) | Dilution |

### Running the Protocol

**Simulation mode** (no hardware):
```bash
export OT2_HOST=simulate
python protocol.py
```

**Real hardware**:
```bash
export OT2_HOST=192.168.1.1  # OT-2 IP address
python protocol.py
```

### Expected Output

```
✓ Robot connected and deck loaded
  P1000 (channel 0): <Pipette object>
  P300 (channel 1): <Pipette object>

--- Phase 1: Serial Dilution ---
  Aspirated 200 µL from stock_plate[A1]
  Dispensed 200 µL into deepwell_plate[A1]
  Mixed deepwell_plate[A1] (3 cycles, 100 µL)

--- Phase 2: Plating 96-Well Plate ---
  Plated 12 wells (A12)
  Plated 24 wells (B12)
  ...
  Plated 96 wells (H12)

✓ Plating complete: 96 wells seeded
✓ Robot homed
✓ Disconnected
```

---

## Stage 2: Image Classification

**File:** `classify_wells.py`

### Overview

OpenCV-based classification using blob detection. No training data required.

### Algorithm

```
For each well image:
  1. Load grayscale image
  2. Gaussian blur (5×5, σ=1.5) to reduce noise
  3. Otsu's thresholding to isolate bright objects
  4. Find contours and filter by area
  5. Count valid blobs → classify → assign confidence

Classification rules:
  - 0 blobs → empty (confidence 95%)
  - 1 blob → single (confidence 90%)
  - 2+ blobs → multiple (confidence 85%)
  - Confidence < 80% → uncertain

Valid blob size: 50–5000 pixels (tunable)
```

### Key Parameters

| Parameter | Default | Purpose |
|---|---|---|
| `blob_min_area` | 50 px² | Filter out noise/debris |
| `blob_max_area` | 5000 px² | Filter out bright artifacts |
| `threshold_method` | `otsu` | Use Otsu's auto-threshold (vs. adaptive) |
| `confidence_threshold` | 0.80 | Flag wells below this for review |

### Running the Classifier

**Classify from local images**:
```bash
python classify_wells.py \
  --image_dir ./well_images \
  --output ./results/classifications.json
```

**Classify with custom blob parameters**:
```bash
python classify_wells.py \
  --image_dir ./well_images \
  --blob_min_area 75 \
  --blob_max_area 3000 \
  --confidence_threshold 0.85 \
  --output ./results/classifications.json
```

### Output Format

**File:** `results/classifications.json`

```json
{
  "A1": {
    "label": "single",
    "blob_count": 1,
    "confidence": 0.90,
    "notes": "Detected 1 blob(s) with otsu threshold"
  },
  "A2": {
    "label": "multiple",
    "blob_count": 3,
    "confidence": 0.85,
    "notes": "Detected 3 blob(s) with otsu threshold"
  },
  "A3": {
    "label": "uncertain",
    "blob_count": 2,
    "confidence": 0.62,
    "notes": "Detected 2 blob(s) with otsu threshold"
  },
  "A4": {
    "label": "empty",
    "blob_count": 0,
    "confidence": 0.95,
    "notes": "Detected 0 blob(s) with otsu threshold"
  }
}
```

### Summary Statistics

After classification, the tool prints a summary:

```
--- Summary ---
  empty: 48 wells (50.0%)
  single: 28 wells (29.2%)
  multiple: 12 wells (12.5%)
  uncertain: 8 wells (8.3%)

  ⚠ 8 wells flagged for review: A3, B5, C7, D2, E1, F4, G8, H11
```

---

## Stage 3: Monomer Cloud MCP Upload

**File:** `upload_results.py`

### Overview

Integrate classification results with Monomer Culture Monitor:
- Update per-well culture status (empty/single/multiple/uncertain)
- Add comments to uncertain/low-confidence wells explaining the decision
- Flag wells for human review

### MCP API Calls

The uploader uses three main MCP functions:

| Function | Purpose |
|---|---|
| `list_cultures(plate_id=...)` | Fetch all cultures on a plate → map well positions to culture IDs |
| `list_culture_statuses()` | Discover available status IDs (empty, single, multiple, uncertain) |
| `update_culture_status(culture_id, status_id)` | Set the status for a well |
| `add_comment(entity_type="culture", entity_id=..., content=...)` | Add a note to uncertain/low-confidence wells |

### Running the Uploader

**Dry-run mode** (preview without uploading):
```bash
python upload_results.py \
  --plate_id PLATE_001 \
  --results ./results/classifications.json \
  --dry_run
```

**Live upload**:
```bash
python upload_results.py \
  --plate_id PLATE_001 \
  --results ./results/classifications.json
```

### Comment Template

For any well classified as `uncertain` or with confidence < 80%, a comment is auto-generated:

```
**Classification: UNCERTAIN** (62% confidence)
• Blobs detected: 2
• Algorithm notes: Detected 2 blob(s) with otsu threshold

⚠ Please verify this well before proceeding.
```

This comment appears in the Culture Monitor UI, helping the reviewer understand why the algorithm flagged the well.

### Expected Output

```
--- Uploading Results to Plate PLATE_001 ---
  Mapping: 96 cultures found
  Statuses available: ['empty', 'single', 'multiple', 'uncertain']

  ✓ A1: updated to single (id=STS_single)
  ✓ A2: updated to multiple (id=STS_multiple)
    → Flagged for review (confidence: 0.62)
  ✓ A3: updated to uncertain (id=STS_uncertain)
    → Flagged for review (confidence: 0.50)
  ...

Uploaded: 96 wells updated, 8 wells flagged for review, 8 comments added
```

---

## End-to-End Workflow

### Timeline

1. **09:00** — Run `protocol.py` to seed the 96-well plate
2. **10:00** — Image plate with Cephla Squid microscope
3. **10:30** — Run `classify_wells.py` on microscope output
4. **11:00** — Run `upload_results.py` to push results to Culture Monitor
5. **11:30** — Scientists review flagged wells in Culture Monitor
6. **12:00** — Record final QC decisions and proceed to culture/expansion

### Data Flow Diagram

```
Stock Suspension
      ↓
   OT-2 (protocol.py)
      ↓
96-Well Plate
      ↓
Cephla Squid Microscope
      ↓
96 Well Images
      ↓
OpenCV Classifier (classify_wells.py)
      ↓
classifications.json
      ↓
Monomer MCP (upload_results.py)
      ↓
Culture Monitor (Human Review)
      ↓
QC Decision → Proceed to Culture
```

---

## Troubleshooting

### OT-2 Connection Issues

**Problem:** `ConnectionError: Cannot reach OT-2 at 192.168.1.1`

**Solution:**
1. Check robot is powered on and on the network
2. Ping the IP: `ping 192.168.1.1`
3. Try simulation mode first: `export OT2_HOST=simulate`

### Classification Issues

**Problem:** All wells classified as empty / very few singles detected

**Solution:**
1. Check image brightness and contrast
2. Tune `blob_min_area` and `blob_max_area` for your microscope
3. Try adaptive thresholding: `--threshold_method adaptive`

**Problem:** Too many uncertain wells

**Solution:**
1. Inspect the images visually — may need microscope recalibration
2. Increase `confidence_threshold` (e.g., 0.70) if you want to accept lower confidence
3. Run with `--blob_min_area 100` to filter smaller artifacts

### MCP Upload Issues

**Problem:** `culture_id not found` for some wells

**Solution:**
1. Verify plate_id is correct
2. Check that all wells have been initialized in Culture Monitor
3. Run `list_cultures(plate_id=...)` manually via MCP to diagnose

---

## Future Enhancements

1. **ML-based classification** — Fine-tune a CNN on labeled images for higher accuracy
2. **Image-based plate QC** — Detect bubbles, crystal formation, other artifacts
3. **Adaptive thresholding** — Per-well dynamic threshold based on local background
4. **Batch MCP upload** — Upload results for multiple plates simultaneously
5. **Web UI for review** — Custom interface to supplement Culture Monitor
