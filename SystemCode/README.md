# MeetTrace system code

The current default algorithm is frozen medium/v5 whole-audio ASR + global CTC. Explicit `run.py --model-services` connects real TCN VAD, B speaker/word-level merge and a persistent HTTP worker. Limited local real-GPU functional acceptance covered one full meeting, short speech, silence, cancellation and restart recovery. Ordinary startup still stops at queued/vad; summaries are unconfigured. This does not establish a quality benchmark, LLM or cross-platform acceptance. A's turn/segment candidate remains an existing local implementation and is not selected by this integration. See [backend startup](backend/README.md) and [route boundaries](../Miscellaneous/A_PROCESSING_ROUTES.md).

This directory is the shared development entry point for A/B/C. Implemented services and model entry points provide commands, dependencies and regression tests. Detailed functional acceptance receipts remain local; complete model quality evaluation and summary integration require separate completion.

| Directory | Purpose | Owner |
| --- | --- | --- |
| [config](config/README.md) | Shared configuration and parameters | Compiled by A |
| [data](data/README.md) | Data preparation and manifests | A maintains splits; each member prepares model-specific samples |
| [backend](backend/README.md) | FastAPI, storage and workflow | A builds it; B/C connect their services |
| [frontend](frontend/README.md) | React pages | B (since 2026-10-21) |
| [models/asr](models/asr/README.md) | Whisper | A |
| [models/alignment](models/alignment/README.md) | Fixed pretrained CTC word-alignment dependency | A |
| [models/speaker](models/speaker/README.md) | ECAPA-TDNN | B |
| [models/vad](models/vad/README.md) | VAD | C |
| [models/inference](models/inference/README.md) | Standalone model bundle, ASR/alignment services and CLI | A |
| [tests](tests/README.md) | Python application tests | Each member |

Accuracy research code and per-run records remain local and are not committed to GitHub. The repository retains application/integration code, regression tests and necessary instructions; compile the final report after integration.
