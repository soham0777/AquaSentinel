"""Monte-Carlo evaluation of the AquaSentinel decision engine in the river digital twin.

Compares three ways of watching a river:
  A. monthly grab sampling (today's practice)
  B. a plain fixed-limit alarm on every single reading (pH < 6 or > 9, TDS > 1,400 ppm, cloudy, vapour)
  C. AquaSentinel: site baseline + 2-of-3 confirmation + sensor-fault state (brain.py, unmodified)
  C1. ablation: AquaSentinel with the 2-of-3 confirmation switched off
Run:  python monte_carlo.py      -> results.json and charts in ./out
"""
import copy
import json
import os

import numpy as np

import river_twin as rt

OUT = os.path.join(rt.HERE, "out")
os.makedirs(OUT, exist_ok=True)
N_EVENTS = 300            # per class
N_CLEAN = 24              # clean river runs of 30 days each
SEED = 2026


def fixed_limit(r, lim):
    if r["t_water"] is None:
        return "SENSOR FAULT"
    if r["ph"] < lim["ph_low"]:
        return "ACIDIC"
    if r["ph"] > lim["ph_high"] or r["tds"] > lim["tds_high_ppm"] or r["t_water"] > lim["water_temp_high_c"]:
        return "INDUSTRIAL"
    if r["turbid"]:
        return "RUNOFF"
    if r["vapour"]:
        return "SOLVENT"
    return "NORMAL"


