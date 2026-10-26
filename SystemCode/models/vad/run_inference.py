"""Offline audio-only SpeechIntervals CLI, callable from any directory."""
import argparse
import hashlib
from pathlib import Path
import sys
import threading
import time
import wave
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'backend')]
from meettrace_vad.runtime import build_service
from meettrace_vad.postprocessing import Postprocessing, PostprocessedVadService
from meettrace_backend.pipeline.contracts import Recording, Context, Cancelled


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--meeting-id', required=True)
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--median-frames', type=int, default=1)
    parser.add_argument('--max-gap-sec', type=float, default=0.0)
    parser.add_argument('--min-speech-sec', type=float, default=0.0)
    args = parser.parse_args(argv)
    stop = threading.Event()
    try:
        if not 0 < args.timeout <= 120:
            raise ValueError('Timeout must be in (0, 120] seconds')
        context = Context(stop, time.monotonic() + args.timeout)
        service = PostprocessedVadService(build_service(args.model), Postprocessing(
            args.median_frames, args.max_gap_sec, args.min_speech_sec))
        h = hashlib.sha256()
        with args.audio.open('rb') as stream:
            while block := stream.read(1024 * 1024):
                context.check()
                h.update(block)
                if stream.tell() > 115200044:
                    raise ValueError('Audio size exceeded')
        with wave.open(str(args.audio), 'rb') as wav:
            total = wav.getnframes()
        recording = Recording(meeting_id=args.meeting_id, duration_sec=total / 16000,
                              normalized_samples=total, normalized_path=args.audio.resolve(), normalized_sha256=h.hexdigest())
        print(service(recording, context).model_dump_json())
        return 0
    except (OSError, ValueError, wave.Error, EOFError, Cancelled):
        parser.exit(2, 'VAD inference failed: check model, standard audio and timeout.\n')


if __name__ == '__main__':
    raise SystemExit(main())
