from __future__ import annotations

import argparse
import json
import os
from typing import Optional, Sequence

from .api import run_api
from .catalog import Catalog
from .ingestion import ingest_local_song
from .mcp_server import run_stdio
from .recommender import RecommendationEngine


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="多语种 AI 音乐曲库 Agent")
    parser.add_argument("--catalog", default=os.environ.get("MUSIC_CATALOG_PATH"), help="自定义 songs.json 路径")
    parser.add_argument(
        "--custom-catalog",
        default=os.environ.get("MUSIC_CUSTOM_CATALOG_PATH"),
        help="开发者自定义歌曲持久化 JSON 路径（默认 runtime/custom_songs.json）",
    )
    parser.add_argument("--real-catalog", default=os.environ.get("MUSIC_REAL_CATALOG_PATH"), help="版本化真实曲库 JSON 路径")
    parser.add_argument("--audio-root", default=os.environ.get("MUSIC_AUDIO_ROOT"), help="已入库本地音频目录")
    parser.add_argument(
        "--runtime-audio-root",
        default=os.environ.get("MUSIC_RUNTIME_AUDIO_ROOT"),
        help="Web/API 审核入库音频的持久化目录",
    )
    parser.add_argument(
        "--admission-root",
        default=os.environ.get("MUSIC_ADMISSION_ROOT"),
        help="上传草稿、分析结果和批次记录目录",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    api_parser = subparsers.add_parser("api", help="启动 REST API")
    api_parser.add_argument("--host", default="127.0.0.1")
    api_parser.add_argument("--port", type=int, default=8080)

    subparsers.add_parser("mcp", help="启动 stdio MCP Server")

    recommend_parser = subparsers.add_parser("recommend", help="在命令行直接推荐")
    recommend_parser.add_argument("query")
    recommend_parser.add_argument("--limit", type=int, default=None)
    recommend_parser.add_argument("--discovery", choices=["balanced", "popular", "niche"], default=None)

    add_parser = subparsers.add_parser("add-song", help="从 JSON 文件添加开发者自定义歌曲")
    add_parser.add_argument("json_file")

    ingest_parser = subparsers.add_parser("ingest-local", help="将 incoming/audio 中的音频加入版本化开源曲库")
    ingest_parser.add_argument("metadata_json")
    ingest_parser.add_argument("--incoming-audio", default=None, help="待入库音频目录")

    args = parser.parse_args(argv)
    if args.command == "api":
        run_api(
            args.host,
            args.port,
            args.catalog,
            args.custom_catalog,
            args.real_catalog,
            args.audio_root,
            args.runtime_audio_root,
            args.admission_root,
        )
    elif args.command == "mcp":
        run_stdio(args.catalog, args.custom_catalog, args.real_catalog, args.audio_root)
    elif args.command == "recommend":
        engine = RecommendationEngine(Catalog.load(args.catalog, args.custom_catalog, args.real_catalog, args.audio_root))
        payload = {"query": args.query}
        if args.limit is not None:
            payload["limit"] = args.limit
        if args.discovery is not None:
            payload["discovery"] = args.discovery
        result = engine.recommend(payload)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "add-song":
        with open(args.json_file, "r", encoding="utf-8") as file:
            payload = json.load(file)
        song = Catalog.load(args.catalog, args.custom_catalog, args.real_catalog, args.audio_root).add_custom_song(payload)
        print(json.dumps({"message": "添加成功", "song": song.to_dict()}, ensure_ascii=False, indent=2))
    elif args.command == "ingest-local":
        song = ingest_local_song(
            args.metadata_json,
            incoming_audio_root=args.incoming_audio,
            audio_root=args.audio_root,
            real_catalog_path=args.real_catalog,
            base_catalog_path=args.catalog,
            custom_catalog_path=args.custom_catalog,
        )
        print(json.dumps({"message": "本地音频入库成功", "song": song.to_dict()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
