# Function Call 协议

## 1. 标准语义

Agent 模式内部模型与工具模式外部智能体使用同一份 `recommend_music` 定义。模型只生成音乐语义，不生成 `session_id` 等业务上下文。

```json
{
  "operation": "recommend",
  "title": "",
  "requirements": {
    "languages": ["中文"],
    "moods": ["欢乐"],
    "vocal_genders": ["女声"]
  },
  "exclusions": {
    "genres": ["电子"]
  },
  "preferences": {
    "scenes": ["通勤"]
  }
}
```

| 顶层字段 | 类型 | 含义 |
|---|---|---|
| `operation` | string | `recommend`、`replace`、`previous`、`next` |
| `title` | string | 用户明确指定的完整歌名；与 `recommend` 一起使用 |
| `requirements` | object | 必须满足的硬条件 |
| `exclusions` | object | 明确不要的硬排除条件 |
| `preferences` | object | 最好、优先、尽量满足的软偏好 |

## 2. 条件字段

三个条件分组使用完全相同的字段：

| 字段 | 类型 | 过滤维度 | 示例 |
|---|---|---|---|
| `artists` | string[] | AI 虚拟歌手或演唱主体 | `["AI虚拟歌手"]` |
| `types` | string[] | 歌曲主类型 | `["儿歌"]` |
| `languages` | string[] | 语种 | `["中文"]` |
| `genres` | string[] | 曲风 | `["民谣"]` |
| `moods` | string[] | 情绪 | `["欢乐"]` |
| `scenes` | string[] | 使用场景 | `["通勤"]` |
| `tempos` | string[] | 速度感 | `["明快"]` |
| `vocal_genders` | string[] | 演唱类型 | `["女声"]` |
| `vocal_styles` | string[] | 人声风格 | `["清亮"]` |
| `eras` | string[] | 年代 | `["2020年代"]` |
| `regions` | string[] | 地区或文化区域 | `["中国"]` |
| `topics` | string[] | 内容主题 | `["旅行"]` |
| `lyric_keywords` | string[] | 歌词片段或关键词 | `["售票口"]` |

同一数组是 OR，不同字段是 AND。模型只填写用户实际表达的字段，不根据常识擅自补充。

## 3. 动作

| 用户话术 | Function Call |
|---|---|
| 推荐一首中文歌 | `{"operation":"recommend","requirements":{"languages":["中文"]}}` |
| 唱《风从旧车站来》 | `{"operation":"recommend","title":"风从旧车站来"}` |
| 换一首 | `{"operation":"replace"}` |
| 上一首 | `{"operation":"previous"}` |
| 下一首 | `{"operation":"next"}` |

没有 `play_by_title` 动作。指定歌名始终使用 `operation=recommend + title`。

## 4. 运行时字段

业务在模型输出外附加以下字段：

| 字段 | 用途 |
|---|---|
| `session_id` | 保存当前歌曲，连续执行切歌 |
| `current_song_id` | 无状态恢复或显式同步当前歌曲 |
| `exclude_song_ids` | 调用方明确拉黑的歌曲 ID |
| `reset_session` | 清空复用 session 的旧播放状态 |

Agent 模式请求示例：

```json
{
  "query": "来一首歌词里有售票口的中文男声民谣，不要伤感",
  "session_id": "device-001-conversation-abc"
}
```

工具模式请求示例：

```json
{
  "operation": "recommend",
  "requirements": {
    "languages": ["中文"],
    "genres": ["民谣"],
    "vocal_genders": ["男声"],
    "lyric_keywords": ["售票口"]
  },
  "exclusions": {
    "moods": ["伤感"]
  },
  "session_id": "device-001-conversation-abc"
}
```

完整可导入 JSON Schema 可由运行中的服务获取：

```http
GET /demo/function-tool.json
```

