# 源码结构

## 1. 顶层目录

| 路径 | 作用 | 是否运行时写入 |
|---|---|---|
| `music_agent/` | Python 核心实现与内置 Web Demo | 否 |
| `music_agent/data/` | 版本化曲库元数据 | 开发者显式入库时可更新 |
| `music_agent/assets/audio/` | 随仓库分发的真实示例音频 | 开发者显式入库时可更新 |
| `runtime/` | 动态加歌、上传音频、session SQLite 等运行时数据 | 是，默认被 Git 忽略 |
| `incoming/` | 本地音频入库的待处理区 | 是，音频/元数据默认不提交 |
| `tests/` | 核心、REST、MCP 和安全回归测试 | 否 |
| `scripts/` | 音频探测、候选标签分析、密钥扫描 | 否 |
| `docs/` | 架构、协议、Demo、播放和入库说明 | 否 |

## 2. 核心 Python 模块

### `music_agent/models.py`

定义统一 `Song` 数据模型和正式入库校验：歌曲 ID、AI 原创声明、语种、人声类型、标签数组、数值范围、本地音频路径和远程 URL。REST、MCP、CLI 都使用同一个模型，避免同一首歌在不同入口下含义不同。

### `music_agent/taxonomy.py`

保存过滤字段与歌曲属性的映射，负责别名归一和匹配。新增语种、曲风、情绪等维度时，应先在这里定义标准值和匹配关系。

### `music_agent/function_contract.py`

定义 `recommend_music` Function Tool Schema，并校验：

- `operation`: `recommend` / `replace` / `previous` / `next`
- `title`
- `requirements` / `exclusions` / `preferences`
- 运行时 `session_id` / `current_song_id` / `exclude_song_ids` / `reset_session`

这里是 Agent 模式和工具模式共同的协议边界。

### `music_agent/intent_resolver.py`

实现双模式入口：

- `resolve_agent()`：接收自然语言，调用 OpenAI Chat Completions 兼容模型并强制生成 Function Call。
- `resolve_tool()`：接收结构化参数，不调用模型。

两者都输出规范化 `MusicIntent`，随后进入同一播放器与推荐引擎。

### `music_agent/recommender.py`

执行推荐算法：

1. 只选择真实可播放资产。
2. 校验歌名/演唱者实体约束。
3. 应用 exclusions。
4. 应用 requirements。
5. 在合格候选内按 preferences、标签、热度和多样性排序。
6. 返回结果和可读原因。

排序永远不能覆盖硬过滤。

### `music_agent/playback.py`

管理播放会话和导航：

- 自动生成或复用 `session_id`。
- 保存当前歌曲和有限历史。
- 固定曲库顺序首尾循环。
- 防止客户端用过期 `current_song_id` 覆盖新状态。
- 使用 SQLite 保存 session，使服务重启后仍可继续切歌。

### `music_agent/catalog.py`

加载三类曲库：内置演示元数据、真实示例曲库、运行时自定义曲库。负责歌曲去重、分类聚合、搜索、音频文件定位和持久化动态加歌。

### `music_agent/admission.py`

处理上传和入库：multipart 文件限制、音频格式、真实时长探测、候选标签、用户确认、字段归一、冲突检测和原子提交。新接入优先使用单曲直接上传接口；旧批次审核接口只保留兼容性。

### `music_agent/api.py`

基于 Python 标准库 `ThreadingHTTPServer` 实现：

- Agent/工具推荐接口。
- 歌曲查询与直接上传。
- Web Demo 静态资源和 Demo 编排接口。
- 本地音频、签名公网音频和 HTTP Range。
- JSON、multipart、CORS、统一错误和可选 API Key 验证。

### `music_agent/mcp_server.py`

实现 MCP stdio Server，暴露分类、搜索、推荐、单曲详情和自定义加歌工具。MCP 只负责协议适配，实际推荐仍复用 `Catalog`、`RecommendationEngine` 和 `PlaybackCoordinator`。

### `music_agent/intent.py`

保留的本地规则解析器，主要用于 CLI、兼容和无模型的基础表达测试。正式 Agent 模式以模型 Function Call 为主要语义入口，工具模式由外部智能体完成意图理解。

### `music_agent/ingestion.py`

实现本地文件入库命令：校验待处理音频、复制到版本化资产目录、更新 `real_songs.json`，并保留原始文件。

## 3. Web Demo

| 文件 | 职责 |
|---|---|
| `music_agent/web/index.html` | Agent/工具模式、模型配置、对话与入库页面结构 |
| `music_agent/web/styles.css` | 响应式深色界面、消息卡片和入库编辑器样式 |
| `music_agent/web/app.js` | 模式状态、session、请求、音频播放、打断、上传和结果渲染 |
| `music_agent/web/music-agent.svg` | 浏览器图标和产品标识 |

Web Demo 不包含独立业务后端，它调用同一进程暴露的 `/v1/demo/chat`、`/v1/songs/upload` 等接口。

## 4. 测试结构

| 测试文件 | 覆盖范围 |
|---|---|
| `test_intent_resolver.py` | Agent/工具模式边界、模型 FC、session 合并 |
| `test_recommender.py` | AND/OR/NOT、偏好排序、实体和无匹配 |
| `test_playback.py` | replace/previous/next、循环、SQLite session |
| `test_api.py` | REST、签名 URL、Range、上传、错误响应、Demo |
| `test_admission.py` | 音频分析草稿、校验和原子入库 |
| `test_custom_catalog.py` | 自定义歌曲和持久化 |
| `test_mcp.py` | MCP 初始化、工具列表和工具调用 |
| `test_no_secrets.py` | 仓库敏感信息扫描 |

## 5. 扩展规则

- 新增过滤字段：同步修改模型、taxonomy、Function Schema、推荐器、OpenAPI、文档和测试。
- 新增入口协议：只做适配，必须复用现有 `Catalog` 与执行器。
- 新增模型厂商：适配 OpenAI Chat Completions/Function Calling 兼容层，不让厂商响应直接进入推荐器。
- 新增曲库来源：先转换为统一 `Song`，通过同一准入校验后才进入正式候选。