class Runner:
    """Feeds the same readings to all detectors."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.clock = rt.Clock()
        self.full = rt.make_brain(cfg, self.clock)
        cfg1 = copy.deepcopy(cfg); cfg1["confirm_needed"] = 1; cfg1["confirm_window"] = 1
        self.clock1 = rt.Clock()
        self.noconf = rt.make_brain(cfg1, self.clock1)

    def step(self, r, t_min):
        self.clock.t = self.clock1.t = 1_000_000.0 + t_min * 60
        rt.brain_mod.time.time = self.clock.time
        s_full = self.full.step(r)[0]
        rt.brain_mod.time.time = self.clock1.time
        s_noconf = self.noconf.step(r)[0]
        return s_full, s_noconf, fixed_limit(r, self.cfg["limits"])


def event_run(kind, rng, cfg):
    bg = rt.background(rng, 3)
    rv = rt.draw_river(rng)
    run = Runner(cfg)
    t_rel = 1440 + rng.uniform(0, 1440)
    phase = rng.uniform(0, 15)
    lo, hi = rt.SEVERITY.get(kind, (0, 0))
    p = rng.uniform(lo, hi)
    fine = np.arange(0, 4 * 1440, 1.0)
    if kind == "SENSOR FAULT":
        t_cross, above, sig_fine = t_rel, None, None
    else:
        c = rt.plume(fine, rv["L"], rv["u"], rv["D"], rv["release"], t_rel)
        sig_fine = p * c / c.max()
        lvl = rt.rule_level(kind, bg)
        idx = np.nonzero(sig_fine >= lvl)[0]
        t_cross = fine[idx[0]]
        above = float(len(idx))                             # minutes above the rule level
        t_end = fine[np.nonzero(sig_fine >= 0.05 * p)[0][-1]]
    det = {"full": None, "noconf": None, "fixed": None}
    t_stop = (t_rel + 1440) if kind == "SENSOR FAULT" else t_end + 180
    t = phase
    while t < t_stop:
        sig = None if sig_fine is None else float(np.interp(t, fine, sig_fine))
        r = rt.reading(bg, t, rng, sig=sig, kind=kind, fault=(kind == "SENSOR FAULT" and t >= t_rel))
        states = run.step(r, t)
        if t >= t_cross - 15:
            for name, s in zip(("full", "noconf", "fixed"), states):
                if det[name] is None and s not in ("NORMAL", "LEARNING"):
                    det[name] = (s, t - t_cross)
        t += 15
    return dict(kind=kind, p=p, river=rv, above_min=above, det=det)


def clean_run(rng, cfg, days=30):
    bg = rt.background(rng, days)
    run = Runner(cfg)
    prev = {"full": "NORMAL", "noconf": "NORMAL", "fixed": "NORMAL"}
    episodes = {"full": 0, "noconf": 0, "fixed": 0}
    t = 0.0
    while t < days * 1440:
        states = run.step(rt.reading(bg, t, rng), t)
        for name, s in zip(("full", "noconf", "fixed"), states):
            bad = s not in ("NORMAL", "LEARNING")
            if bad and prev[name] in ("NORMAL", "LEARNING"):
                episodes[name] += 1
            prev[name] = s
        t += 15
    return episodes


def creep_run(rng, cfg, hours):
    """Slow build-up: TDS climbs linearly to 2x baseline over `hours`, then stays."""
    bg = rt.background(rng, 6)
    run = Runner(cfg)
    t0 = 1440
    t = 0.0
    while t < t0 + hours * 60 + 2 * 1440:
        frac = min(max((t - t0) / (hours * 60), 0), 1)
        r = rt.reading(bg, t, rng, sig=frac * 1.0 if frac > 0 else None, kind="INDUSTRIAL", glitch=False)
        s = run.step(r, t)[0]
        if s == "INDUSTRIAL":
            return (t - t0) / 60.0
        t += 15
    return None


def main():
    rng = np.random.default_rng(SEED)
    cfg = rt.load_cfg()
    events = [event_run(k, rng, cfg) for k in rt.CLASSES for _ in range(N_EVENTS)]
    clean = [clean_run(rng, cfg) for _ in range(N_CLEAN)]
    creep = {h: [creep_run(rng, cfg, h) for _ in range(60)] for h in (6, 24, 72)}

    res = {"n_events_per_class": N_EVENTS, "n_clean_runs_30d": N_CLEAN, "classes": {}}
    labels = rt.CLASSES + ["NORMAL (missed)"]
    conf = np.zeros((len(rt.CLASSES), len(labels)), int)
    for i, k in enumerate(rt.CLASSES):
        ev = [e for e in events if e["kind"] == k]
        row = {}
        for name in ("full", "noconf", "fixed"):
            d = [e["det"][name] for e in ev]
            hit = [x for x in d if x is not None]
            right = [x for x in hit if x[0] == k]
            lat = [x[1] for x in right]
            row[name] = {"detected_pct": 100 * len(hit) / len(ev), "correct_type_pct": 100 * len(right) / len(ev),
                         "latency_median_min": float(np.median(lat)) if lat else None,
                         "latency_p90_min": float(np.percentile(lat, 90)) if lat else None}
        if k != "SENSOR FAULT":
            row["monthly_grab_pct"] = float(np.mean([min(e["above_min"] / (30 * 1440), 1) for e in ev]) * 100)
            row["plume_above_rule_median_min"] = float(np.median([e["above_min"] for e in ev]))
            missed = [e for e in ev if e["det"]["full"] is None]
            row["missed_plume_above_rule_median_min"] = float(np.median([e["above_min"] for e in missed])) if missed else None
        for e in ev:
            d = e["det"]["full"]
            conf[i, labels.index(d[0]) if d else len(labels) - 1] += 1
        res["classes"][k] = row
    res["latencies_full"] = {k: [e["det"]["full"][1] for e in events if e["kind"] == k and e["det"]["full"]
                                 and e["det"]["full"][0] == k] for k in rt.CLASSES}
    res["false_alarms_per_30d"] = {n: float(np.mean([c[n] for c in clean])) for n in ("full", "noconf", "fixed")}
    res["creep_detect_pct"] = {str(h): 100 * sum(x is not None for x in v) / len(v) for h, v in creep.items()}
    res["creep_median_hours"] = {str(h): (float(np.median([x for x in v if x is not None])) if any(x is not None for x in v) else None)
                                 for h, v in creep.items()}
    res["confusion"] = {"rows": rt.CLASSES, "cols": labels, "counts": conf.tolist()}
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    # self-checks: the engine must never call a dead sensor "normal", and must be quieter than a plain alarm
    assert res["classes"]["SENSOR FAULT"]["full"]["detected_pct"] == 100.0
    assert res["false_alarms_per_30d"]["full"] < res["false_alarms_per_30d"]["fixed"]
    print(json.dumps({k: v for k, v in res.items() if k != "latencies_full"}, indent=1))


if __name__ == "__main__":
    main()
