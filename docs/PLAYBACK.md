# 播放与会话

## 1. session_id

- 首次请求可以不传，服务生成 `music-...` 并在响应顶层返回。
- 业务也可以直接使用设备 ID + 对话 ID 作为 `session_id`。
- 后续 `replace`、`previous`、`next` 必须复用同一个值。
- session 保存当前歌曲和有限审计历史，不自动保存上一轮筛选条件。
- 播放状态默认持久化到运行时 SQLite，服务重启后仍可继续导航。

## 2. 导航规则

固定曲库顺序为 `A → B → C`：

| 动作 | 结果 | 边界行为 |
|---|---|---|
| `next` | 向后移动一首 | `C → A` |
| `replace` | 与 next 同方向并排除当前歌曲 | 只有一首合格歌曲时 `no_alternative` |
| `previous` | 向前移动一首 | `A → C` |

上一首、下一首不根据随机播放历史决定方向，避免同一请求在不同时间得到不可预测结果。

## 3. 签名音频 URL

推荐成功时返回短期签名 `audio_url`。默认有效期为 3600 秒，可通过配置调整为 60～86400 秒。

标准播放器通常会自动发送 HTTP Range：

```http
GET /v1/public/audio/<song_id>?expires=...&signature=...
Range: bytes=0-262143
```

服务返回：

```http
HTTP/1.1 206 Partial Content
Accept-Ranges: bytes
Content-Range: bytes 0-262143/<total>
Content-Length: 262144
```

自定义下载器续传时可以继续请求 `Range: bytes=262144-`。每个分段请求都会重新校验签名有效期；URL 已过期时返回 HTTP 403，需要重新请求歌曲播放地址。

## 4. 端侧打断

```text
收到 play_music + audio_url
  -> 创建本轮 playback_token
  -> 下载并播放
用户再次说话
  -> 立即停止播放器
  -> 取消旧下载
  -> 使旧 playback_token 失效
  -> 发送新请求 + 原 session_id
  -> 只执行最新 token 对应的结果
```

Function Call 返回成功只说明服务已经选中歌曲，不代表设备已经完成下载或开始播放。端侧应自行上报下载失败、首帧播放、播放结束和打断状态。

