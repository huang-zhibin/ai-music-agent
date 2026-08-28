# Contributing

欢迎提交问题和代码改进。新增歌曲、过滤字段或接口行为时，请遵守以下约束：

1. 不提交明星歌曲、翻唱、真人声纹模仿或权利来源不明确的音频。
2. 明确过滤条件必须严格满足；不得用排序分数把不合格歌曲重新放回候选集。
3. REST、MCP、CLI 和 Web Demo 应复用同一核心执行器，避免协议行为漂移。
4. 新增 Function Call 字段时，同时更新 `function_contract.py`、`openapi.yaml`、文档和测试。
5. 不提交 API Key、Endpoint ID、密码、私钥、服务器地址或 `.env` 文件。

提交前运行：

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_no_secrets.py .
```

