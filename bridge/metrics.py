"""Bounded Linux sensor sampling, independent of Steam and file operations."""

import re
from pathlib import Path


def telemetry(seconds, cancelled=None, on_sample=None):
    import time

    if not 5 <= seconds <= 600:
        raise ValueError("Duration out of range")
    results = []
    batteries = tuple(Path("/sys/class/power_supply").glob("BAT*"))
    sensors = []
    for sensor in Path("/sys/class/hwmon").glob("hwmon*/temp*_input"):
        try:
            kind = (sensor.parent / "name").read_text().strip()
            if kind in ("amdgpu", "k10temp", "acpitz"):
                sensors.append((sensor, kind))
        except OSError:
            continue
    clocks = tuple(Path("/sys/class/drm").glob("card*/device/pp_dpm_sclk"))
    start = time.monotonic()
    while time.monotonic() - start < seconds and not (cancelled and cancelled()):
        sample = {
            "elapsed": time.monotonic() - start,
            "battery_watts": None,
            "battery_energy_wh": None,
            "gpu_clock_mhz": None,
            "cpu_temp_c": None,
            "gpu_temp_c": None,
        }
        for battery in batteries:
            try:
                if (battery / "status").read_text().strip() != "Discharging":
                    continue

                def read(name):
                    path = battery / name
                    return int(path.read_text()) if path.is_file() else None

                voltage = read("voltage_now")
                current = read("current_now")
                power = read("power_now")
                energy = read("energy_now")
                charge = read("charge_now")
                sample["battery_watts"] = (
                    power / 1e6
                    if power is not None
                    else abs(current * voltage) / 1e12
                    if current is not None and voltage
                    else None
                )
                sample["battery_energy_wh"] = (
                    energy / 1e6
                    if energy is not None
                    else charge * voltage / 1e12
                    if charge is not None and voltage
                    else None
                )
            except (OSError, ValueError):
                pass
        for sensor, kind in sensors:
            try:
                temperature = int(sensor.read_text()) / 1000
                if kind == "amdgpu":
                    sample["gpu_temp_c"] = max(
                        temperature, sample["gpu_temp_c"] or temperature
                    )
                elif kind in ("k10temp", "acpitz"):
                    sample["cpu_temp_c"] = max(
                        temperature, sample["cpu_temp_c"] or temperature
                    )
            except OSError:
                pass
        for clock in clocks:
            try:
                current = re.search(r"([0-9]+)\s*[Mm][Hh][Zz].*\*", clock.read_text())
                if current:
                    sample["gpu_clock_mhz"] = int(current.group(1))
                    break
            except OSError:
                pass
        results.append(sample)
        if on_sample:
            on_sample(sample)
        time.sleep(1)
    return results
