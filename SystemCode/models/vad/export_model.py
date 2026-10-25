"""Export the pinned local training checkpoint; requires optional torch==2.10.0."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    import numpy as np
    import torch
    lock = json.loads((HERE / 'model.lock.json').read_text())
    with args.checkpoint.open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != lock['source_checkpoint_sha256']:
        raise ValueError('Source checkpoint checksum mismatch')
    checkpoint = torch.load(io.BytesIO(raw), map_location='cpu', weights_only=True)
    arrays = {k: v.numpy() for k, v in checkpoint['state_dict'].items()}
    arrays.update(mean=checkpoint['mean'].numpy(), std=checkpoint['std'].numpy())
    output = io.BytesIO()
    np.savez(output, **arrays)
    exported = output.getvalue()
    if hashlib.sha256(exported).hexdigest() != lock['sha256']:
        raise ValueError('Export differs from pinned runtime bundle')
    if args.output.exists():
        if args.output.read_bytes() != exported:
            raise ValueError('Refusing to overwrite another bundle')
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('xb') as stream:
            stream.write(exported)
    print(json.dumps({'model_version': lock['model_version'], 'sha256': lock['sha256']}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError):
        sys.exit('VAD export failed: verify the pinned checkpoint and output path.')
