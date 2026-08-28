# Web Demo 使用示例

Web Demo 用于直观看到“用户输入 → 结构化意图 → 曲库命中 → 页面播放”的完整链路。启动服务后访问：

```text
http://127.0.0.1:8080/demo
```

## 1. Agent 模式

Agent 模式把服务当成完整音乐 Agent：页面提交用户原话，服务内部模型调用 `recommend_music`，再由统一推荐引擎选歌。

![Agent 模式自然语言点歌](demo-agent-mode.png)

可测试：

- “推荐一首欢乐的中文女声歌曲”
- “唱一首英文歌”
- “唱《七里香》”并验证指定歌曲不存在时不会返回其他曲目
- “换一首 / 上一首 / 下一首”并观察 session 连续导航

页面会展示模型生成的结构化结果，便于确认语种、情绪、人声和排除条件是否放在正确字段。

## 2. 工具模式

工具模式把服务当成外部工具。页面直接提交 Function Call JSON，音乐服务不调用内部模型。

![工具模式输入](demo-tool-mode.png)

```json
{
  "operation": "recommend",
  "requirements": {
    "languages": ["中文"],
    "moods": ["欢乐"],
    "vocal_genders": ["女声"]
  },
  "exclusions": {},
  "preferences": {}
}
```

执行结果会显示最终歌曲、`resolved_intent`、`intent_source=tool_structured` 和播放状态：

![工具模式返回歌曲](demo-tool-result.png)

## 3. 无匹配验证

指定歌名是实体约束。曲库没有该歌曲时，页面显示 `no_match`，不会播放任意歌曲：

![指定歌曲不存在](demo-title-no-match.png)

预期关键字段：

```json
{
  "status": "no_match",
  "action": "none",
  "message": "曲库没有该歌曲",
  "song": null,
  "reason_code": "entity_not_found"
}
```

## 4. 播放和打断

- 返回 `action=play_music` 时，页面使用 `audio_url` 播放。
- 发送任何新请求前，页面立即暂停旧音频并取消旧播放状态。
- Agent 和工具模式分别保存自己的 `session_id`，避免两条测试链路互相污染。
- 点击“新会话”会清除当前模式的 session，下一条请求重新生成。

## 5. 歌曲入库页

入库区域支持：

1. 选择一首或多首音频。
2. 填写或修改歌名、主类型、语种、人声类型等元数据。
3. 查看音频分析得到的候选标签与证据来源。
4. 逐首校验并确认写入正式曲库。
5. 入库完成后立即在 Agent/工具模式中查询和播放。

候选标签用于辅助填写，不会未经确认直接覆盖正式元数据。

## 6. 接口关系

| 页面操作 | 后端接口 | 是否调用模型 |
|---|---|---|
| Agent 对话 | `POST /v1/demo/chat`，内部转 Agent 执行链路 | 是 |
| 工具对话 | `POST /v1/demo/chat`，内部转工具执行链路 | 否 |
| 获取 FC Schema | `GET /demo/function-tool.json` | 否 |
| 上传并直接入库 | `POST /v1/songs/upload` | 否 |
| 批量候选标签审核 | `/v1/admissions/*` | 可选候选分析 |

正式业务接入应直接调用 `/v1/agent/recommend_music` 或 `/v1/function/recommend_music`，不要依赖 Demo 编排接口。

