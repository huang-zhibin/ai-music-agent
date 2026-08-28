# 歌曲入库 API

## 1. 上传方式

本地音频使用 multipart 二进制上传：

```http
POST /v1/songs/upload
Content-Type: multipart/form-data
```

表单字段：

- `audio`：MP3、WAV、M4A、AAC、FLAC 或 OGG 音频文件。
- `metadata`：JSON 元数据。

不使用 Base64：Base64 会额外增加体积和 JSON 内存开销。音频已经位于对象存储/CDN 时，不必重复上传，可调用 `POST /v1/songs` 提交 `audio_url + metadata`。

## 2. 最少元数据

```json
{
  "title": "The Light You Left Behind",
  "type": "伤感",
  "language": "英语",
  "vocal_gender": "男声",
  "ai_original": true,
  "rights_confirmed": true
}
```

| 字段 | 是否必填 | 作用 |
|---|---|---|
| `title` | 是 | 指定歌名查询和展示 |
| `type` | 是 | 主类型过滤 |
| `language` | 是 | 语种硬过滤 |
| `vocal_gender` | 是 | 演唱类型硬过滤 |
| `ai_original` | 必须为 true | 明确资产属于 AI 原创边界 |
| `rights_confirmed` | 必须为 true | 内容提供方确认拥有相应使用权 |
| `genres/moods/scenes/...` | 否 | 增强曲风、情绪、场景等检索 |
| `id` | 否 | 服务按歌名生成并校验唯一性 |
| `duration_seconds` | 否 | 服务从音频解码探测真实时长 |

## 3. 请求示例

```bash
curl -X POST http://127.0.0.1:8080/v1/songs/upload \
  -F 'audio=@/absolute/path/the-light-you-left-behind.mp3' \
  -F 'metadata={"title":"The Light You Left Behind","type":"伤感","language":"英语","vocal_gender":"男声","genres":["原声流行"],"moods":["伤感"],"ai_original":true,"rights_confirmed":true};type=application/json'
```

成功返回 HTTP 201：

```json
{
  "message": "歌曲已上传并正式入库",
  "song": {
    "id": "the-light-you-left-behind",
    "title": "The Light You Left Behind",
    "type": "伤感",
    "language": "英语",
    "vocal_gender": "男声",
    "duration_seconds": 201,
    "audio_url": "/v1/audio/the-light-you-left-behind"
  }
}
```

## 4. 服务校验

按以下顺序执行：

1. multipart 结构、文件数量和请求体大小。
2. 文件扩展名、可解码性和真实时长。
3. title、type、language、vocal_gender 的类型和标准值。
4. AI 原创、权利确认和使用范围声明。
5. 歌曲 ID 和音频资产是否重复。
6. 所有数组字段、数值范围和 URL/本地路径安全。
7. 音频和曲库记录原子写入；任一步失败都不留下半条数据。

校验只能确认声明、文件和字段一致性，不能仅凭元数据证明真实创作来源、权利真实性或标签听感。正式内容仍应保留生成记录和人工试听确认。

## 5. 批量上传

新接入方对每首歌分别调用 `POST /v1/songs/upload`，可以串行或采用受控并发。每首歌曲独立成功或失败，不需要管理批次状态。

Web Demo 中保留候选标签审核流程，适合先由音频模型生成建议、再由用户修改确认；正式写入仍通过同一元数据校验。

