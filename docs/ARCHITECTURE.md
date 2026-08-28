# 系统架构

## 1. 产品边界

AI Music Agent 负责把“用户想听什么”转成可验证的曲库条件，选择真实可播放歌曲，并返回端侧可执行的播放结果。

系统明确拆分四类职责：

| 责任 | 负责内容 | 不负责内容 |
|---|---|---|
| 意图理解 | 把自然语言变成标准 Function Call | 不直接编造歌曲，不绕过曲库 |
| 推荐执行 | 校验参数、硬过滤、软排序、返回无匹配原因 | 不放宽明确语种、人声、歌名等条件 |
| 播放会话 | 保存当前歌曲，处理换一首/上一首/下一首 | 不把历史筛选条件自动粘到下一轮 |
| 智能硬件 | 下载、播放、暂停、打断、处理过期 URL | Function Call 成功不等于端侧已经播放成功 |

## 2. 总体组件

```mermaid
flowchart LR
    subgraph Client[调用方]
      H[智能硬件]
      W[Web Demo]
      M[MCP Client]
    end

    subgraph Entry[接入层]
      A[Agent API\n自然语言]
      T[Tool API\n结构化参数]
      MS[MCP Server]
    end

    subgraph Core[统一核心]
      IR[IntentResolver]
      FC[Function Contract]
      PC[PlaybackCoordinator]
      RE[RecommendationEngine]
      CA[Catalog]
    end

    subgraph Asset[曲库资产]
      MD[歌曲元数据]
      AU[本地/远程音频]
      IN[AdmissionService]
    end

    H --> A
    H --> T
    W --> A
    W --> T
    M --> MS
    A --> IR
    IR --> FC
    T --> FC
    MS --> PC
    FC --> PC
    PC --> RE
    RE --> CA
    CA --> MD
    CA --> AU
    IN --> MD
    IN --> AU
```

## 3. 各模块输入、处理与输出

| 模块 | 输入 | 核心处理 | 输出 |
|---|---|---|---|
| `IntentResolver` | 自然语言或结构化请求 | Agent 模式强制模型调用 Function；工具模式拒绝自然语言并直接校验 | 标准 `MusicIntent` + `intent_source` |
| `Function Contract` | 模型/外部智能体生成的 JSON | 校验 operation、title、三类条件分组、运行时字段和未知字段 | 可执行的规范化请求或字段级错误 |
| `PlaybackCoordinator` | 规范化请求 + session | 获取当前曲目、决定导航方向、排除当前曲目、持久化新状态 | 推荐请求、播放状态或 `no_alternative` |
| `RecommendationEngine` | 曲库候选 + requirements/exclusions/preferences | 资产准入、实体约束、硬排除、硬过滤、软排序 | 合格歌曲、命中解释或 `no_match` |
| `Catalog` | 曲库 JSON、本地音频、运行时新增歌曲 | 加载、去重、分类、搜索、音频路径解析 | 统一歌曲对象和可播放候选 |
| `AdmissionService` | 二进制音频 + 元数据 | 解码探测时长、归一化、规则校验、原子保存 | HTTP 201 + 正式歌曲或字段级错误 |
| `MusicAPIHandler` | HTTP 请求 | 路由、鉴权钩子、JSON/multipart、Range、签名 URL | REST 响应、Demo 静态资源、音频字节流 |
| `MCPServer` | MCP JSON-RPC | 暴露查询、推荐和加歌工具，复用核心对象 | MCP tools/result |

## 4. Agent 模式链路

```mermaid
sequenceDiagram
    participant D as 智能硬件
    participant API as Agent API
    participant LLM as 内部模型
    participant C as Function Contract
    participant P as PlaybackCoordinator
    participant R as RecommendationEngine

    D->>API: query + session_id?
    API->>LLM: query + recommend_music Tool Schema
    LLM-->>API: Function Call 参数
    API->>C: 校验并规范化
    C->>P: MusicIntent + 运行时 session
    P->>R: 本轮过滤条件
    R-->>P: 歌曲或 no_match
    P-->>API: 更新后的 session 状态
    API-->>D: action + song + audio_url + session_id
```

关键边界：`session_id` 由 API 在模型调用前保存，模型只理解 `query` 中的音乐语义，不生成或修改会话 ID。

## 5. 工具模式链路

外部硬件智能体已经完成语言理解并生成 Function Call。音乐服务不再调用内部模型：

```text
外部智能体 -> POST /v1/function/recommend_music
           -> Function Contract 校验
           -> PlaybackCoordinator
           -> RecommendationEngine
           -> song / no_match
```

Agent 和工具模式只在“谁负责理解自然语言”上不同，之后完全复用同一执行链路。

## 6. 严格命中流程

```mermaid
flowchart TD
    A[全部曲库记录] --> B[保留 asset_status=ready 的真实可播放资产]
    B --> C{指定 title / artist?}
    C -->|实体不存在| N1[no_match\nentity_not_found\n曲库没有该歌曲]
    C -->|存在或未指定| D[应用 exclusions]
    D --> E[应用 requirements]
    E -->|无候选| N2[no_match\n没有对应歌曲，请重新换一首歌]
    E -->|有候选| F[preferences 软排序]
    F --> G[结合 session 排除当前曲目]
    G --> H[返回歌曲和签名 audio_url]
```

规则固定为：

- 不同过滤字段之间：AND。
- 同一字段数组的多个值：OR。
- `exclusions`：命中任一值即淘汰。
- `preferences`：只改变合格候选的顺序，不能改变候选资格。
- `title` 和 `artists`：实体约束，不存在时不返回替代歌曲。

## 7. 会话与播放

曲库顺序为 `A → B → C` 时：

- `next` / `replace`：`A → B → C → A`。
- `previous`：`A → C → B → A`。
- `replace` 会排除当前歌曲；只有一首合格候选时返回 `no_alternative`。
- session 只保存当前歌曲和有限审计历史，不保存上一轮的语种、情绪等过滤条件。

服务返回的 `audio_url` 支持 Range。端侧播放器负责真正的下载和播放；用户再次说话时，端侧应立即停止当前播放器和旧下载，然后发送新请求。

## 8. 曲库写入

直接入库只接受二进制音频和调用方确认的元数据，不让文本模型决定正式标签：

```text
multipart audio + metadata
  -> 限流与大小校验
  -> 音频解码和真实时长探测
  -> 元数据归一化
  -> AI 原创/权利/字段规则校验
  -> 音频与曲库记录原子保存
  -> 新歌曲立即参与 REST/MCP/CLI 推荐
```

音频分析模型可以生成候选标签，但候选结果必须由内容提供方确认后才能成为正式曲库元数据。

