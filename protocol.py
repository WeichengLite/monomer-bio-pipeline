"""
OT-2 Dilution & Plating Protocol for Single-Cell Cloning

Performs adaptive dilution of a bead suspension.

SCENARIO 1: Unknown Concentration (Adaptive)
  1. Run calibration phase to measure concentration
  2. Estimate optimal dilution from calibration results
  3. Run main phase with optimal dilution

SCENARIO 2: Known Concentration (Direct)
  1. Skip calibration, go straight to main phase
  2. Use pre-calculated dilution factor

Usage:

  # Scenario 1: Unknown concentration (adaptive)
  export OT2_HOST=192.168.1.1
  python protocol.py --phase calibration
  # ... image, classify, estimate dilution ...
  python protocol.py --phase main --dilution_factor 8.3

  # Scenario 2: Known concentration (direct)
  export OT2_HOST=192.168.1.1
  python protocol.py --phase main --dilution_factor 5.0
"""

import argparse
import asyncio
import os
from pylabrobot.liquid_handling import LiquidHandler
from pylabrobot.opentrons import OT2


async def plate_calibration_columns(robot, pipette_p1000, pipette_p300, tip_rack_p1000, tip_rack_p300, stock_plate, deepwell_plate, flat_bottom_plate):
    """
    Phase 1: Plate calibration columns (1-3) at different dilutions.

    Column 1: 1x dilution (50 µL undiluted)
    Column 2: 5x dilution (10 µL + 40 µL buffer)
    Column 3: 25x dilution (2 µL + 48 µL buffer)
    """
    print("\n--- Phase 1: Plating Calibration Columns (1-3) ---")

    source_well = stock_plate.get_well("A1")

    # Calibration setup: [(column, dilution_factor, sample_vol, buffer_vol)]
    calibrations = [
        (1, 1.0, 50, 0),    # Column 1: 1x (50 µL undiluted)
        (2, 5.0, 10, 40),   # Column 2: 5x (10 µL + 40 µL buffer)
        (3, 25.0, 2, 48),   # Column 3: 25x (2 µL + 48 µL buffer)
    ]

    for col_num, dilution, sample_vol, buffer_vol in calibrations:
        print(f"\n  Column {col_num} ({dilution}x dilution):")

        # Prepare intermediate well in deepwell plate for this dilution
        intermediate_well = deepwell_plate.get_well(f"A{col_num}")

        # Pick tip
        await pipette_p1000.pick_up_tip(tip_rack_p1000[col_num - 1])

        # Aspirate sample from stock
        if sample_vol > 0:
            await pipette_p1000.aspirate(source_well, volume=sample_vol)
            print(f"    Aspirated {sample_vol} µL from stock")

        # Dispense into intermediate well
        await pipette_p1000.dispense(intermediate_well, volume=sample_vol)

        # Add buffer if needed
        if buffer_vol > 0:
            # Use buffer from A2 of stock plate (assumed)
            buffer_well = stock_plate.get_well("A2")
            await pipette_p1000.aspirate(buffer_well, volume=buffer_vol)
            await pipette_p1000.dispense(intermediate_well, volume=buffer_vol)
            print(f"    Added {buffer_vol} µL buffer (total: {sample_vol + buffer_vol} µL)")
        else:
            print(f"    Total volume: {sample_vol} µL")

        # Mix
        mix_volume = (sample_vol + buffer_vol) // 2 if (sample_vol + buffer_vol) > 0 else 25
        await pipette_p1000.mix(intermediate_well, volume=mix_volume, num_cycles=3)
        await pipette_p1000.return_tip(tip_rack_p1000[col_num - 1])

        # Plate 8 wells per column (A-H) × column number
        plate_volume = 50  # µL per well
        well_count = 0

        for row_idx in range(8):  # A-H
            well_pos = f"{chr(65 + row_idx)}{col_num}"
            well = flat_bottom_plate.get_well(well_pos)

            # Pick tip for this well
            if well_count % 8 == 0:
                tip_idx = (col_num - 1) * 8 + well_count
                if tip_idx < len(tip_rack_p300):
                    await pipette_p300.pick_up_tip(tip_rack_p300[tip_idx])

            # Aspirate and dispense
            await pipette_p300.aspirate(intermediate_well, volume=plate_volume)
            await pipette_p300.dispense(well, volume=plate_volume)

            well_count += 1

        # Return final tip
        if well_count > 0:
            tip_idx = (col_num - 1) * 8 + (well_count - 1)
            if tip_idx < len(tip_rack_p300):
                await pipette_p300.return_tip(tip_rack_p300[tip_idx])

        print(f"    Plated {well_count} wells in column {col_num}")

    print(f"\n✓ Calibration plating complete (24 wells in columns 1-3)")


