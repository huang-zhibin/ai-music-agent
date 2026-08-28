# AI Music Agent

面向智能硬件和外部智能体的 AI 原创音乐曲库 Agent。它把自然语言点歌或结构化 Function Call 转换为严格的曲库查询，返回真实可播放的歌曲和音频 URL，并支持换一首、上一首、下一首及会话连续播放。

本项目不收录明星歌曲、真人声纹模仿或翻唱曲目。仓库内置三首 AI 原创演示音频，便于直接体验完整播放链路。

## 核心能力

- **两种调用模式**：Agent 模式接收自然语言并调用内部模型；工具模式只执行外部智能体生成的结构化参数。
- **严格多维命中**：歌名、演唱主体、语种、主类型、曲风、情绪、场景、速度、人声类型、人声风格、年代、地区、主题和歌词关键词可组合过滤。
- **明确的匹配语义**：跨字段使用 AND，同一字段数组使用 OR，`exclusions` 使用 NOT，`preferences` 只参与排序。
- **拒绝错误兜底**：明确条件无候选时返回 `no_match`；指定歌名不存在时返回“曲库没有该歌曲”，不会换成其他歌曲。
- **连续播放控制**：通过 `session_id` 保存当前歌曲，按固定曲库顺序循环执行 `replace`、`previous` 和 `next`。
- **端侧播放闭环**：返回短期签名音频 URL，支持 HTTP Range、边下边播、断点续播和说话打断。
- **开放曲库**：支持二进制音频 + 元数据直接入库，也支持登记已有对象存储/CDN URL。
- **多协议复用**：REST、MCP、CLI 和 Web Demo 共用同一曲库、Function Contract 与推荐引擎。

## 架构

```mermaid
flowchart LR
    U[智能硬件 / Web Demo / MCP Client]
    U --> A[Agent 模式\n自然语言]
    U --> T[工具模式\n结构化 Function Call]
    A --> L[模型意图结构化]
    L --> C[统一 Function Contract]
    T --> C
    C --> P[PlaybackCoordinator\n会话与切歌]
    P --> R[RecommendationEngine\n硬过滤与软排序]
    R --> G[Catalog\n元数据与真实音频]
    G --> S[签名 audio_url]
    S --> D[端侧下载 / 播放 / 打断]
```

详细说明见 [系统架构](docs/ARCHITECTURE.md) 和 [源码结构](docs/SOURCE_STRUCTURE.md)。

## 两种接入模式

| 模式 | 调用入口 | 输入 | 是否调用内部模型 | 适合场景 |
|---|---|---|---|---|
| Agent 模式 | `POST /v1/agent/recommend_music` | 用户自然语言 + 可选 `session_id` | 是 | 直接把音乐服务当完整 Agent |
| 工具模式 | `POST /v1/function/recommend_music` | 结构化 Function Call + 可选 `session_id` | 否 | 硬件对话智能体已经完成意图理解 |

两个入口最终执行同一份 `MusicIntent`，因此过滤、无匹配和切歌行为一致。

## 快速运行

要求 Python 3.9+，核心服务仅使用 Python 标准库。

```bash
MUSIC_AGENT_AUDIO_SIGNING_KEY=local-development-signing-key \
python3 -m music_agent api --host 127.0.0.1 --port 8080
```

签名 key 用于给内置本地音频生成短期播放 URL；上面的值只适合本机体验，公开服务必须改成随机值。工具模式和 Web Demo 的基础播放不要求配置模型。

浏览器打开：

```text
http://127.0.0.1:8080/demo
```

命令行也可以直接查询：

```bash
python3 -m music_agent recommend '推荐一首欢乐的中文女声歌曲'
```

## 调用示例

### Agent 模式：自然语言点歌

```bash
curl -s http://127.0.0.1:8080/v1/agent/recommend_music \
  -H 'Content-Type: application/json' \
  -d '{
    "query": "推荐一首欢乐的中文女声歌曲，不要电子音乐",
    "session_id": "device-001-conversation-abc"
  }'
```

