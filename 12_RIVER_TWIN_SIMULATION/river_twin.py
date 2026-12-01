"""AquaSentinel river digital twin: the shared model used by the Monte-Carlo study and the animation.

Physics: 1-D advection-dispersion (ADE) in the river. A release upstream of the pier is treated as a train of
instantaneous slugs; each slug arrives at the sentinel as
    C(t) = M / sqrt(4 pi D t) * exp(-(L - u t)^2 / (4 D t))
Sensors: the plume's normalised concentration is mapped onto the four sensor channels (pH, TDS, turbidity, vapour)
on top of a background river with diurnal cycles, sensor noise and injected single-reading glitches.
Decision: every 15-minute reading is fed to the UNMODIFIED decision engine from the AAKRUTI prototype
(07_RASPBERRY_PI_SOFTWARE/aquasentinel/aquasentinel/brain.py in this repository).
All model parameters are assumptions stated here; they are not field measurements.
"""
import json
import math
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PI_SW = os.path.normpath(os.path.join(HERE, "..", "07_RASPBERRY_PI_SOFTWARE", "aquasentinel"))
sys.path.insert(0, PI_SW)
from aquasentinel import brain as brain_mod  # noqa: E402

DT_READ = 15 * 60          # the field station reads every 15 minutes
CLASSES = ["ACIDIC", "INDUSTRIAL", "RUNOFF", "SOLVENT", "SENSOR FAULT"]


class Clock:
    """Simulated clock injected into brain.py, so its time-based learning runs on simulated time."""
    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        return self.t


def load_cfg():
    with open(os.path.join(PI_SW, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["learn_seconds"] = 4 * DT_READ                   # learn from the first hour of 15-min readings
    cfg["ph_calibration"]["calibrated"] = True           # a deployed station is calibrated (pH 4 / 9.2 buffers)
    cfg["mq3_warmup_s"] = 90
    return cfg


def make_brain(cfg, clock):
    brain_mod.time = types.SimpleNamespace(time=clock.time)
    return brain_mod.Brain(cfg)


# ---------------- river physics ----------------
def plume(t_min, L_m, u, D, release_min, t_release_min):
    """Normalised concentration at the pier (peak of a 1-slug release at 1 km = reference) for times t_min."""
    t_min = np.asarray(t_min, dtype=float)
    out = np.zeros_like(t_min)
    n = max(1, int(release_min))
    for k in range(n):                                    # one slug per minute of release
        tau = (t_min - t_release_min - k) * 60.0
        ok = tau > 1.0
        tt = tau[ok]
        out[ok] += np.exp(-(L_m - u * tt) ** 2 / (4 * D * tt)) / np.sqrt(4 * np.pi * D * tt)
    return out / n


def draw_river(rng):
    return dict(L=rng.uniform(300, 8000), u=rng.uniform(0.25, 0.9), D=rng.uniform(5, 40),
                release=rng.choice([10, 30, 60, 120, 240]))


def background(rng, n_days):
    return dict(ph0=rng.uniform(7.2, 8.2), tds0=rng.uniform(250, 700), tw0=rng.uniform(24, 29),
                phase=rng.uniform(0, 2 * np.pi), days=n_days)


def reading(bg, t_min, rng, sig=None, kind=None, glitch=True, fault=False):
    """One sensor reading at time t_min (minutes). sig = plume strength at the sensor (already scaled)."""
    day = 2 * np.pi * t_min / 1440.0 + bg["phase"]
    ph = bg["ph0"] + 0.15 * math.sin(day) + rng.normal(0, 0.04)
    tds = bg["tds0"] * (1 + 0.03 * math.sin(day + 1.0)) * (1 + rng.normal(0, 0.015))
    tw = bg["tw0"] + 1.5 * math.sin(day - 1.2) + rng.normal(0, 0.1)
    dark = abs(rng.normal(0, 0.03))                       # turbidity: fraction darker than clear water
    vap = 0.0
    if sig:
        if kind == "ACIDIC":
            ph -= sig
        elif kind == "INDUSTRIAL":
            tds *= 1 + sig
            tw += 6.0 * sig / 2.0
        elif kind == "RUNOFF":
            dark += sig; tds *= 1 + 0.06 * sig
        elif kind == "SOLVENT":
            vap += sig
    if glitch:                                            # single-reading glitches seen on the real board
        x = rng.random()
        if x < 0.003:
            ph += rng.choice([-1.6, 1.6])
        elif x < 0.006:
            tds *= 2.2
        elif x < 0.016:
            dark += 0.3                                   # bubble or debris over the turbidity window
        elif x < 0.021:
            vap += 0.5                                    # a gust of exhaust past the MQ-3
    r = {"ph": round(ph, 2), "tds": round(tds), "t_water": round(tw, 2), "t_air": 28.0, "ph_v": 2.1, "tds_v": 0.5,
         "turbid": dark >= 0.20, "vapour": vap >= 0.20, "nano_uptime": 10_000}
    if fault:
        r["t_water"] = None                               # the DS18B20 probe stops answering
    return r


def rule_level(kind, bg):
    """Signal strength at which the plume itself (no noise) crosses the engine's rule, for latency timing."""
    lim = load_cfg()["limits"]
    if kind == "ACIDIC":
        return min(lim["ph_drop_from_baseline"], bg["ph0"] - lim["ph_low"])
    if kind == "INDUSTRIAL":
        jump = max(lim["tds_jump_ratio"] - 1, lim["tds_jump_min_ppm"] / bg["tds0"])
        return min(jump, lim["tds_high_ppm"] / bg["tds0"] - 1)
    return 0.20


SEVERITY = {"ACIDIC": (1.2, 3.5), "INDUSTRIAL": (0.7, 3.0), "RUNOFF": (0.25, 0.8), "SOLVENT": (0.3, 1.0)}
