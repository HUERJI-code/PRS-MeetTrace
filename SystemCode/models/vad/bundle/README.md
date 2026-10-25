# Bundled C VAD inference weights

The project owner explicitly approved publishing this small NumPy inference bundle on 2026-10-25. This is the original Tiny CNN candidate, not the experimental TCN or CRNN. Raw recordings, training checkpoints and experiment outputs remain ignored.

- File: `runtime.npz` (38,444 bytes)
- Version: `vad-tinycnn-v2-e6-t0.15-zero-v1`
- SHA256: `20a3649c85e75b8a38c14fd041fe4c4e5c8b11c7aed209803040457b74c6e0a5`
- Configuration: [model.lock.json](../model.lock.json)

Pass this file directly to `meettrace_vad.runtime.build_service(model_path)`, using an absolute path resolved by the application. To retain the paths in the existing handoff examples, run from the repository root:

```bash
python -c "from pathlib import Path; import shutil; p=Path('Dataset/checkpoints/vad/cnn-v2/runtime.npz'); p.parent.mkdir(parents=True, exist_ok=True); assert not p.exists(), 'Destination already exists; verify its SHA256 instead of overwriting'; shutil.copyfile('SystemCode/models/vad/bundle/runtime.npz', p)"
```

If the destination already exists, verify its SHA256 against the value above. Do not overwrite a different model. Runtime loading verifies the hash, array shapes and normalization values. No PyTorch or network download is needed for inference.
