# A2midi — research plan

2026-12-13 JST / Status: research prototype; Basic Pitch, Transkun V2 and Demucs CPU inference verified. No production app or default model selected yet.

## Measured status (smoke tests, not held-out quality)
- [Basic Pitch + Demucs](https://github.com/b048/A2midi/actions/runs/49008819543): real piano excerpt plus synthetic interference, onset F1 .804878 clean / .757396 mixture / .792899 separated. Separation SI-SDR improved about 21.22 dB; note-duration score did not improve. Synthetic chord fixture showed a different trend.
- [Transkun V2](https://github.com/b048/A2midi/actions/runs/49009753706): same excerpt, PCM16 input, onset F1 .981595 clean and mixture; onset+offset .834356/.797546. CPU cold wall time 22.27/21.52 s for 15 s clips. The Basic Pitch timing was warm, so speed is not directly comparable.
- [Research record](research/2026-12-13-0340-review.md) and [sprint log](research/2026-12-13-sprint.md). All scores above are from one train excerpt or synthetic smoke fixtures; no generalization claim.
- Next: freeze MAESTRO official-test subset v2 before inference, then paired clean/mix/separated evaluation. Keep both raw and optional separated branches; neither source separation nor any recognition model is a mandatory production default.

## Objective
Convert solo piano and mixed music into expressive piano MIDI, optionally extract piano audio, and offer low-latency microphone recognition. Build a reproducible benchmark lab before choosing default engines. Target Windows and mobile-friendly web UI; local processing where practical. Preserve raw timing, note durations, velocity and sustain CC64; distinguish performance MIDI from quantized notation.

## Windows desktop prototype
Install 64-bit Python 3.11 first, then double-click GUI.cmd. Choose WAV/FLAC, select an engine explicitly, optionally enable Demucs, and click Install / reuse engine and convert. The window reports current stage, elapsed time and results, and opens the output folder. First launch can download dependencies/weights. GUI smoke tests pending; no claim of physical desktop interaction or measured ETA. No cancellation while a conversion is running, no playback/editor yet.

START.cmd remains available for console use. [Windows real piano CLI](https://github.com/b048/A2midi/actions/runs/49046474185) passed setup, reuse and conversion. [Linux dual-output integration](https://github.com/b048/A2midi/actions/runs/49047011104) passed actual Transkun + Demucs inference and output validation.

## Local CLI prototype
Python 3.11, CPU; choose an engine explicitly in a fresh virtual environment. For Basic Pitch:
```sh
python -m pip install "basic-pitch[onnx]==0.4.0" onnxruntime==1.20.1 numpy==1.26.4 scipy==1.12.0 pretty_midi==0.2.10 soundfile==0.13.1
python a2midi.py input.wav --engine basic-pitch --out result
```
For Transkun, use a separate environment:
```sh
python -m pip install torch==2.5.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install transkun==2.0.1 numpy==1.26.4 scipy==1.12.0 pretty_midi==0.2.10 soundfile==0.13.1
python a2midi.py input.wav --engine transkun --out result
```
WAV/FLAC mono or stereo, up to 300 seconds; output folder must not exist. Writes raw.mid and report.json. Optional --separate requires demucs==4.0.1 and CPU PyTorch in the same environment, downloads official htdemucs_6s weights if needed, and adds piano.wav and separated.mid without replacing raw.mid. No automatic fusion, quantization or invented pedal data. Stage progress on stderr; model dependencies can emit their own logs. Windows Transkun CLI and Linux optional-separation CLI verified as above; macOS and Windows optional-separation remain unverified. No production default selected.

## Candidate engines
- Offline baseline: [Basic Pitch](https://github.com/spotify/basic-pitch) (ONNX; lightweight general-purpose baseline).
- High-accuracy: [Transkun V2 / V2 Aug](https://github.com/Yujia-Yan/Transkun) (official MAESTRO V3 onset F1 98.32% for V2; note+offset 93.49%, under its own conventions), [Kong high-resolution](https://github.com/bytedance/piano_transcription), [Aria-AMT](https://github.com/EleutherAI/aria-amt) (research-only pending weight terms; original [checkpoint host](https://huggingface.co/datasets/loubb/aria-midi) is CC BY-NC-SA).
- CPU candidate: [Melodfy v3](https://github.com/HemantKArya/Melodfy), [2026-12-07 author results](https://melodfy.bloomeex.org/blog/melodfy-v3-results-and-architecture/); INT8 ~36 MB; author-reported onset F1 95.65% clean, ~87.8% augmented OOD. GPLv3 code; assess weights separately; no redistribution yet.
- Streaming: [PitchPlease](https://github.com/markusstrasser/pitchplease) (piano profile 545 KB, author-reported frame F1 .729 and median onset detection 40 ms); [online_amt](https://github.com/jdasam/online_amt); [Onsets & Velocities](https://arxiv.org/abs/2303.04485) (onset/velocity, not complete note-offs).
- Direct multi-instrument control: [YourMT3](https://github.com/mimbres/YourMT3).
- Separation: [Demucs htdemucs_6s](https://github.com/facebookresearch/demucs) baseline, BS-Roformer SW via [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) after checking checkpoint provenance/terms. [MVSep piano leaderboard](https://www.mvsep.com/quality_checker/leaderboard/piano/?sort=piano) observed 2026-12-13: BS Roformer SW (UVR5.6) SDR 7.8031 dB, rank 3; higher entries not established as locally usable. [p2midi](https://github.com/madebycm/p2midi) is a prior implementation of separation + AMT; use as reference, not a substitute for independent evaluation.
- Watchlist: [PianoPoet](https://arxiv.org/abs/2612.11981) (2026-12-07 preprint, deployment not verified).

Reported results use different conventions and datasets; do not rank models by these numbers alone.

## Datasets
1. Original generated fixtures: known note events, overlapping notes, repeated notes, pedal, silent/no-piano negatives, synthetic mixed stems, controlled SNR. Pipeline checks only, not real-world quality claims.
2. [MAESTRO v3](https://magenta.withgoogle.com/datasets/maestro): 1276 recordings, 198.7 hours, official test split, CC BY-NC-SA 4.0.
3. [MAPS](https://zenodo.org/records/18160555) and [MDS](https://github.com/CPJKU/musical_distribution_shift): real piano and distribution shift; verify terms and overlap.
4. [BabySlakh](https://zenodo.org/records/4603844) for plumbing, held-out [Slakh2100-redux](https://zenodo.org/records/4599666) for mixed audio + isolated stems + MIDI (CC BY 4.0 per upstream; full archive ~104 GB, use subset).
5. [MoisesDB](https://github.com/moises-ai/moises-db) for real multitrack audio (CC BY-NC-SA 4.0); no aligned MIDI assumed. Restrict to piano-containing recordings; waveform metrics and listening only unless independent labels exist.
6. ATEPP/Aria-MIDI auto-transcribed MIDI is not independent ground truth; do not use as primary gold labels.

## Evaluation design
Compare same clips with (a) original clean piano oracle, (b) unseparated mixture, (c) Demucs piano stem, (d) BS-Roformer piano stem, (e) direct multi-instrument transcription. For (a)-(d), cross with available AMT engines. Verify timestamps after resampling and chunking. Report note-onset F1 at 50 ms, onset+offset F1 (50 ms or 20% duration offset tolerance), frame F1, pitch-specific errors, velocity and pedal metrics where supported, SI-SDR/SDR improvement under a fixed definition, CPU/GPU, processing real-time factor (wall seconds/audio seconds), peak RAM, download size, failure rate, live latency p50/p95 and misses separately. Save per-track metrics, configs, versions, hashes, source URLs, license and audio/MIDI artifacts where permitted. No benchmark leakage; reserve held-out tests; no unsupported metrics treated as zero or pass.

## Roadmap
P0 (current): research & environment inventory.
P1: deterministic fixtures, common event schema, MIDI IO, benchmark CLI, tests and report. CPU smoke with Basic Pitch + Transkun/Kong where supported; exact dependency/checkpoint pins.
P2: mixed-audio separation smoke, objective metrics, raw vs separated vs oracle comparison. Evaluate Roformer only after provenance and resources verified.
P3: browser microphone demo with PitchPlease + stronger causal model; live provisional notes and final offline refinement, separate latency/quality reporting.
P4: unified local web/Windows UI: audio upload/mic, original/piano/residual A/B, 88-key view, synchronized piano roll, note edits, MIDI/WAV/JSON export, progress and ETA; mobile UI.
P5: evaluate robustness; choose fast/high-quality defaults only from measured quality and runtime. Explore score following integration later.

## Execution and governance
Current assistant runtime: Python 3.13.5, torch 2.10.0 CPU, CUDA unavailable, NumPy/SciPy/pretty_midi/ffmpeg available; ONNX Runtime not installed; pretrained checkpoints not cached and outbound DNS to Hugging Face failed. A basic torch operation succeeded, but no pretrained AMT/separation model was run. GitHub Actions standard Linux CPU is a proposed network-enabled fallback, with bounded runtime and explicit cost checks (private repo). Do not launch paid GPU or external services without approval; no dataset/weights or user audio committed. Separate environments (prefer Python 3.11 for legacy packages), license review before redistribution, no telemetry by default. Research and implementation status clearly separated.
