"""
OpenCV-based Well Classification Pipeline

Classifies wells as empty, single, multiple, or uncertain based on blob detection.

Usage:
    # Option A: Classify images from a local directory
    python classify_wells.py --image_dir ./well_images --output ./results/classifications.json

    # Option B: Classify images from Monomer Cloud by plate ID
    python classify_wells.py --plate_id PLATE_001 --output ./results/classifications.json
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np


class WellClassifier:
    """OpenCV-based well image classifier."""

    def __init__(
        self,
        blob_min_area: int = 50,
        blob_max_area: int = 5000,
        threshold_method: str = "otsu",
        confidence_threshold: float = 0.80,
    ):
        """
        Initialize classifier.

        Args:
            blob_min_area: Minimum blob area in pixels (filter debris)
            blob_max_area: Maximum blob area in pixels (filter artifacts)
            threshold_method: "otsu" or "adaptive"
            confidence_threshold: Confidence cutoff for flagging as uncertain
        """
        self.blob_min_area = blob_min_area
        self.blob_max_area = blob_max_area
        self.threshold_method = threshold_method
        self.confidence_threshold = confidence_threshold

    def classify_image(self, image_path: str) -> Dict:
        """
        Classify a single well image.

        Args:
            image_path: Path to well image

        Returns:
            Dict with keys: label, blob_count, confidence, notes
        """
        try:
            # Load image
            img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
            if img is None:
                return {
                    "label": "uncertain",
                    "blob_count": 0,
                    "confidence": 0.0,
                    "notes": f"Failed to load image: {image_path}",
                }

            # Preprocess: blur to reduce noise
            blurred = cv2.GaussianBlur(img, (5, 5), 1.5)

            # Threshold
            if self.threshold_method == "otsu":
                _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            else:  # adaptive
                binary = cv2.adaptiveThreshold(
                    blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
                )

            # Find contours (blobs)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            # Filter contours by area
            valid_blobs = []
            for contour in contours:
                area = cv2.contourArea(contour)
                if self.blob_min_area <= area <= self.blob_max_area:
                    valid_blobs.append(contour)

            blob_count = len(valid_blobs)

            # Classify
            if blob_count == 0:
                label = "empty"
                confidence = 0.95  # Very confident in empty
            elif blob_count == 1:
                label = "single"
                confidence = 0.90  # High confidence in single
            elif blob_count >= 2:
                label = "multiple"
                confidence = 0.85  # Slightly less confident (may include debris)
            else:
                label = "uncertain"
                confidence = 0.0

            # Lower confidence if threshold is below cutoff
            if confidence < self.confidence_threshold:
                label = "uncertain"

            notes = f"Detected {blob_count} blob(s) with {self.threshold_method} threshold"

            return {
                "label": label,
                "blob_count": blob_count,
                "confidence": float(confidence),
                "notes": notes,
            }

        except Exception as e:
            return {
                "label": "uncertain",
                "blob_count": 0,
                "confidence": 0.0,
                "notes": f"Classification error: {str(e)}",
            }

    def parse_well_column(self, well_pos: str) -> int:
        """Extract column number from well position (e.g., 'A1' -> 1)."""
        try:
            return int(well_pos[1:])
        except (ValueError, IndexError):
            return -1

    def classify_directory(self, image_dir: str, columns: List[int] = None) -> Dict[str, Dict]:
        """
        Classify all images in a directory.

        Args:
            image_dir: Directory containing well images (e.g., A1.tiff, A2.tiff, ...)
            columns: Optional list of column numbers to classify (e.g., [1, 2, 3])
                     If None, classify all wells

        Returns:
            Dict mapping well position to classification result
        """
        results = {}
        image_path = Path(image_dir)

        if not image_path.exists():
            print(f"✗ Directory not found: {image_dir}")
            return results

        # Glob for image files
        image_files = sorted(
            list(image_path.glob("*.tiff"))
            + list(image_path.glob("*.tif"))
            + list(image_path.glob("*.jpg"))
            + list(image_path.glob("*.png"))
        )

        print(f"Found {len(image_files)} image(s) in {image_dir}")

        # Filter by columns if specified
        if columns:
            image_files = [
                f for f in image_files
                if self.parse_well_column(f.stem.upper()) in columns
            ]
            print(f"  (filtered to {len(image_files)} in columns {columns})")

        for img_file in image_files:
            well_name = img_file.stem.upper()  # e.g., "A1" from "a1.tiff"
            result = self.classify_image(str(img_file))
            results[well_name] = result
            print(f"  {well_name}: {result['label']} (confidence: {result['confidence']:.2f})")

        return results


def generate_well_positions() -> List[str]:
    """Generate all 96-well plate positions (A1-H12)."""
    positions = []
    for row in range(8):  # A-H
        for col in range(1, 13):  # 1-12
            positions.append(f"{chr(65 + row)}{col}")
    return positions


def compute_density_by_column(results: Dict[str, Dict]) -> Dict[str, float]:
    """
    Compute average blob density per column.

    Args:
        results: Classification results (well_pos -> {blob_count, ...})

    Returns:
        Dict mapping column number (as string) -> average blobs/well
    """
    columns = {}
    for well_pos, result in results.items():
        try:
            col = int(well_pos[1:])
            blob_count = result.get("blob_count", 0)
            if col not in columns:
                columns[col] = []
            columns[col].append(blob_count)
        except (ValueError, IndexError):
            continue

    # Compute averages
    density_by_column = {}
    for col in sorted(columns.keys()):
        avg_density = sum(columns[col]) / len(columns[col]) if columns[col] else 0.0
        density_by_column[str(col)] = round(avg_density, 2)

    return density_by_column


def main():
    parser = argparse.ArgumentParser(
        description="Classify well images as empty/single/multiple/uncertain"
    )
    parser.add_argument(
        "--image_dir",
        type=str,
        default=None,
        help="Directory containing well images (e.g., A1.tiff)",
    )
    parser.add_argument(
        "--plate_id",
        type=str,
        default=None,
        help="Monomer Cloud plate ID (future: fetch images via MCP)",
    )
    parser.add_argument(
        "--columns",
        type=str,
        default=None,
        help="Comma-separated list of columns to classify (e.g., '1,2,3')",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="results/classifications.json",
        help="Output JSON file path",
    )
    parser.add_argument(
        "--blob_min_area",
        type=int,
        default=50,
        help="Minimum blob area in pixels",
    )
    parser.add_argument(
        "--blob_max_area",
        type=int,
        default=5000,
        help="Maximum blob area in pixels",
    )
    parser.add_argument(
        "--confidence_threshold",
        type=float,
        default=0.80,
        help="Confidence threshold for flagging as uncertain",
    )

    args = parser.parse_args()

    # Validate inputs
    if args.image_dir is None and args.plate_id is None:
        print("✗ Either --image_dir or --plate_id must be provided")
        sys.exit(1)

    # Parse columns filter if provided
    columns_filter = None
    if args.columns:
        try:
            columns_filter = [int(c.strip()) for c in args.columns.split(",")]
        except ValueError:
            print(f"✗ Invalid columns format: {args.columns} (expected comma-separated integers)")
            sys.exit(1)

    # Create output directory
    output_dir = Path(args.output).parent
    output_dir.mkdir(parents=True, exist_ok=True)

    # Initialize classifier
    classifier = WellClassifier(
        blob_min_area=args.blob_min_area,
        blob_max_area=args.blob_max_area,
        confidence_threshold=args.confidence_threshold,
    )

    # Classify
    if args.image_dir:
        print(f"\n--- Classifying images from {args.image_dir} ---")
        results = classifier.classify_directory(args.image_dir, columns=columns_filter)
    else:
        print(f"\n--- Classifying plate {args.plate_id} (via Monomer Cloud) ---")
        print("  [Future: fetch images via MCP]")
        # TODO: Implement MCP-based image fetching
        results = {}

    # Compute density by column
    density_by_column = compute_density_by_column(results)

    # Build output with density summary
    output_data = {
        "classifications": results,
        "density_by_column": density_by_column,
    }

    # Save results
    output_path = Path(args.output)
    with open(output_path, "w") as f:
        json.dump(output_data, f, indent=2)

    print(f"\n✓ Results saved to {output_path}")

    # Summary statistics
    label_counts = {}
    for result in results.values():
        label = result["label"]
        label_counts[label] = label_counts.get(label, 0) + 1

    print("\n--- Summary ---")
    for label in ["empty", "single", "multiple", "uncertain"]:
        count = label_counts.get(label, 0)
        pct = 100.0 * count / len(results) if results else 0.0
        print(f"  {label}: {count} wells ({pct:.1f}%)")

    if density_by_column:
        print("\n--- Density by Column ---")
        for col in sorted(density_by_column.keys(), key=lambda x: int(x)):
            print(f"  Column {col}: {density_by_column[col]} blobs/well")

    uncertain_wells = [k for k, v in results.items() if v["label"] == "uncertain"]
    if uncertain_wells:
        print(f"\n  ⚠ {len(uncertain_wells)} wells flagged for review: {', '.join(uncertain_wells)}")


if __name__ == "__main__":
    main()
