"""Replay the booth scenes through the real software and animate what the float decides.

Runs the unchanged pipeline the Raspberry Pi runs with --simulate:
  simulator.FakeNano  ->  sensors.Conditioner + sensors.derive  ->  brain.Brain.step
on a fast fake clock (one reading per simulated second, no sleeping), then draws the
readings and the decisions. The water is simulated; the decisions are the software's own.

Run from 07_RASPBERRY_PI_SOFTWARE/aquasentinel:
    python tools/replay_gif.py --check   # replay only, assert every scene is named correctly
    python tools/replay_gif.py           # also writes ../../docs/assets/decision-replay.gif
"""
import argparse
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from aquasentinel import brain, sensors, settings, simulator  # noqa: E402


class FakeClock:
    """Stands in for the time module inside the simulator, sensors and brain."""
    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


EXPECT = {"clean": "NORMAL", "salty": "INDUSTRIAL", "vinegar": "ACIDIC", "muddy": "RUNOFF",
          "sanitiser": "SOLVENT", "unplugged": "SENSOR FAULT"}


def replay(seed=7):
    random.seed(seed)
    clock = FakeClock()
    for m in (simulator, sensors, brain):
        m.time = clock
    cfg = settings.load()
    cfg["sim_glitch"] = 0.0          # keep the replay deterministic; dropouts are tested elsewhere
    cond, br = sensors.Conditioner(cfg), brain.Brain(cfg)
    rows = []
    total = sum(d for _, d in simulator.SCENES) + 15   # run into the next loop so the unplugged probe outlasts its 10 s hold
    nano = None

    def on_reading(raw):
        r = sensors.derive(cond.clean(raw), cfg)
        state, _, reasons = br.step(r)
        rows.append({"t": len(rows), "scene": nano.scene, "state": state, "reasons": reasons,
                     "tds": r["tds"], "ph_v": r["ph_v"], "turbid": bool(r["turbid"]), "vapour": bool(r["vapour"]),
                     "t_water": r["t_water"]})
        if len(rows) >= total:
            nano.stop.set()

    nano = simulator.FakeNano(cfg, on_reading, lambda *_: None)
    nano.run()
    return rows


def check(rows):
    """Every non-clean scene must be named correctly before the scene ends."""
    seen = {}
    for r in rows:
        seen.setdefault(r["scene"], set()).add(r["state"])
    for scene, want in EXPECT.items():
        if scene == "clean":
            continue
        assert want in seen.get(scene, set()), (scene, want, seen.get(scene))
    return {s: sorted(v) for s, v in seen.items()}


def make_gif(rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation, PillowWriter
    from matplotlib.patches import Circle

    colour = {"LEARNING": "#8b949e", "NORMAL": "#2ecc71", "ACIDIC": "#e74c3c", "INDUSTRIAL": "#e74c3c",
              "RUNOFF": "#e74c3c", "SOLVENT": "#e74c3c", "SENSOR FAULT": "#f39c12"}
    t = [r["t"] for r in rows]
    tds = [r["tds"] if r["tds"] is not None else float("nan") for r in rows]
    phv = [r["ph_v"] for r in rows]
    plt.style.use("dark_background")
    fig = plt.figure(figsize=(9.6, 4.6), dpi=80)
    a1 = fig.add_axes([0.07, 0.56, 0.62, 0.32]); a2 = fig.add_axes([0.07, 0.23, 0.62, 0.28], sharex=a1)
    a3 = fig.add_axes([0.07, 0.135, 0.62, 0.06], sharex=a1)
    for a in (a1, a2, a3):
        a.tick_params(labelsize=7)
    a1.set_xlim(0, len(rows)); a1.set_ylim(0, max(x for x in tds if x == x) * 1.15); a1.set_ylabel("dissolved\nsolids (ppm)", fontsize=8)
    a2.set_ylim(min(phv) - 0.05, max(phv) + 0.05); a2.set_ylabel("pH probe (V)", fontsize=8)
    a3.set_yticks([]); a3.set_xlabel("seconds (one reading per second)", fontsize=8)
    plt.setp(a1.get_xticklabels(), visible=False); plt.setp(a2.get_xticklabels(), visible=False)
    l1, = a1.plot([], [], color="#00d4ff", lw=1.5); l2, = a2.plot([], [], color="#ffd166", lw=1.5)
    ax = fig.add_axes([0.73, 0.1, 0.26, 0.8]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.set_aspect("equal", adjustable="datalim"); ax.axis("off")
    beacon = Circle((0.5, 0.68), 0.2, fc="#8b949e"); ax.add_patch(beacon)
    st = ax.text(0.5, 0.36, "", ha="center", fontsize=13, fontweight="bold")
    sc = ax.text(0.5, 0.26, "", ha="center", fontsize=9, color="#cfd8dc")
    rs = ax.text(0.5, 0.06, "", ha="center", fontsize=7.5, color="#aaaaaa", wrap=True)
    fig.text(0.07, 0.93, "The float's own software deciding, scene by scene", fontsize=11, color="white")
    fig.text(0.07, 0.015, "Readings from the built-in simulator; decisions from brain.py, unchanged.", fontsize=7, color="#aaaaaa")
    spans = []

    def frame(i):
        r = rows[i]
        l1.set_data(t[:i + 1], tds[:i + 1]); l2.set_data(t[:i + 1], phv[:i + 1])
        c = colour.get(r["state"], "#e74c3c")
        blink = r["state"] == "SENSOR FAULT" and i % 2
        beacon.set_facecolor("#333333" if blink else c)
        st.set_text(r["state"]); st.set_color(c)
        sc.set_text(f"in the dish: {r['scene']} water")
        rs.set_text("\n".join(r["reasons"][:2]))
        spans.append(a3.axvspan(max(0, i - 1), i + 1, color=c, lw=0))
        return []

    anim = FuncAnimation(fig, frame, frames=range(0, len(rows), 2), blit=False)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    anim.save(out, writer=PillowWriter(fps=10))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--check", action="store_true"); a = ap.parse_args()
    rows = replay()
    print(check(rows))
    if not a.check:
        out = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "assets", "decision-replay.gif"))
        make_gif(rows, out)
        print("wrote", out)
