"""
OT-2 Dilution & Plating Protocol for Single-Cell Cloning

Performs serial dilution of a bead suspension and seeds a 96-well plate
to maximize single-bead occupancy (~0.5 beads/well target).

Usage:
    export OT2_HOST=192.168.1.1  # or "simulate" for offline mode
    python protocol.py
"""

import asyncio
import os
from pylabrobot.liquid_handling import LiquidHandler
from pylabrobot.opentrons import OT2


async def run_protocol():
    """Run the dilution and plating protocol."""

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

        # --- SERIAL DILUTION STEP ---
        # Target: ~0.5 beads/well in final plating
        # Assuming stock concentration C0, we dilute to C_target
        # For demonstration: 5x serial dilution from stock to intermediate deepwell

        print("\n--- Phase 1: Serial Dilution ---")

        # Dilution parameters
        dilution_factor = 5.0
        source_well = stock_plate.get_well("A1")
        target_well = deepwell_plate.get_well("A1")

        dilution_volume = 400  # µL total per well for mixing
        transfer_volume = 200  # µL to transfer for dilution

        # Pick tips
        await pipette_p1000.pick_up_tip(tip_rack_p1000[0])

        # Aspirate from stock
        await pipette_p1000.aspirate(source_well, volume=transfer_volume)
        print(f"  Aspirated {transfer_volume} µL from {source_well.name}")

        # Dispense into intermediate well
        await pipette_p1000.dispense(target_well, volume=transfer_volume)
        print(f"  Dispensed {transfer_volume} µL into {target_well.name}")

        # Mix to distribute evenly
        await pipette_p1000.mix(target_well, volume=dilution_volume // 2, num_cycles=3)
        print(f"  Mixed {target_well.name} (3 cycles, {dilution_volume // 2} µL)")

        # Return tip
        await pipette_p1000.return_tip(tip_rack_p1000[0])

        # --- PLATING STEP ---
        print("\n--- Phase 2: Plating 96-Well Plate ---")

        # Plate volume per well (to achieve ~0.5 beads/well)
        plate_volume = 50  # µL per well

        # Iterate through all 96 wells
        well_count = 0
        for well in flat_bottom_plate.all_wells():
            # Pick a new tip every 8 wells (optional: can optimize)
            if well_count % 8 == 0:
                tip_index = well_count // 8
                if tip_index < len(tip_rack_p300):
                    await pipette_p300.pick_up_tip(tip_rack_p300[tip_index])
                    print(f"  Picked tip {tip_index} (well {well.name})")

            # Aspirate from intermediate well
            await pipette_p300.aspirate(target_well, volume=plate_volume)

            # Dispense into destination well
            await pipette_p300.dispense(well, volume=plate_volume)

            well_count += 1
            if well_count % 12 == 0:
                print(f"  Plated {well_count} wells ({chr(64 + well_count // 12)}12)")

        # Return final tip
        if (well_count - 1) // 8 < len(tip_rack_p300):
            await pipette_p300.return_tip(tip_rack_p300[(well_count - 1) // 8])

        print(f"\n✓ Plating complete: {well_count} wells seeded")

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
    asyncio.run(run_protocol())
