"""
Example Workflow: Adaptive Single-Cell Cloning Pipeline

This script demonstrates the complete two-phase workflow:
1. Calibration phase: Plate columns 1-3 at different dilutions
2. Main phase: Plate columns 4-12 at optimal dilution (estimated from calibration)

Usage (with synthetic data for testing):
    python example_workflow.py

Usage (with real data):
    1. Run calibration: OT2_HOST=simulate python protocol.py --phase calibration
    2. Image the plate with Cephla Squid
    3. Classify calibration wells:
       python classify_wells.py --image_dir ./well_images --columns 1,2,3 \\
                                --output ./results/calibration.json
    4. Estimate dilution:
       python estimate_concentration.py --input ./results/calibration.json
    5. Run main phase:
       OT2_HOST=simulate python protocol.py --phase main --dilution_factor 8.3
    6. Image full plate
    7. Classify all wells:
       python classify_wells.py --image_dir ./well_images \\
                                --output ./results/classifications.json
    8. Upload results to Monomer Cloud (from Claude Code)
"""

import json
from pathlib import Path
from estimate_concentration import ConcentrationEstimator
from classify_wells import compute_density_by_column


def generate_synthetic_calibration_data() -> dict:
    """
    Generate synthetic classification data for calibration columns.

    Simulates:
    - Column 1 (1x dilution): High blob count (~3.0 avg)
    - Column 2 (5x dilution): Medium blob count (~0.6 avg)
    - Column 3 (25x dilution): Low blob count (~0.05 avg)
    """
    data = {
        "classifications": {},
        "density_by_column": {"1": 3.0, "2": 0.6, "3": 0.05},
    }

    # Column 1: 1x dilution (high density)
    for row in range(8):
        well = f"{chr(65 + row)}1"
        data["classifications"][well] = {
            "label": "multiple",
            "blob_count": 2.8 + row % 3,  # Vary between 2.8-4.8
            "confidence": 0.85,
            "notes": "Multiple blobs detected",
        }

    # Column 2: 5x dilution (medium density)
    for row in range(8):
        well = f"{chr(65 + row)}2"
        data["classifications"][well] = {
            "label": "single" if row % 3 != 0 else "empty",
            "blob_count": 0.5 + (row % 2) * 0.2,  # Vary between 0.5-0.7
            "confidence": 0.90,
            "notes": "Single or no blobs",
        }

    # Column 3: 25x dilution (low density)
    for row in range(8):
        well = f"{chr(65 + row)}3"
        data["classifications"][well] = {
            "label": "empty",
            "blob_count": 0.05 + (row % 2) * 0.02,  # Vary around 0.05
            "confidence": 0.95,
            "notes": "Empty well",
        }

    return data


def generate_synthetic_main_plate_data(dilution_factor: float) -> dict:
    """
    Generate synthetic classification data for main plate (columns 4-12).

    Simulates wells with dilution factor applied to achieve ~0.5 blobs/well target.
    """
    # Expected lambda at this dilution
    lambda_at_dilution = 3.0 / dilution_factor  # 3.0 is typical colony lambda

    data = {
        "classifications": {},
        "density_by_column": {},
    }

    # Generate wells for columns 4-12
    for col in range(4, 13):
        col_blobs = []
        for row in range(8):
            well = f"{chr(65 + row)}{col}"

            # Simulate Poisson distribution
            import random
            blob_count = random.poisson(lambda_at_dilution)

            # Classify based on blob count
            if blob_count == 0:
                label = "empty"
                confidence = 0.95
            elif blob_count == 1:
                label = "single"
                confidence = 0.90
            else:
                label = "multiple"
                confidence = 0.85

            data["classifications"][well] = {
                "label": label,
                "blob_count": blob_count,
                "confidence": confidence,
                "notes": f"Detected {blob_count} blob(s)",
            }
            col_blobs.append(blob_count)

        # Compute column average
        avg_blobs = sum(col_blobs) / len(col_blobs) if col_blobs else 0.0
        data["density_by_column"][str(col)] = round(avg_blobs, 2)

    return data


def demo_calibration_to_dilution_estimate():
    """Demonstrate the calibration → dilution estimation workflow."""

    print("\n" + "=" * 70)
    print("DEMO: Calibration → Dilution Estimation")
    print("=" * 70)

    # Step 1: Generate synthetic calibration data
    print("\n1. Generating synthetic calibration data...")
    calib_data = generate_synthetic_calibration_data()

    # Save it
    calib_path = Path("results/demo_calibration.json")
    calib_path.parent.mkdir(parents=True, exist_ok=True)
    with open(calib_path, "w") as f:
        json.dump(calib_data, f, indent=2)
    print(f"   Saved to {calib_path}")

    # Step 2: Estimate concentration
    print("\n2. Estimating optimal dilution factor...")
    estimator = ConcentrationEstimator(target_lambda=0.5)
    analysis = estimator.estimate_from_file(str(calib_path))

    if analysis.get("recommendation"):
        rec = analysis["recommendation"]
        recommended_dilution = rec["recommended_dilution_factor"]
        print(f"   ✓ Recommendation: {recommended_dilution:.1f}x dilution")
        print(f"     (Based on Column {rec['reference_column']}, "
              f"λ={rec['reference_lambda']:.2f})")
    else:
        print("   ✗ Could not generate recommendation")
        return

    # Save analysis
    analysis_path = Path("results/demo_concentration_estimate.json")
    with open(analysis_path, "w") as f:
        json.dump(analysis, f, indent=2)
    print(f"   Saved analysis to {analysis_path}")

    return recommended_dilution


