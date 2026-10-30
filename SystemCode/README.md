# System code

Start with the [installation and user guide](../ProjectReport/INSTALLATION_AND_USER_GUIDE.md). The backend requires `--model-services` for real speech processing and `--summary-services` for configured summaries.

| Directory | Purpose |
| --- | --- |
| [backend](backend/README.md) | FastAPI, SQLite/files, workers, transcript storage and exports |
| [frontend](frontend/README.md) | Upload, progress, speaker filtering, audio replay, summary and download |
| [config](config/README.md) | Shared defaults and pinned model release |
| [data](data/README.md) | Verified AMI acquisition and preparation; see the top-level [Dataset guide](../Dataset/README.md) |
| [models/inference](models/inference/README.md) | Selected medium/v5 and Robust-Libri bundle, acquisition and inference |
| [models/asr](models/asr/README.md) | Shared Whisper runtime, scoring and historical baseline tools |
| [models/alignment](models/alignment/README.md) | CTC word alignment and quality checks |
| [models/speaker](models/speaker/README.md) | ECAPA-TDNN assets, embeddings and clustering handoff |
| [models/vad](models/vad/README.md) | Selected TCN and baseline VAD implementations |
| [tests](tests/README.md) | Backend/model contract and regression tests |

## Validation

From the repository root, in the Python environment:

```bash
python -m pip install -r SystemCode/backend/requirements-ci.txt
python -m unittest discover -s .github/scripts -p "test_*.py"
python .github/scripts/check_repository.py
python -m pytest SystemCode/tests -q
```

From `SystemCode/frontend`, run `npm ci`, `npm run lint`, `npm run test:ci` and `npm run build`. CI uses Python 3.11 and Node 22. These checks exercise code and small fixtures without downloading AMI, training models or calling the paid summary service.

The final report records real-model evaluation. The local turn/segment route and model-improvement experiments are not shipped as the default application.
