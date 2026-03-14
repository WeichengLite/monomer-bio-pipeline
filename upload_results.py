"""
Monomer Cloud MCP Integration: Upload Classification Results

Reads per-well classification results (JSON) and uploads them to Culture Monitor
via the Monomer Cloud MCP API:
  - update_culture_status() for each well
  - add_comment() for uncertain/low-confidence wells

Usage:
    python upload_results.py --plate_id PLATE_001 \\
                             --results ./results/classifications.json \\
                             --confidence_threshold 0.80
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional


class MonometerUploader:
    """Upload classification results to Monomer Cloud via MCP."""

    def __init__(self, confidence_threshold: float = 0.80):
        """
        Initialize uploader.

        Args:
            confidence_threshold: Flag wells below this confidence for review
        """
        self.confidence_threshold = confidence_threshold
        self.status_id_map: Dict[str, str] = {}
        self.culture_id_map: Dict[str, str] = {}  # well position -> culture_id

    def map_well_to_culture(
        self,
        plate_id: str,
        cultures: List[Dict],
    ) -> Dict[str, str]:
        """
        Map well positions (A1, A2, ...) to culture IDs.

        Args:
            plate_id: Plate ID
            cultures: List of culture objects from list_cultures()

        Returns:
            Dict mapping well position -> culture_id
        """
        well_to_culture = {}
        for culture in cultures:
            well = culture.get("well", "")
            culture_id = culture.get("id", "")
            if well and culture_id:
                well_to_culture[well.upper()] = culture_id
        return well_to_culture

    def build_status_map(self, statuses: List[Dict]) -> Dict[str, str]:
        """
        Map classification labels to status IDs.

        Args:
            statuses: List of status objects from list_culture_statuses()

        Returns:
            Dict mapping label (e.g., "empty", "single") -> status_id
        """
        status_map = {}
        for status in statuses:
            name = status.get("name", "").lower()
            status_id = status.get("id", "")
            if name and status_id:
                status_map[name] = status_id
        return status_map

    def generate_comment(
        self,
        label: str,
        blob_count: int,
        confidence: float,
        notes: str,
    ) -> str:
        """Generate a comment for uncertain/low-confidence wells."""
        comment = f"**Classification: {label.upper()}** ({confidence:.0%} confidence)\n"
        comment += f"• Blobs detected: {blob_count}\n"
        comment += f"• Algorithm notes: {notes}\n"
        comment += "\n⚠ Please verify this well before proceeding."
        return comment

    def upload_results(
        self,
        plate_id: str,
        results_file: str,
        cultures_list: List[Dict],
        statuses_list: List[Dict],
        dry_run: bool = False,
    ) -> Dict:
        """
        Upload classification results to Monomer Cloud.

        Args:
            plate_id: Plate ID
            results_file: Path to classifications.json
            cultures_list: Output from list_cultures(plate_id=...)
            statuses_list: Output from list_culture_statuses()
            dry_run: If True, print actions without executing

        Returns:
            Dict with: wells_updated, wells_flagged, comments_added
        """
        # Load results JSON
        try:
            with open(results_file) as f:
                results = json.load(f)
        except FileNotFoundError:
            print(f"✗ Results file not found: {results_file}")
            return {}

        # Build maps
        self.culture_id_map = self.map_well_to_culture(plate_id, cultures_list)
        self.status_id_map = self.build_status_map(statuses_list)

        print(f"\n--- Uploading Results to Plate {plate_id} ---")
        print(f"  Mapping: {len(self.culture_id_map)} cultures found")
        print(f"  Statuses available: {list(self.status_id_map.keys())}")

        # Counters
        wells_updated = 0
        wells_flagged = 0
        comments_added = 0

        # Process each well
        for well_pos, result in results.items():
            label = result.get("label", "uncertain")
            confidence = result.get("confidence", 0.0)
            blob_count = result.get("blob_count", 0)
            notes = result.get("notes", "")

            # Get culture ID
            culture_id = self.culture_id_map.get(well_pos)
            if not culture_id:
                print(f"  ⚠ {well_pos}: culture_id not found (skip)")
                continue

            # Get status ID
            status_id = self.status_id_map.get(label)
            if not status_id:
                print(f"  ⚠ {well_pos}: status '{label}' not found (skip)")
                continue

            # Update status
            if not dry_run:
                # TODO: Call update_culture_status(culture_id, status_id, [well_pos])
                pass
            print(f"  ✓ {well_pos}: updated to {label} (id={status_id})")
            wells_updated += 1

            # Flag for review if uncertain or low confidence
            needs_review = (label == "uncertain") or (confidence < self.confidence_threshold)

            if needs_review:
                comment = self.generate_comment(label, blob_count, confidence, notes)
                if not dry_run:
                    # TODO: Call add_comment(entity_type="culture", entity_id=culture_id, content=comment)
                    pass
                print(f"    → Flagged for review (confidence: {confidence:.2f})")
                wells_flagged += 1
                comments_added += 1

        return {
            "wells_updated": wells_updated,
            "wells_flagged": wells_flagged,
            "comments_added": comments_added,
        }


def main():
    parser = argparse.ArgumentParser(
        description="Upload well classifications to Monomer Culture Monitor"
    )
    parser.add_argument("--plate_id", type=str, required=True, help="Plate ID (e.g., PLATE_001)")
    parser.add_argument(
        "--results",
        type=str,
        default="results/classifications.json",
        help="Path to classifications.json",
    )
    parser.add_argument(
        "--confidence_threshold",
        type=float,
        default=0.80,
        help="Confidence threshold for flagging as uncertain",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Print actions without uploading",
    )

    args = parser.parse_args()

    uploader = MonometerUploader(confidence_threshold=args.confidence_threshold)

    # TODO: In real execution, fetch these from MCP:
    #   cultures_list = list_cultures(plate_id=args.plate_id)
    #   statuses_list = list_culture_statuses()
    # For now, return empty lists to demonstrate structure

    print(f"\n✓ MCP Uploader initialized")
    print(f"  Plate ID: {args.plate_id}")
    print(f"  Results file: {args.results}")
    print(f"  Dry run: {args.dry_run}")

    # This is where MCP calls would happen
    # In a full implementation:
    #   1. list_cultures(plate_id=args.plate_id) to get cultures_list
    #   2. list_culture_statuses() to get statuses_list
    #   3. Call uploader.upload_results() with those lists
    #   4. For each well, call update_culture_status() and add_comment()

    print(f"\n✗ MCP integration not yet fully wired (see TODO in code)")
    print(f"  Next: Connect MCP tools in real Claude Code session")


if __name__ == "__main__":
    main()
