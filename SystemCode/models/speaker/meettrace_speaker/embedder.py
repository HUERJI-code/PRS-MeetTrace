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


def selected_config():
    """(DiarizationConfig, service version) frozen in model.lock.json."""
    from meettrace_backend.diarization import DiarizationConfig
    lock = load_lock()
    return DiarizationConfig(**lock['diarization']), lock['version']


def build_service(repository, device='cuda:0'):
    """SpeakerDiarizationService for Services.speaker; register service.version in Versions.speaker."""
    from meettrace_backend.diarization import SpeakerDiarizationService
    config, version = selected_config()
    return SpeakerDiarizationService(EcapaEmbedder.selected(repository, device), config, version)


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

    @classmethod
    def selected(cls, repository, device='cuda:0'):
        """The dev-selected fine-tuned encoder from model.lock.json, paths relative to the repository."""
        lock = load_lock()
        repository = Path(repository)
        return cls(repository / lock['local_dir'], repository / lock['fine_tuned']['local_path'],
                   lock['fine_tuned']['sha256'], device)

    def __call__(self, wavs):
        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(np.ascontiguousarray(wavs, dtype=np.float32)).to(self.device)
            lens = torch.ones(x.shape[0], device=self.device)
            feats = self.encoder.mods.compute_features(x)
            feats = self.encoder.mods.mean_var_norm(feats, lens)
            return self.encoder.mods.embedding_model(feats, lens).squeeze(1).float().cpu().numpy()