async def plate_main_wells(robot, pipette_p1000, pipette_p300, tip_rack_p1000, tip_rack_p300, stock_plate, deepwell_plate, flat_bottom_plate, dilution_factor: float):
    """
    Phase 2: Plate main experiment (columns 4-12) at optimal dilution factor.

    Args:
        dilution_factor: Recommended dilution (e.g., 8.3x from estimate_concentration.py)
    """
    print(f"\n--- Phase 2: Plating Main Columns (4-12) at {dilution_factor:.1f}x Dilution ---")

    source_well = stock_plate.get_well("A1")
    buffer_well = stock_plate.get_well("A2")
    intermediate_well = deepwell_plate.get_well("A1")  # Reuse A1 for main dilution

    # Calculate volumes for this dilution
    # Target: total of 100 µL for mixing (can adjust)
    total_vol = 100
    sample_vol = total_vol / dilution_factor
    buffer_vol = total_vol - sample_vol

    print(f"  Dilution calculation: {sample_vol:.1f} µL sample + {buffer_vol:.1f} µL buffer")

    # Pick tip
    await pipette_p1000.pick_up_tip(tip_rack_p1000[0])

    # Aspirate and dilute
    await pipette_p1000.aspirate(source_well, volume=sample_vol)
    await pipette_p1000.dispense(intermediate_well, volume=sample_vol)
    await pipette_p1000.aspirate(buffer_well, volume=buffer_vol)
    await pipette_p1000.dispense(intermediate_well, volume=buffer_vol)

    # Mix
    await pipette_p1000.mix(intermediate_well, volume=50, num_cycles=3)
    await pipette_p1000.return_tip(tip_rack_p1000[0])

    # Plate columns 4-12 (9 columns × 8 rows = 72 wells)
    plate_volume = 50  # µL per well
    total_wells = 0

    for col_num in range(4, 13):  # Columns 4-12
        for row_idx in range(8):  # A-H
            well_pos = f"{chr(65 + row_idx)}{col_num}"
            well = flat_bottom_plate.get_well(well_pos)

            # Pick tip every 8 wells
            if total_wells % 8 == 0:
                tip_idx = total_wells // 8
                if tip_idx < len(tip_rack_p300):
                    await pipette_p300.pick_up_tip(tip_rack_p300[tip_idx])

            # Aspirate and dispense
            await pipette_p300.aspirate(intermediate_well, volume=plate_volume)
            await pipette_p300.dispense(well, volume=plate_volume)

            total_wells += 1

        if (col_num - 3) % 3 == 0:
            print(f"  Plated columns 4-{col_num} ({total_wells} wells)")

    # Return final tip
    if total_wells > 0:
        tip_idx = (total_wells - 1) // 8
        if tip_idx < len(tip_rack_p300):
            await pipette_p300.return_tip(tip_rack_p300[tip_idx])

    print(f"\n✓ Main plating complete ({total_wells} wells in columns 4-12)")