def demo_main_plate_classification(dilution_factor: float):
    """Demonstrate classification of main plate after optimal dilution."""

    print("\n" + "=" * 70)
    print(f"DEMO: Main Plate Classification (at {dilution_factor:.1f}x dilution)")
    print("=" * 70)

    # Step 1: Generate synthetic main plate data
    print("\n1. Generating synthetic main plate data...")
    main_data = generate_synthetic_main_plate_data(dilution_factor)

    # Save it
    main_path = Path("results/demo_main_plate.json")
    main_path.parent.mkdir(parents=True, exist_ok=True)
    with open(main_path, "w") as f:
        json.dump(main_data, f, indent=2)
    print(f"   Saved to {main_path}")

    # Step 2: Analyze results
    print("\n2. Analyzing main plate results...")
    classifications = main_data["classifications"]

    # Count by label
    label_counts = {}
    for result in classifications.values():
        label = result["label"]
        label_counts[label] = label_counts.get(label, 0) + 1

    total = len(classifications)
    print(f"   Total wells: {total}")
    for label in ["empty", "single", "multiple"]:
        count = label_counts.get(label, 0)
        pct = 100.0 * count / total if total > 0 else 0.0
        print(f"     • {label}: {count} ({pct:.1f}%)")

    # Target should be ~50% single, ~25% empty, ~25% multiple
    single_pct = 100.0 * label_counts.get("single", 0) / total if total > 0 else 0.0
    print(f"\n   Single-cell wells: {single_pct:.1f}% (target: ~50%)")

    if 40 < single_pct < 60:
        print("   ✓ Dilution factor appears optimal!")
    elif single_pct < 40:
        print("   ⚠ Too many empty wells—consider higher dilution")
    else:
        print("   ⚠ Too many multi-cell wells—consider lower dilution")


def demo_mcp_upload_simulation():
    """Simulate the MCP upload workflow (without actual MCP calls)."""

    print("\n" + "=" * 70)
    print("DEMO: MCP Upload Simulation")
    print("=" * 70)

    from upload_results import MonometerUploader

    # Create synthetic cultures and statuses
    mock_cultures = [
        {"id": "CLTR_001", "well": "A1"},
        {"id": "CLTR_002", "well": "A2"},
        {"id": "CLTR_003", "well": "A3"},
    ]

    mock_statuses = [
        {"id": "STS_empty", "name": "empty"},
        {"id": "STS_single", "name": "single"},
        {"id": "STS_multiple", "name": "multiple"},
        {"id": "STS_uncertain", "name": "uncertain"},
    ]

    uploader = MonometerUploader(confidence_threshold=0.80)

    # Load main plate results
    main_path = Path("results/demo_main_plate.json")
    if main_path.exists():
        print(f"\n1. Loading results from {main_path}...")

        result = uploader.upload_results(
            plate_id="DEMO_PLATE",
            results_file=str(main_path),
            cultures_list=mock_cultures,
            statuses_list=mock_statuses,
            dry_run=True,  # No actual MCP calls
        )

        print(f"\n2. Summary:")
        print(f"   Wells updated: {result['wells_updated']}")
        print(f"   Wells flagged: {result['wells_flagged']}")
        print(f"   Comments added: {result['comments_added']}")
    else:
        print(f"   File not found: {main_path}")


if __name__ == "__main__":
    # Run the complete demo workflow
    print("\n" + "=" * 70)
    print("ADAPTIVE SINGLE-CELL CLONING PIPELINE - DEMO")
    print("=" * 70)

    # Phase 1: Calibration → Dilution Estimation
    recommended_dilution = demo_calibration_to_dilution_estimate()

    # Phase 2: Main Plate Classification
    if recommended_dilution:
        demo_main_plate_classification(recommended_dilution)

    # Phase 3: MCP Upload Simulation
    demo_mcp_upload_simulation()

    print("\n" + "=" * 70)
    print("✓ Demo complete!")
    print("=" * 70)
    print("\nNext steps:")
    print("  1. Review results in results/ directory")
    print("  2. Adapt parameters based on your bead suspension")
    print("  3. Run with real plate images and robot")
