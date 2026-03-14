"""
Concentration Estimation via Poisson Model

Reads classification results from calibration wells (columns 1-3 at different dilutions)
and estimates the optimal dilution factor to achieve ~0.5 beads/well (single-cell target).

Usage:
    python estimate_concentration.py --input ./results/classifications.json \\
                                     --target_lambda 0.5

Input format (classifications.json):
    {
      "A1": {"label": "...", "blob_count": 3.2, ...},
      "A2": {"label": "...", "blob_count": 0.6, ...},
      "A3": {"label": "...", "blob_count": 0.05, ...},
      ...
    }

Output:
    - Prints recommended dilution factor
    - Saves analysis to results/concentration_estimate.json
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class ConcentrationEstimator:
    """Estimate bead concentration using Poisson model."""

    def __init__(self, target_lambda: float = 0.5):
        """
        Initialize estimator.

        Args:
            target_lambda: Target average blobs per well (0.5 for single-cell)
        """
        self.target_lambda = target_lambda

    def parse_well_column(self, well_pos: str) -> int:
        """Extract column number from well position (e.g., 'A1' -> 1)."""
        return int(well_pos[1:])

    def group_by_column(self, results: Dict[str, Dict]) -> Dict[int, List[float]]:
        """
        Group blob counts by column.

        Args:
            results: Classification results (well_pos -> {blob_count, ...})

        Returns:
            Dict mapping column number -> list of blob counts
        """
        columns = {}
        for well_pos, result in results.items():
            col = self.parse_well_column(well_pos)
            blob_count = result.get("blob_count", 0)
            if col not in columns:
                columns[col] = []
            columns[col].append(blob_count)
        return columns

    def estimate_lambda_observed(self, blob_counts: List[float]) -> float:
        """
        Estimate observed lambda (average blobs/well) from samples.

        Args:
            blob_counts: List of blob counts per well

        Returns:
            Average blob count (lambda_observed)
        """
        if not blob_counts:
            return 0.0
        return sum(blob_counts) / len(blob_counts)

    def estimate_dilution_factor(
        self,
        lambda_observed: float,
        known_dilution: Optional[float] = None,
    ) -> float:
        """
        Estimate required dilution factor to reach target_lambda.

        Poisson model: λ = C × V
          where C = concentration, V = volume, λ = expected blobs/well

        If we observe λ_obs at dilution D_known, then:
          C_obs = λ_obs / V
          C_stock = C_obs × D_known = (λ_obs / V) × D_known
          D_target = C_stock / C_target = (λ_obs × D_known) / λ_target

        If D_known is not provided (single-dilution case):
          D_target = λ_obs / λ_target (relative dilution)

        Args:
            lambda_observed: Observed average blobs per well
            known_dilution: If provided, interpret as absolute dilution from stock

        Returns:
            Recommended dilution factor for target_lambda
        """
        if lambda_observed == 0:
            return 1.0

        if known_dilution is not None:
            # Absolute dilution calculation
            recommended = (lambda_observed * known_dilution) / self.target_lambda
        else:
            # Relative dilution calculation
            recommended = lambda_observed / self.target_lambda

        return recommended

    def analyze_calibration_plate(
        self,
        results: Dict[str, Dict],
        dilutions: Dict[int, float] = None,
    ) -> Dict:
        """
        Analyze calibration columns and recommend dilution factor.

        Assumes:
          - Column 1: 1x dilution
          - Column 2: 5x dilution
          - Column 3: 25x dilution

        Args:
            results: Classification results
            dilutions: Optional override for column -> dilution mapping
                Default: {1: 1.0, 2: 5.0, 3: 25.0}

        Returns:
            Dict with analysis and recommendation
        """
        if dilutions is None:
            dilutions = {1: 1.0, 2: 5.0, 3: 25.0}

        columns = self.group_by_column(results)

        analysis = {
            "target_lambda": self.target_lambda,
            "column_analysis": {},
            "recommendation": None,
            "notes": [],
        }

        # Analyze each calibration column
        for col in sorted(columns.keys()):
            blob_counts = columns[col]
            lambda_obs = self.estimate_lambda_observed(blob_counts)
            dilution = dilutions.get(col, 1.0)

            col_analysis = {
                "column": col,
                "dilution_factor": dilution,
                "lambda_observed": lambda_obs,
                "well_count": len(blob_counts),
                "blobs_per_well_range": (
                    f"{min(blob_counts):.2f} - {max(blob_counts):.2f}"
                    if blob_counts
                    else "N/A"
                ),
            }

            analysis["column_analysis"][col] = col_analysis

        # Recommend dilution factor: use the column closest to target_lambda
        best_col = None
        best_error = float("inf")
        for col, col_data in analysis["column_analysis"].items():
            lambda_obs = col_data["lambda_observed"]
            error = abs(lambda_obs - self.target_lambda)
            if error < best_error:
                best_error = error
                best_col = col

        if best_col is not None and best_col in dilutions:
            col_data = analysis["column_analysis"][best_col]
            lambda_obs = col_data["lambda_observed"]
            known_dilution = col_data["dilution_factor"]

            # Use best column as reference for absolute dilution calculation
            recommended = self.estimate_dilution_factor(lambda_obs, known_dilution)
            analysis["recommendation"] = {
                "reference_column": best_col,
                "reference_lambda": lambda_obs,
                "reference_dilution": known_dilution,
                "recommended_dilution_factor": recommended,
            }
            analysis["notes"].append(
                f"Based on Column {best_col} (λ={lambda_obs:.2f}, "
                f"dilution={known_dilution}x)"
            )
        else:
            analysis["notes"].append(
                "Warning: Unable to recommend (no calibration columns found)"
            )

        return analysis

    def estimate_from_file(self, input_file: str, dilutions: Optional[Dict] = None) -> Dict:
        """
        Load results from JSON and estimate concentration.

        Args:
            input_file: Path to classifications.json (new format with density_by_column)
            dilutions: Optional column->dilution mapping

        Returns:
            Analysis dict
        """
        try:
            with open(input_file) as f:
                data = json.load(f)
        except FileNotFoundError:
            print(f"✗ File not found: {input_file}")
            return {}

        # Handle both old format (bare results) and new format (with density_by_column)
        if "classifications" in data:
            results = data["classifications"]
        else:
            results = data

        return self.analyze_calibration_plate(results, dilutions)


def main():
    parser = argparse.ArgumentParser(
        description="Estimate bead concentration from calibration well classifications"
    )
    parser.add_argument(
        "--input",
        type=str,
        required=True,
        help="Path to classifications.json from calibration columns",
    )
    parser.add_argument(
        "--target_lambda",
        type=float,
        default=0.5,
        help="Target average blobs per well (default: 0.5 for single-cell)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="results/concentration_estimate.json",
        help="Output JSON file path",
    )

    args = parser.parse_args()

    # Create output directory
    output_dir = Path(args.output).parent
    output_dir.mkdir(parents=True, exist_ok=True)

    # Initialize estimator
    estimator = ConcentrationEstimator(target_lambda=args.target_lambda)

    # Estimate
    print(f"\n--- Estimating Concentration from {args.input} ---")
    analysis = estimator.estimate_from_file(args.input)

    if not analysis:
        print("✗ Failed to analyze results")
        sys.exit(1)

    # Print results
    print(f"\nTarget lambda (avg blobs/well): {analysis['target_lambda']}")

    if analysis.get("column_analysis"):
        print("\nCalibration Column Analysis:")
        for col in sorted(analysis["column_analysis"].keys()):
            col_data = analysis["column_analysis"][col]
            print(
                f"  Column {col} ({col_data['dilution_factor']}x dilution): "
                f"λ={col_data['lambda_observed']:.2f} "
                f"({col_data['well_count']} wells, "
                f"{col_data['blobs_per_well_range']} blobs)"
            )

    if analysis["recommendation"]:
        rec = analysis["recommendation"]
        print(f"\n✓ Recommendation:")
        print(f"  Reference: Column {rec['reference_column']} "
              f"(λ={rec['reference_lambda']:.2f}, "
              f"{rec['reference_dilution']}x)")
        print(f"  → Recommended dilution factor: {rec['recommended_dilution_factor']:.1f}x")
    else:
        print("\n✗ Could not generate recommendation")

    for note in analysis.get("notes", []):
        print(f"  • {note}")

    # Save results
    with open(args.output, "w") as f:
        json.dump(analysis, f, indent=2)
    print(f"\n✓ Analysis saved to {args.output}")


if __name__ == "__main__":
    main()
