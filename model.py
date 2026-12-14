"""model.py - how much energy the car uses per km.

This is a SIMPLIFIED energy model (good enough for a hackathon, not for engineering).
"""

# The cars you can pick. The first one is the made-up default the demo uses.
# Real models use APPROXIMATE public figures; base_kwh_km is our own estimate.
#   battery_kwh: usable battery size
#   base_kwh_km: use per km at 80 km/h and 22 C on a flat road
#   mass_kg:     car + driver
#   max_dc_kw:   fastest DC charging the car accepts
#   model:       stand-in 3D car shape (files in static/models, Kenney Car Kit, CC0)
#   real_model:  optional lookalike model from Sketchfab, static/models/real/<name>.glb
#                (shown instead of the stand-in when the file is there), with its credit line
CARS = {
    "Compact EV (40 kWh)": {"battery_kwh": 40, "base_kwh_km": 0.16, "mass_kg": 1500, "max_dc_kw": 50,
                            "model": "hatchback-sports"},
    "Tata Tiago EV (24 kWh)": {"battery_kwh": 24, "base_kwh_km": 0.13, "mass_kg": 1300, "max_dc_kw": 25,
                               "model": "hatchback-sports",
                               "real_model": "tiago", "credit": '"Tata Tiago" by BHP3D, CC BY 4.0',
                               "credit_url": "https://sketchfab.com/3d-models/7ae10b287a184453b19a83ed5b37c007"},
    "Tata Nexon EV (45 kWh)": {"battery_kwh": 45, "base_kwh_km": 0.15, "mass_kg": 1650, "max_dc_kw": 60,
                               "model": "suv",
                               "real_model": "nexon", "credit": '"Nexon EV" by playmode280513, CC BY 4.0',
                               "credit_url": "https://sketchfab.com/3d-models/40790258d6b343b6ac9f92d305a6ba73"},
    "MG ZS EV (50 kWh)": {"battery_kwh": 50, "base_kwh_km": 0.17, "mass_kg": 1700, "max_dc_kw": 50,
                          "model": "suv-luxury",
                          "real_model": "mg-zs", "credit": '"3D Scanned MG ZS (2017)" by agentmooshroom5, CC BY 4.0',
                          "credit_url": "https://sketchfab.com/3d-models/312b4d32457c40e098304077c6a95ec8"},
    "Hyundai Ioniq 5 (72.6 kWh)": {"battery_kwh": 72.6, "base_kwh_km": 0.17, "mass_kg": 2100, "max_dc_kw": 220,
                                   "model": "sedan-sports",
                                   "real_model": "ioniq5", "credit": '"Hyundai Ioniq 5 - Lowpoly" by andikapratamaw, CC BY 4.0',
                                   "credit_url": "https://sketchfab.com/3d-models/675e78311e8440d88714bd212cb7a8fb"},
}


def kwh_per_km(speed, temp, slope, car):
    """Energy (kWh) the car uses to drive 1 km.

    speed: km/h, temp: degrees C, slope: height change / distance (0.02 = 2% uphill).
    """
    # Air drag grows with speed squared. At 80 km/h the factor is exactly 1.
    drag_factor = 0.4 + 0.6 * (speed / 80) ** 2

    # Heating when cold, air conditioning when hot.
    climate_factor = 1 + 0.01 * max(0, 22 - temp) + 0.008 * max(0, temp - 28)

    flat_energy = car["base_kwh_km"] * drag_factor * climate_factor

    # Lifting the car up a hill: m * g * height. 1 km at slope s climbs s*1000 m.
    # 3.6e6 joules = 1 kWh.
    hill_energy = car["mass_kg"] * 9.81 * slope * 1000 / 3.6e6
    if hill_energy < 0:
        # Going downhill, regenerative braking gets back 60% of it.
        hill_energy = hill_energy * 0.6

    return flat_energy + hill_energy


def range_km(car, speed, temp):
    """How far a full battery (100% -> 0%) goes on a flat road. A rough guide only."""
    return car["battery_kwh"] / kwh_per_km(speed, temp, 0, car)
