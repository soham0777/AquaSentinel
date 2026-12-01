"""Animated river-twin scenes for the demo video. Each scene runs the unmodified brain.py on simulated readings.
Run: python render_scenes.py   -> out/scene_*.mp4 (1920x1080, 30 fps, 12 s each)
"""
import os
import subprocess

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import river_twin as rt  # noqa: E402

OUT = os.path.join(rt.HERE, "out")
BG, PANEL, TXT, MUTED = "#0E1B2B", "#13263B", "#E8EEF4", "#8FA3B8"
AMBER, TEAL, RED, GREEN = "#F2B33D", "#2EC4B6", "#E5484D", "#3DD68C"
plt.rcParams.update({"font.family": "Segoe UI", "text.color": TXT, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": "#2A3F57"})
TITLE = {"ACIDIC": "Acid spill", "INDUSTRIAL": "Industrial discharge", "RUNOFF": "Muddy runoff",
         "SOLVENT": "Solvent or fuel", "SENSOR FAULT": "Sensor fault"}
SCENES = [  # kind, distance upstream (m), speed (m/s), dispersion (m2/s), release (min), strength at the pier
    ("INDUSTRIAL", 2500, 0.5, 15, 60, 1.6),
    ("ACIDIC", 1800, 0.45, 12, 45, 2.0),
    ("RUNOFF", 3000, 0.6, 20, 90, 0.5),
    ("SOLVENT", 1500, 0.5, 10, 30, 0.6),
    ("SENSOR FAULT", 0, 0.5, 10, 0, 0),
]
CHANNEL = {"ACIDIC": ("pH", "ph"), "INDUSTRIAL": ("Dissolved solids (ppm)", "tds"),
           "RUNOFF": ("Turbidity (% darker than clear)", "dark"), "SOLVENT": ("Vapour above sample (MQ-3)", "vap"),
           "SENSOR FAULT": ("Water temperature (degC)", "t_water")}
STATE_COL = {"NORMAL": GREEN, "LEARNING": MUTED, "SENSOR FAULT": AMBER}


def run_scene(i, kind, L, u, D, rel, p):
    rng = np.random.default_rng(100 + i)
    cfg = rt.load_cfg()
    clock = rt.Clock()
    brain = rt.make_brain(cfg, clock)
    bg = dict(ph0=7.6, tds0=420, tw0=27.0, phase=1.0, days=2)
    t = 0.0
    while t < 1440:                                       # one quiet day to learn the site (not shown)
        clock.t = 1_000_000 + t * 60
        brain.step(rt.reading(bg, t, rng, glitch=False)); t += 15
    t_rel = 1440 + 30
    if kind == "SENSOR FAULT":
        t0, t1 = t_rel - 30, t_rel + 120
        sig_fn = lambda tt: 0.0  # noqa: E731
    else:
        fine = np.arange(t_rel - 60, t_rel + 900, 1.0)
        c = rt.plume(fine, L, u, D, rel, t_rel)
        s = p * c / c.max()
        sig_fn = lambda tt: float(np.interp(tt, fine, s))  # noqa: E731
        on = fine[s > 0.03 * p]
        t0, t1 = t_rel - 20, on[-1] + 75
    # readings every 15 min across the window, run through brain.py
    reads = []
    tt = t
    while tt < t1 + 15:
        sig = sig_fn(tt)
        r = rt.reading(bg, tt, rng, sig=sig or None, kind=kind, glitch=False,
                       fault=(kind == "SENSOR FAULT" and tt >= t_rel))
        clock.t = 1_000_000 + tt * 60
        per = brain.classify(r)[0]
        state, _, reasons = brain.step(r)
        dark = sig if kind == "RUNOFF" else 0.02
        reads.append(dict(t=tt, r=r, per=per, state=state, reasons=list(reasons), dark=dark,
                          vap=sig if kind == "SOLVENT" else 0.03))
        tt += 15
    return dict(kind=kind, L=L, u=u, D=D, rel=rel, p=p, t_rel=t_rel, t0=t0, t1=t1, sig_fn=sig_fn, reads=reads)


def val(rd, key):
    return rd["r"][key] if key in ("ph", "tds", "t_water") else rd[key]


def render(i, sc):
    W, H, FPS, NF = 1920, 1080, 30, int(os.environ.get("NF", 360))
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    kind = sc["kind"]
    label, key = CHANNEL[kind]
    fig.text(0.04, 0.93, f"SIMULATION  ·  SCENE {i + 1} OF 5", color=TEAL, fontsize=15, weight="bold")
    sub = ("Probe unplugged at the pier" if kind == "SENSOR FAULT" else
           f"{TITLE[kind]} released {sc['L'] / 1000:.1f} km upstream for {sc['rel']} min  ·  river {sc['u']} m/s")
    fig.text(0.04, 0.875, sub, fontsize=30, weight="bold")
    clock_t = fig.text(0.04, 0.83, "", color=MUTED, fontsize=16)
    # river map
    axm = fig.add_axes([0.04, 0.60, 0.62, 0.18], facecolor="#0B2236")
    xs = np.linspace(-max(sc["L"], 1000) - 600, 1200, 600)
    axm.set_xlim(xs[0], xs[-1]); axm.set_ylim(0, 1); axm.set_yticks([])
    axm.set_xlabel("distance along the river (m)   flow →", fontsize=12)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("river", ["#14496E", "#7A5A3A", AMBER, RED])
    img = axm.imshow(np.zeros((1, len(xs))), extent=(xs[0], xs[-1], 0.15, 0.85), aspect="auto",
                     cmap=cmap, vmin=0, vmax=1)
    axm.axvline(0, color=TXT, lw=2); axm.text(0, 0.9, " pier + AquaSentinel", color=TXT, fontsize=12, va="bottom")
    if kind != "SENSOR FAULT":
        axm.axvline(-sc["L"], color=RED, lw=1.5, ls="--")
        axm.text(-sc["L"], 0.9, " release", color=RED, fontsize=12, va="bottom")
    # time series
    axs = fig.add_axes([0.04, 0.10, 0.62, 0.40], facecolor=PANEL)
    span = (sc["t0"], sc["t1"])
    axs.set_xlim(0, (span[1] - span[0]) / 60)
    axs.set_xlabel("hours since the scene starts (one reading every 15 minutes)", fontsize=12)
    axs.set_ylabel(label, fontsize=13)
    vals = [val(rd, key) for rd in sc["reads"]]
    num = [v for v in vals if v is not None]
    lo, hi = min(num), max(num)
    lim = rt.load_cfg()["limits"]
    rule = {"ph": 7.6 - lim["ph_drop_from_baseline"], "tds": 420 * lim["tds_jump_ratio"], "dark": 0.20, "vap": 0.20}.get(key)
    if rule:
        lo, hi = min(lo, rule), max(hi, rule)
        axs.axhline(rule, color=AMBER, ls="--", lw=1.5)
        axs.text(0.02, rule, "  alarm rule", color=AMBER, fontsize=12, va="bottom", transform=axs.get_yaxis_transform())
    pad = (hi - lo) * 0.15 + 0.05
    if key == "t_water":
        lo, hi, pad = 25.0, 29.0, 0.3
        axs.text(0.55, 0.12, "probe silent: no value at all", color=AMBER, fontsize=14, transform=axs.transAxes)
    axs.set_ylim(lo - pad, hi + pad)
    line, = axs.plot([], [], color=TEAL, lw=1.2, alpha=0.6)
    dots = axs.scatter([], [], s=90, zorder=3)
    # side panel
    fig.text(0.70, 0.78, "ON-BOARD DECISION (brain.py)", color=TEAL, fontsize=14, weight="bold")
    axb = fig.add_axes([0.70, 0.61, 0.06, 0.1067]); axb.set_axis_off(); axb.set_xlim(0, 1); axb.set_ylim(0, 1)
    beacon = plt.Circle((0.5, 0.5), 0.45, color=GREEN)
    axb.add_patch(beacon)
    st_txt = fig.text(0.775, 0.665, "", fontsize=28, weight="bold", va="center", linespacing=1.0)
    why = fig.text(0.70, 0.57, "", fontsize=15, color=TXT, va="top", wrap=True)
    live = fig.text(0.70, 0.40, "", fontsize=15, color=MUTED, va="top", family="Consolas")
    act = fig.text(0.70, 0.17, "", fontsize=17, color=AMBER, va="top", weight="bold")
    shown_until = []
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                             "-crf", "20", os.path.join(OUT, f"scene_{i + 1}.mp4")], stdin=subprocess.PIPE)
    first_alarm = None

    def profile(tnow):
        prof = np.zeros_like(xs)
        for k in range(max(1, sc["rel"])):
            tk = (tnow - sc["t_rel"] - k) * 60
            if tk > 1:
                prof += np.exp(-(xs + sc["L"] - sc["u"] * tk) ** 2 / (4 * sc["D"] * tk)) / np.sqrt(4 * np.pi * sc["D"] * tk)
        return prof

    gmax = 1e-12
    if kind != "SENSOR FAULT":
        gmax = max(profile(t).max() for t in np.linspace(sc["t_rel"] + 5, sc["t1"], 40)) + 1e-12
    for f in range(NF):
        tnow = span[0] + (span[1] - span[0]) * min(f / (NF * 0.85), 1)
        clock_t.set_text(f"simulated time  {int(tnow // 60) % 24:02d}:{int(tnow % 60):02d}")
        if kind != "SENSOR FAULT":
            img.set_data(np.clip(profile(tnow) / gmax, 0, 1)[None, :])
        done = [rd for rd in sc["reads"] if span[0] <= rd["t"] <= tnow]
        if done:
            xsr = [(rd["t"] - span[0]) / 60 for rd in done]
            ysr = [val(rd, key) if val(rd, key) is not None else lo for rd in done]
            cols = [STATE_COL.get(rd["per"], RED) for rd in done]
            line.set_data(xsr, ysr)
            dots.set_offsets(np.c_[xsr, ysr]); dots.set_color(cols)
            last = done[-1]
            st = last["state"]
            colr = STATE_COL.get(st, RED)
            beacon.set_color(colr)
            st_txt.set_text("NORMAL" if st == "NORMAL" else TITLE.get(st, st).upper().replace(" ", "\n", 1)); st_txt.set_color(colr)
            n_bad = sum(1 for rd in done[-3:] if rd["per"] not in ("NORMAL",))
            if st in ("NORMAL", "LEARNING"):
                why.set_text(f"last 3 readings unusual: {n_bad} of 3\n(needs 2 of 3 to confirm)")
            else:
                why.set_text("CONFIRMED (2 of the last 3 readings)\n" + "\n".join(last["reasons"][:2]))
            r = last["r"]
            tw = "-- (no answer)" if r["t_water"] is None else "%.1f degC" % r["t_water"]
            live.set_text(f"pH        {r['ph']:.2f}\nTDS       {r['tds']:.0f} ppm\n"
                          f"water     {tw}\n"
                          f"cloudy    {'yes' if r['turbid'] else 'no'}\nvapour    {'yes' if r['vapour'] else 'no'}")
            if st not in ("NORMAL", "LEARNING"):
                if first_alarm is None:
                    first_alarm = last["t"]
                act.set_text("Beacon BLINKS  ·  SMS: sensor fault\nSampling pump BLOCKED (never on a fault)"
                             if st == "SENSOR FAULT" else "Beacon RED  ·  SMS alert sent\nPump bottles this water for the lab")
            elif first_alarm is not None:
                act.set_text("Back to normal after 4 clean readings"); act.set_color(GREEN)
        fig.canvas.draw()
        proc.stdin.write(fig.canvas.buffer_rgba().tobytes())
    proc.stdin.close(); proc.wait(); plt.close(fig)
    return first_alarm


if __name__ == "__main__":
    for i, s in enumerate(SCENES):
        sc = run_scene(i, *s)
        fa = render(i, sc)
        print(f"scene {i + 1} {s[0]}: confirmed at {fa}")
