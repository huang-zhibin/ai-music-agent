#!/usr/bin/env python3
"""Use Essentia to generate candidate music-library metadata from audio files."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple


EMBEDDING_MODEL = "discogs-effnet-bs64-1.pb"
HEADS = {
    "genres": "mtg_jamendo_genre-discogs-effnet-1",
    "moods_themes": "mtg_jamendo_moodtheme-discogs-effnet-1",
    "instruments": "mtg_jamendo_instrument-discogs-effnet-1",
    "voice_instrumental": "voice_instrumental-discogs-effnet-1",
    "vocal_timbre": "gender-discogs-effnet-1",
}


def _finite(value: Any) -> float:
    number = float(value)
    return number if math.isfinite(number) else 0.0


def _mean_scores(predictions: Any, labels: Sequence[str]) -> List[Tuple[str, float]]:
    """Aggregate frame predictions without requiring pandas in the analysis runtime."""

    rows = predictions.tolist() if hasattr(predictions, "tolist") else list(predictions)
    if not rows:
        return [(label, 0.0) for label in labels]
    if rows and not isinstance(rows[0], (list, tuple)):
        rows = [rows]
    totals = [0.0] * len(labels)
    valid_rows = 0
    for row in rows:
        if len(row) != len(labels):
            raise ValueError(
                "模型输出维度 %d 与标签数 %d 不一致" % (len(row), len(labels))
            )
        totals = [total + _finite(value) for total, value in zip(totals, row)]
        valid_rows += 1
    scores = [(label, total / valid_rows) for label, total in zip(labels, totals)]
    return sorted(scores, key=lambda item: item[1], reverse=True)


def _prediction_output(metadata: Dict[str, Any]) -> str:
    outputs = metadata.get("schema", {}).get("outputs", [])
    for output in outputs:
        if output.get("output_purpose") == "predictions":
            return str(output["name"])
    if outputs:
        return str(outputs[0]["name"])
    raise ValueError("模型元数据缺少输出节点")


def _top(scores: Sequence[Tuple[str, float]], limit: int) -> List[Dict[str, Any]]:
    return [
        {"label": label, "score": round(score, 6)}
        for label, score in list(scores)[:limit]
    ]


class EssentiaAnalyzer:
    def __init__(self, model_dir: Path, top_k: int = 8) -> None:
        try:
            import essentia  # type: ignore
            import essentia.standard as es  # type: ignore
        except ImportError as error:
            raise RuntimeError(
                "未安装 essentia-tensorflow，请在隔离虚拟环境中安装"
            ) from error

        self.essentia = essentia
        self.es = es
        self.model_dir = model_dir
        self.top_k = top_k
        embedding_path = model_dir / EMBEDDING_MODEL
        if not embedding_path.is_file():
            raise ValueError("缺少嵌入模型: %s" % embedding_path)
        self.embedding_model = es.TensorflowPredictEffnetDiscogs(
            graphFilename=str(embedding_path),
            output="PartitionedCall:1",
        )
        self.heads: Dict[str, Dict[str, Any]] = {}
        for result_name, base_name in HEADS.items():
            metadata_path = model_dir / (base_name + ".json")
            graph_path = model_dir / (base_name + ".pb")
            if not metadata_path.is_file() or not graph_path.is_file():
                raise ValueError("缺少分类模型: %s" % base_name)
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            labels = metadata.get("classes")
            if not isinstance(labels, list) or not all(isinstance(item, str) for item in labels):
                raise ValueError("模型标签无效: %s" % metadata_path)
            self.heads[result_name] = {
                "metadata": metadata,
                "labels": labels,
                "model": es.TensorflowPredict2D(
                    graphFilename=str(graph_path),
                    output=_prediction_output(metadata),
                ),
            }

    def analyze(self, audio_path: Path) -> Dict[str, Any]:
        if not audio_path.is_file():
            raise ValueError("音频文件不存在: %s" % audio_path)
        started = time.perf_counter()
        audio_44100 = self.es.MonoLoader(
            filename=str(audio_path), sampleRate=44100, resampleQuality=4
        )()
        if len(audio_44100) == 0:
            raise ValueError("音频内容为空")
        duration_seconds = len(audio_44100) / 44100.0
        bpm, beats, beat_confidence, _, _ = self.es.RhythmExtractor2013(
            method="multifeature"
        )(audio_44100)
        key, scale, key_strength = self.es.KeyExtractor(
            sampleRate=44100, profileType="edma"
        )(audio_44100)
        rms = self.es.RMS()(audio_44100)

        audio_16000 = self.es.MonoLoader(
            filename=str(audio_path), sampleRate=16000, resampleQuality=4
        )()
        embeddings = self.embedding_model(audio_16000)
        results: Dict[str, Any] = {}
        all_scores: Dict[str, List[Tuple[str, float]]] = {}
        for result_name, config in self.heads.items():
            predictions = config["model"](embeddings)
            scores = _mean_scores(predictions, config["labels"])
            all_scores[result_name] = scores
            results[result_name] = _top(scores, self.top_k)

        voice_scores = dict(all_scores["voice_instrumental"])
        gender_scores = dict(all_scores["vocal_timbre"])
        voice_probability = voice_scores.get("voice", 0.0)
        gender_top = all_scores["vocal_timbre"][0]
        if voice_probability < 0.5:
            vocal_candidate = "纯音乐或人声不明显"
        elif gender_top[1] < 0.6:
            vocal_candidate = "未知"
        else:
            vocal_candidate = {"female": "女声", "male": "男声"}.get(
                gender_top[0], "未知"
            )

        return {
            "analyzer": {
                "name": "Essentia",
                "version": getattr(self.essentia, "__version__", "unknown"),
                "model_family": "Discogs-EffNet + MTG classification heads",
            },
            "audio": {
                "filename": audio_path.name,
                "duration_seconds": round(duration_seconds, 3),
                "bpm": round(_finite(bpm), 3),
                "beat_confidence": round(_finite(beat_confidence), 6),
                "beat_count": len(beats),
                "key": key,
                "scale": scale,
                "key_strength": round(_finite(key_strength), 6),
                "rms": round(_finite(rms), 8),
            },
            "candidate_metadata": {
                "language": None,
                "language_reason": "Essentia 不提供歌词语种识别",
                "has_vocal": voice_probability >= 0.5,
                "voice_probability": round(voice_probability, 6),
                "vocal_timbre": vocal_candidate,
                "vocal_timbre_confidence": round(gender_top[1], 6),
                "genres": results["genres"],
                "moods_themes": results["moods_themes"],
                "instruments": results["instruments"],
            },
            "raw_predictions": results,
            "analysis_seconds": round(time.perf_counter() - started, 3),
            "review_required": True,
            "review_note": (
                "所有语义标签都是入库候选值；人声类型仅表示听感，"
                "不能直接覆盖正式元数据。"
            ),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="用 Essentia 分析歌曲入库候选元数据")
    parser.add_argument("audio", nargs="+", help="待分析的音频文件")
    parser.add_argument(
        "--model-dir",
        default=os.environ.get("ESSENTIA_MODEL_DIR", ""),
        help="Essentia 模型目录，也可设置 ESSENTIA_MODEL_DIR",
    )
    parser.add_argument("--top-k", type=int, default=8, help="每类返回前 K 个标签")
    parser.add_argument("--output", help="将 JSON 写入文件，默认输出到 stdout")
    parser.add_argument("--compact", action="store_true", help="输出紧凑 JSON")
    args = parser.parse_args()
    if not args.model_dir:
        parser.error("必须传 --model-dir 或设置 ESSENTIA_MODEL_DIR")
    if args.top_k < 1 or args.top_k > 30:
        parser.error("--top-k 必须在 1~30 之间")

    analyzer = EssentiaAnalyzer(Path(args.model_dir).expanduser().resolve(), args.top_k)
    analyses = [analyzer.analyze(Path(item).expanduser().resolve()) for item in args.audio]
    result: Any = analyses[0] if len(analyses) == 1 else {"items": analyses}
    rendered = json.dumps(
        result,
        ensure_ascii=False,
        indent=None if args.compact else 2,
        separators=(",", ":") if args.compact else None,
    ) + "\n"
    if args.output:
        Path(args.output).expanduser().resolve().write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
