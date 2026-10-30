# A stage 9: standalone word-level alignment

This page's word-level CTC serves the released default/control and original Pipeline. A's unpublished local candidate does not call Robust by default; coarse turn/crop aligned does not mean successful word-level acoustic alignment. See [processing routes, invocation prerequisites and validation boundaries](../../../Miscellaneous/A_PROCESSING_ROUTES.md).

This is A's fixed pretrained alignment dependency, not a fourth team-trained model. `meettrace_alignment.runtime.CtcAlignmentService` implements stage 7 `AlignmentService`, accepting only standard audio, predicted `SpeechIntervals`, `Recognition`, target revision and cooperative Context. It ignores speech crops and globally aligns the complete recognized word sequence with CTC, preserving original `word_id/text/order/model_version` with independent `alignment_version`; failed words have both times null/failed. No HTTP model lifecycle integration; health.processing_ready=false.

## Fixed model and environment

[Meta's official model](https://huggingface.co/facebook/wav2vec2-base-960h/tree/3753a16ee0fc3ab174ea2fb3396135ae148440a6) `facebook/wav2vec2-base-960h`, revision `3753a16ee0fc3ab174ea2fb3396135ae148440a6`, Apache-2.0, 16 kHz English/LibriSpeech 960h; not trained for meetings or manually labeled word boundaries. model.lock.json pins seven files' sizes/SHAs; safetensors 377607904 bytes, SHA `45cdc96b933cc12e80265ae18fd251e00bdcb2ed15ee2b32b226d368eb6dab0b`, from upstream LFS metadata. Other checksums are locally observed pinned-revision values. Model card/attribution remain cached.

Uses only repository `.venv` torch2.10.0+cu128, Transformers4.57.6, safetensors0.7.0, NumPy2.3.4; no new global dependencies or Whisper cache changes. float32 CUDA:0/eager, explicitly without CPU/model fallback; unavailable CUDA fails. Model imports occur during Runtime construction; ordinary CI has no weights/GPU/AMI.

[Transformers Wav2Vec2 documentation](https://huggingface.co/docs/transformers/v4.57.1/en/model_doc/wav2vec2) specifies raw float PCM input/CTC output; the group-norm base processor receives no attention_mask. This implementation uses unpadded single windows, without FlashAttention, torchaudio or WhisperX. [Official TorchAudio 2.8 documentation](https://docs.pytorch.org/audio/2.8/tutorials/ctc_forced_alignment_api_tutorial.html) states its forced alignment API was deprecated in 2.8 and removed in 2.9, so this uses standard NumPy CTC Viterbi.

The fixed checkpoint lacks training-only `masked_spec_embed`. Transformers4.57.6 creates a random parameter from default mask_time_prob; the [official implementation](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/wav2vec2/modeling_wav2vec2.py) uses it only for SpecAugment. Explicit inference overrides: mask_time_prob=0, mask_feature_prob=0, apply_spec_augment=false, included in POLICY/identity and effective experiment configuration; `.eval()`, no mask indices. All output_loading_info missing/unexpected/mismatched/error lists must still be empty; random replacement weights are rejected.

## Timing and failure policy

Original-audio seconds, 16k mono PCM16. Each 26-second core gets two seconds of acoustic context on either side, at most 30 seconds; crop starts are multiples of 320 samples. Locked convolution kernels/strides imply RF=400, stride=320, frame center `crop_start+(RF-1)/2+j*stride`. Keep only centers belonging to each core and verify concatenation equals the whole-recording valid-convolution global grid; never stretch N/T to full duration. Word boundaries are first/last label-frame centers ±160 samples, clipped to supplied original duration, without invented tail frames. Audio shorter than RF bypasses the model; words fail/no_ctc_path. Normalization permits 0.5-sample quantization and PreparedAudio's extremely short min-one-sample rule.

Normalize recognized words only for CTC: uppercase ASCII letters, normalize curly apostrophes, remove boundary ASCII punctuation except apostrophes; internally allow only letters/valid apostrophes. Numbers, mixed digits, emoji, accents or unknown internal characters fail the whole word; partial remainder success cannot represent whole-word success. Preserve original words/IDs always; punctuation-only words fail. Unsupported words do not enter CTC; other words are separated by `|`, with repeated characters following standard mandatory intervening blanks.

Run standard blank/label CTC Viterbi over complete Recognition, using float64 accumulated scores/checkpoints, 512-frame checkpoint/recompute traceback, stable tie preference stay, step1, step2 and final blank preference. Before allocation, progressively enforce per-word limits of 100000 states, 8e9 frame-state cells and estimated 256 MiB DP memory, excluding models/emissions. Excess budgets fail explicitly without a success summary. Check Context every 16 frames and during traceback; default CLI deadline six hours, pipeline uses caller deadlines. CUDA kernels, model loading and single file hashes are not forcibly terminable workers. Runtime also sets global torch determinism/seed/TF32, which other process models must consider.

Candidates require per-character posterior geometric mean >=0.50, peak >=0.20, label occupancy <=0.50 seconds, word span <=2.0 seconds and internal adjacent-character blank <=0.30 seconds; otherwise failed. Thresholds are prefrozen, not calibrated confidence or proof that a word was spoken. Forced paths may map incorrect/repeated/hallucinated words elsewhere; omitted words are not recovered. `aligned` means only a heuristic-passing candidate, not precise word boundaries. Raw candidates/character scores/all failure reasons stay in ignored diagnostics, without public schema fields. Revalidate audio, word identity, versions and public output; verify audio SHA before/after. Without a feasible path, all supported words fail.

## Commands and integration

Run from repository root; absolute script paths also work from any cwd. Input/output/weights stay in ignored Dataset; existing output directories cannot be overwritten.

```powershell
.venv/Scripts/python.exe SystemCode/models/alignment/run.py download
.venv/Scripts/python.exe SystemCode/models/alignment/run.py validate
.venv/Scripts/python.exe SystemCode/models/alignment/run.py align --recording Dataset/input.recording.json --recognition Dataset/input.recognition.json --asr-version whisper-small-native-e2e0677b26d243e0f8d30b5e --revision 1 --output Dataset/runs/alignment/new-single
```

`align` recording/recognition JSON follows strict internal contracts. normalized_path is repository-relative or an absolute Dataset path; preflight identity/version/revision/PCM before GPU loading. Add `SystemCode/models/alignment`, `SystemCode/models/asr`, `SystemCode/backend`, `SystemCode/data` to import paths, construct `Runtime(context)`, then `CtcAlignmentService(runtime, expected_asr_version)`, and set `Services.versions.alignment` to `.version`. It does not manage model queues/HTTP readiness or automatically register other real services.

`test_ctc_alignment.py` uses original PCM/logits/stubs and an independent exhaustive-path oracle to verify optimal scores/collapse, repeated letters, checkpoints/ties, global grids, failure thresholds, OOV/empty/extremely short inputs, identity/hashes/cancellation/bad outputs, input preflight, reference-text isolation and partial failures without summaries. Ordinary CI does not download weights, run GPUs or read AMI.

See the [standalone inference guide](../inference/README.md) for selected Whisper/Robust-Libri assembly, bundles and service handover. Old development verification helpers remain with compatible runtime code; accuracy comparison implementations, per-run results/reports stay local, with final report synthesis after integration.
