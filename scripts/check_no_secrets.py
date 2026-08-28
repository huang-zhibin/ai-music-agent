#!/usr/bin/env python3
"""在开源或 CI 前阻止真实模型密钥和方舟 Endpoint ID 进入仓库。"""

from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path
from typing import Iterable, List


TEXT_SUFFIXES = {
    "",
    ".env",
    ".example",
    ".json",
    ".md",
    ".py",
    ".toml",
    ".txt",
    ".yaml",
    ".yml",
}
IGNORED_DIRECTORIES = {".git", "__pycache__", "dist", "runtime"}
SAFE_MARKERS = ("replace-", "example", "test", "secret-test", "your-", "<")
ENV_SECRET = re.compile(
    r"^\s*(?:export\s+)?(?:MUSIC_AGENT_LLM_API_KEY|ARK_API_KEY)\s*=\s*['\"]?([^'\"\s#]*)",
    re.IGNORECASE,
)
JSON_SECRET = re.compile(
    r"['\"](?:MUSIC_AGENT_LLM_API_KEY|ARK_API_KEY|api_key)['\"]\s*:\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
ARK_ENDPOINT_ID = re.compile(r"\bep-\d{12,}-[a-z0-9]+\b", re.IGNORECASE)
PRIVATE_KEY_MARKER = re.compile(r"BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY")
URL_WITH_CREDENTIALS = re.compile(r"https?://[^\s/:]+:[^\s/@]+@", re.IGNORECASE)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
SENSITIVE_FILE_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}
SENSITIVE_FILE_NAMES = {".env", "credentials.json", "secrets.json"}


def scan(root: Path) -> List[str]:
    findings: List[str] = []
    for path in root.rglob("*"):
        if not path.is_file() or any(part in IGNORED_DIRECTORIES for part in path.relative_to(root).parts):
            continue
        if path.name in SENSITIVE_FILE_NAMES or path.suffix.lower() in SENSITIVE_FILE_SUFFIXES:
            findings.append("%s 是不应提交的敏感配置文件" % path.relative_to(root))
    for path in _text_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        relative = path.relative_to(root)
        for line_number, line in enumerate(text.splitlines(), 1):
            env_match = ENV_SECRET.search(line)
            json_match = JSON_SECRET.search(line)
            value = env_match.group(1) if env_match else json_match.group(1) if json_match else ""
            if value and not value.lower().startswith(SAFE_MARKERS):
                findings.append("%s:%d 包含疑似真实 API Key" % (relative, line_number))
            if ARK_ENDPOINT_ID.search(line):
                findings.append("%s:%d 包含真实格式的方舟 Endpoint ID" % (relative, line_number))
            if PRIVATE_KEY_MARKER.search(line):
                findings.append("%s:%d 包含私钥内容" % (relative, line_number))
            if URL_WITH_CREDENTIALS.search(line):
                findings.append("%s:%d 包含 URL 明文账号密码" % (relative, line_number))
            for candidate in IPV4.findall(line):
                if _is_public_ipv4(candidate):
                    findings.append("%s:%d 包含公网 IPv4 地址" % (relative, line_number))
    return findings


def _is_public_ipv4(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return bool(address.version == 4 and address.is_global)


def _text_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in IGNORED_DIRECTORIES for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name.startswith(".env"):
            yield path


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    findings = scan(root)
    if findings:
        print("检测到不能提交到 GitHub 的配置：")
        print("\n".join(findings))
        return 1
    print("secret scan: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