async def run_protocol(phase: str, dilution_factor: float = None):
    """
    Run the dilution and plating protocol in specified phase.

    Args:
        phase: "calibration" or "main"
        dilution_factor: Required for "main" phase
    """

    # Initialize robot backend based on OT2_HOST
    ot2_host = os.environ.get("OT2_HOST", "simulate")

    if ot2_host == "simulate":
        from pylabrobot.opentrons.backends import OpentronsOT2Simulator
        backend = OpentronsOT2Simulator()
    else:
        from pylabrobot.opentrons.backends import OpentronsOT2Backend
        backend = OpentronsOT2Backend(host=ot2_host)

    robot = OT2(backend=backend)

    try:
        await robot.connect()

        # Load deck (reuse layout from monomer_example.py)
        from pylabrobot.resources import (
            plate_24_deepwell_10ml,
            plate_96_deepwell_2200ul,
            plate_96_flat_bottom_360ul,
            tip_rack_200ul,
            tip_rack_1000ul,
        )

        # Deck setup
        stock_plate = plate_24_deepwell_10ml(name="stock_plate")
        deepwell_plate = plate_96_deepwell_2200ul(name="deepwell_plate")
        flat_bottom_plate = plate_96_flat_bottom_360ul(name="flat_bottom_plate")
        tip_rack_p300 = tip_rack_200ul(name="tip_rack_p300")
        tip_rack_p1000 = tip_rack_1000ul(name="tip_rack_p1000")

        await robot.deck.assign_child_resource(stock_plate, slot=1)
        await robot.deck.assign_child_resource(deepwell_plate, slot=2)
        await robot.deck.assign_child_resource(flat_bottom_plate, slot=3)
        await robot.deck.assign_child_resource(tip_rack_p300, slot=6)
        await robot.deck.assign_child_resource(tip_rack_p1000, slot=9)

        # Get pipettes
        pipette_p1000 = robot.head[0]
        pipette_p300 = robot.head[1]

        print("✓ Robot connected and deck loaded")
        print(f"  P1000 (channel 0): {pipette_p1000}")
        print(f"  P300 (channel 1): {pipette_p300}")

        # Run phase-specific protocol
        if phase == "calibration":
            await plate_calibration_columns(
                robot, pipette_p1000, pipette_p300, tip_rack_p1000, tip_rack_p300,
                stock_plate, deepwell_plate, flat_bottom_plate
            )
        elif phase == "main":
            if dilution_factor is None:
                print("✗ Error: --dilution_factor required for phase 'main'")
                raise ValueError("Missing required argument: --dilution_factor")
            await plate_main_wells(
                robot, pipette_p1000, pipette_p300, tip_rack_p1000, tip_rack_p300,
                stock_plate, deepwell_plate, flat_bottom_plate, dilution_factor
            )
        else:
            print(f"✗ Unknown phase: {phase}")
            raise ValueError(f"Unknown phase: {phase}")

        # Home robot
        await robot.home()
        print("✓ Robot homed")

    except Exception as e:
        print(f"✗ Error: {e}")
        try:
            await robot.discard_tips()
            await robot.home()
        except Exception as cleanup_error:
            print(f"  Cleanup error: {cleanup_error}")
        raise
    finally:
        await robot.disconnect()
        print("✓ Disconnected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="OT-2 Adaptive Single-Cell Cloning Protocol",
        epilog="""
Examples:
  # Scenario 1: Unknown concentration (measure via calibration)
  python protocol.py --phase calibration

  # Scenario 2: Known concentration (skip to main)
  python protocol.py --phase main --dilution_factor 5.0
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--phase",
        type=str,
        choices=["calibration", "main"],
        required=True,
        help="Protocol phase: 'calibration' (measure cols 1-3) or 'main' (plate cols 4-12)",
    )
    parser.add_argument(
        "--dilution_factor",
        type=float,
        default=None,
        help="Dilution factor for main phase. Required if --phase main",
    )

    args = parser.parse_args()

    # Validate: main phase requires dilution_factor
    if args.phase == "main" and args.dilution_factor is None:
        parser.error("--dilution_factor is required for --phase main")

    asyncio.run(run_protocol(phase=args.phase, dilution_factor=args.dilution_factor))
