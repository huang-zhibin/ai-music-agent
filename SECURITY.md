# Security Policy

## Reporting

请不要在公开 Issue 中提交真实 API Key、模型 Endpoint、服务器地址、密码、私钥或包含这些信息的日志。安全问题请通过 GitHub Security Advisory 私下报告。

## Credential handling

- 所有密钥只通过环境变量或调用方的安全配置注入。
- `.env`、私钥、运行时数据库和上传草稿默认被 `.gitignore` 排除。
- Web Demo 的临时模型配置仅用于单次请求，不写入曲库或仓库。
- 提交前运行 `python3 scripts/check_no_secrets.py .`。

如果密钥曾出现在聊天、终端、日志或 Git 历史中，应立即轮换；仅从文件中删除并不能使旧密钥恢复安全。

