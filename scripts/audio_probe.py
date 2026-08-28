#!/usr/bin/env python3
"""Decode an audio file and return its duration without classification models."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: audio_probe.py <audio-file>")
    path = Path(sys.argv[1]).resolve()
    if not path.is_file():
        raise SystemExit("audio file does not exist")
    try:
        import essentia.standard as es  # type: ignore
    except ImportError as error:
        raise SystemExit("essentia is not installed") from error
    sample_rate = 8000
    audio = es.MonoLoader(
        filename=str(path), sampleRate=sample_rate, resampleQuality=2
    )()
    if len(audio) == 0:
        raise SystemExit("audio is empty")
    sys.stdout.write(json.dumps({"duration_seconds": len(audio) / sample_rate}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
