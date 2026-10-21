"""Hash-checked offline ECAPA-TDNN embedder for SpeakerDiarizationService.

The pinned VoxCeleb snapshot is always loaded; an optional fine-tuned embedding_model
safetensors file (expected SHA256 required) replaces its weights. CI never imports torch.
"""
from pathlib import Path
import json
import numpy as np
from meettrace_data.io import digest, secure_path

LOCK = Path(__file__).resolve().parents[1] / 'model.lock.json'


def load_lock():
    return json.loads(LOCK.read_text(encoding='utf8'))


def verify_snapshot(directory, lock=None):
    lock = lock or load_lock()
    directory = secure_path(directory)
    for name, expected in lock['sha256'].items():
        path = directory / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f'pretrained speaker snapshot file missing or changed: {name}')
    return directory


class EcapaEmbedder:
    def __init__(self, pretrained_dir, checkpoint=None, checkpoint_sha256=None, device='cuda:0'):
        directory = verify_snapshot(pretrained_dir)
        if (checkpoint is None) != (checkpoint_sha256 is None):
            raise ValueError('fine-tuned checkpoint and its expected SHA256 must be given together')
        import torch
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy
        self.torch, self.device = torch, device
        # hyperparams.yaml names the Hub repo; override so only the verified local snapshot loads.
        self.encoder = EncoderClassifier.from_hparams(
            source=str(directory), savedir=str(directory), run_opts={'device': device},
            overrides={'pretrained_path': directory.as_posix()}, local_strategy=LocalStrategy.NO_LINK)
        if checkpoint is not None:
            from safetensors.torch import load_file
            checkpoint = secure_path(checkpoint)
            if digest(checkpoint) != checkpoint_sha256:
                raise ValueError('fine-tuned speaker checkpoint SHA256 differs')
            self.encoder.mods.embedding_model.load_state_dict(load_file(str(checkpoint), device='cpu'), strict=True)
        self.encoder.mods.eval()

    def __call__(self, wavs):
        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(np.ascontiguousarray(wavs, dtype=np.float32)).to(self.device)
            lens = torch.ones(x.shape[0], device=self.device)
            feats = self.encoder.mods.compute_features(x)
            feats = self.encoder.mods.mean_var_norm(feats, lens)
            return self.encoder.mods.embedding_model(feats, lens).squeeze(1).float().cpu().numpy()