Agent 模式需要配置支持 Function Calling 的 OpenAI Chat Completions 兼容模型。配置只从环境变量或单次 Demo 请求读取，不应提交真实密钥。

### 工具模式：结构化查询

```bash
curl -s http://127.0.0.1:8080/v1/function/recommend_music \
  -H 'Content-Type: application/json' \
  -d '{
    "operation": "recommend",
    "requirements": {
      "languages": ["中文"],
      "moods": ["欢乐"],
      "vocal_genders": ["女声"]
    },
    "exclusions": {
      "genres": ["电子"]
    },
    "session_id": "device-001-conversation-abc"
  }'
```

### 换一首、上一首、下一首

```json
{"operation":"replace","session_id":"device-001-conversation-abc"}
```

```json
{"operation":"previous","session_id":"device-001-conversation-abc"}
```

```json
{"operation":"next","session_id":"device-001-conversation-abc"}
```

后续播放控制必须复用服务首次响应中的 `session_id`。详细规则见 [播放与会话](docs/PLAYBACK.md)。

## Web Demo

Web Demo 用同一页面测试两条链路：

- Agent 模式：输入自然语言，查看模型生成的结构化意图和最终歌曲。
- 工具模式：粘贴 Function Call JSON，验证音乐服务只做确定性检索。
- 返回歌曲后直接播放；发送新请求时立即停止当前音频。
- 展示 `resolved_intent`、`reason_code`、歌曲元数据和会话状态。
- 支持单曲/批量音乐上传、候选元数据编辑、校验和确认入库。

页面与截图见 [Web Demo 使用示例](docs/WEB_DEMO.md)。

## 歌曲入库

上传本地音频使用 multipart，不使用 Base64：

```bash
curl -X POST http://127.0.0.1:8080/v1/songs/upload \
  -F 'audio=@/absolute/path/song.mp3' \
  -F 'metadata={"title":"歌曲名称","type":"民谣","language":"普通话","vocal_gender":"女声","ai_original":true,"rights_confirmed":true};type=application/json'
```

服务会探测真实时长、归一化元数据并原子写入正式曲库。完整字段与错误返回见 [歌曲入库 API](docs/SONG_INGESTION.md)。

## 项目结构

```text
music_agent/          核心 Python 包
  api.py              REST API、Web Demo 和音频 Range 服务
  function_contract.py 统一 Function Call Schema 与校验
  intent_resolver.py  Agent/工具双模式意图入口
  recommender.py      严格过滤与软偏好排序
  playback.py         session、循环切歌和播放状态
  catalog.py          正式/自定义曲库与音频定位
  admission.py        上传、元数据校验和入库
  mcp_server.py       MCP stdio Server
  web/                Web Demo 前端
  data/               演示与真实曲库元数据
  assets/audio/       三首可播放 AI 原创示例音频
tests/                单元和接口测试
docs/                 架构、协议、播放与 Demo 文档
openapi.yaml          REST OpenAPI 3.0 定义
```

更细的模块输入、处理、输出和依赖关系见 [源码结构](docs/SOURCE_STRUCTURE.md)。

## 测试与密钥扫描

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_no_secrets.py .
```

提交前的密钥扫描会阻止真实模型 API Key、私钥和具体 Endpoint ID 进入仓库。

## 文档

- [系统架构](docs/ARCHITECTURE.md)
- [源码结构](docs/SOURCE_STRUCTURE.md)
- [Function Call 协议](docs/FUNCTION_CALL.md)
- [Web Demo 使用示例](docs/WEB_DEMO.md)
- [播放与会话](docs/PLAYBACK.md)
- [歌曲入库 API](docs/SONG_INGESTION.md)
- [OpenAPI 定义](openapi.yaml)

## License

代码使用 [Apache License 2.0](LICENSE)。仓库内置音频和对应歌词不属于 Apache-2.0，使用范围见 [示例音频许可说明](LICENSE-ASSETS.md)。
