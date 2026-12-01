# River digital twin (simulation)

A simulation of a river spill reaching an AquaSentinel float, used to test the decision engine before the river does.

- **River physics** (`river_twin.py`): 1-D advection–dispersion. A release 0.3–8 km upstream travels to the pier at 0.25–0.9 m/s, with dispersion 5–40 m²/s and discharges lasting 10–240 min.
- **Sensor model**: day–night swings in pH, TDS and temperature, sensor noise, and single-reading glitches on 2.1 % of readings (bubbles, vapour gusts, spikes).
- **Decision**: every 15-minute reading goes to `07_RASPBERRY_PI_SOFTWARE/aquasentinel/aquasentinel/brain.py`, the same file that runs on the Raspberry Pi. It is imported unchanged; only its clock is simulated.
- **Monte Carlo** (`monte_carlo.py`): 1,500 events (300 each: acid, industrial, runoff, solvent, sensor fault) and 24 clean months. It compares AquaSentinel with a plain fixed-limit alarm and monthly grab sampling, plus an ablation without the 2-of-3 confirmation. Results go to `out/results.json`.
- **Animation** (`render_scenes.py`): the five scenes shown in the demo film.

```
pip install numpy matplotlib
python monte_carlo.py        # about 15 s, seed 2026, writes out/results.json
python render_scenes.py      # needs ffmpeg, writes out/scene_1..5.mp4
```

Headline results (seed 2026):

| | AquaSentinel | Fixed-limit alarm | Monthly grab sample |
|---|---|---|---|
| Spills caught with the right type | 96 % | 79 % | 0.3 % |
| Sensor faults reported as faults | 100 % | – | – |
| False alarms per clean month | 1.1 | 47.6 | – |
| Median minutes, rule crossed → alarm | 22 | – | weeks |

**Honest limits:** most misses are plumes above the rule for about 20 minutes, which is shorter than two readings. A build-up spread over 24 hours is caught only 8 % of the time, because the learned normal drifts with it. All parameters are stated assumptions; this is a model, not field data.

Demo film: `docs/media/river-twin-physical-ai-demo.mp4`. It was made for the TIH IIT Bombay Physical AI Hackathon (E-Summit 2026), Track 4.

Submission PDF (deck, links and concept note): `AquaSentinel_TIH_PhysicalAI_Track4_Solution.pdf` · film on YouTube: https://youtu.be/1POD4p8LDLs
