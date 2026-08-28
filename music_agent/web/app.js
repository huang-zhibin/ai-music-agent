"use strict";

const state = {
  view: "chat",
  mode: "agent",
  sessions: { agent: "", tool: "" },
  agentConfiguration: {
    useServerDefault: true,
    provider: "volcengine",
    baseUrl: "https://ark.cn-beijing.volces.com/api/v3",
    model: "",
    apiKey: "",
    timeout: 20,
  },
  controller: null,
  busy: false,
  toastTimer: null,
  admission: {
    files: [],
    batch: null,
    selectedTrackId: "",
    pollTimer: null,
    busy: false,
  },
};

const elements = {
  viewButtons: [...document.querySelectorAll(".view-button")],
  chatWorkspace: document.querySelector("#chat-workspace"),
  admissionWorkspace: document.querySelector("#admission-workspace"),
  serviceState: document.querySelector("#service-state"),
  serviceStateText: document.querySelector("#service-state-text"),
  modeButtons: [...document.querySelectorAll(".mode-button")],
  routeCopy: document.querySelector("#route-copy"),
  agentModelConfig: document.querySelector("#agent-model-config"),
  agentKey: document.querySelector("#agent-key"),
  useServerDefault: document.querySelector("#use-server-default"),
  customFields: document.querySelector("#custom-model-fields"),
  provider: document.querySelector("#provider"),
  modelBaseUrl: document.querySelector("#model-base-url"),
  modelId: document.querySelector("#model-id"),
  modelKey: document.querySelector("#model-key"),
  modelTimeout: document.querySelector("#model-timeout"),
  functionToolCard: document.querySelector("#function-tool-card"),
  functionToolName: document.querySelector("#function-tool-name"),
  functionToolSchema: document.querySelector("#function-tool-schema"),
  chatTitle: document.querySelector("#chat-title"),
  chatSubtitle: document.querySelector("#chat-subtitle"),
  modePill: document.querySelector("#mode-pill"),
  sessionId: document.querySelector("#session-id"),
  newSession: document.querySelector("#new-session"),
  conversation: document.querySelector("#conversation"),
  composer: document.querySelector("#composer"),
  queryInput: document.querySelector("#query-input"),
  sendButton: document.querySelector("#send-button"),
  playerCard: document.querySelector("#player-card"),
  audio: document.querySelector("#audio-player"),
  trackTitle: document.querySelector("#track-title"),
  trackMeta: document.querySelector("#track-meta"),
  playToggle: document.querySelector("#play-toggle"),
  progress: document.querySelector("#progress"),
  elapsed: document.querySelector("#elapsed"),
  duration: document.querySelector("#duration"),
  toast: document.querySelector("#toast"),
  admissionAgentKey: document.querySelector("#admission-agent-key"),
  musicFiles: document.querySelector("#music-files"),
  uploadDropzone: document.querySelector("#upload-dropzone"),
  uploadFileList: document.querySelector("#upload-file-list"),
  uploadCreator: document.querySelector("#upload-creator"),
  uploadEngine: document.querySelector("#upload-engine"),
  uploadProvider: document.querySelector("#upload-provider"),
  admissionUseAi: document.querySelector("#admission-use-ai"),
  admissionServerModel: document.querySelector("#admission-server-model"),
  uploadBatch: document.querySelector("#upload-batch"),
  admissionBatchCopy: document.querySelector("#admission-batch-copy"),
  batchStatus: document.querySelector("#batch-status"),
  admissionEmpty: document.querySelector("#admission-empty"),
  admissionReviewContent: document.querySelector("#admission-review-content"),
  trackTabs: document.querySelector("#track-tabs"),
  trackReview: document.querySelector("#track-review"),
  validateBatch: document.querySelector("#validate-batch"),
  confirmBatch: document.querySelector("#confirm-batch"),
  confirmAiOriginal: document.querySelector("#confirm-ai-original"),
  confirmMetadata: document.querySelector("#confirm-metadata"),
  confirmRights: document.querySelector("#confirm-rights"),
  confirmScope: document.querySelector("#confirm-scope"),
};

function saveAgentConfiguration() {
  state.agentConfiguration.useServerDefault = elements.useServerDefault.checked;
  state.agentConfiguration.provider = elements.provider.value;
  state.agentConfiguration.baseUrl = elements.modelBaseUrl.value.trim();
  state.agentConfiguration.model = elements.modelId.value.trim();
  state.agentConfiguration.apiKey = elements.modelKey.value;
  state.agentConfiguration.timeout = Number(elements.modelTimeout.value || 20);
}

function loadAgentConfiguration() {
  const config = state.agentConfiguration;
  elements.useServerDefault.checked = config.useServerDefault;
  elements.provider.value = config.provider;
  elements.modelBaseUrl.value = config.baseUrl;
  elements.modelId.value = config.model;
  elements.modelKey.value = config.apiKey;
  elements.modelTimeout.value = String(config.timeout);
  updateCustomFields();
}

function updateCustomFields() {
  const disabled = elements.useServerDefault.checked;
  elements.customFields.setAttribute("aria-disabled", disabled ? "true" : "false");
  [...elements.customFields.querySelectorAll("input, select")].forEach((input) => {
    input.disabled = disabled;
  });
}

function switchMode(mode) {
  if (!["agent", "tool"].includes(mode) || mode === state.mode) return;
  if (state.mode === "agent") saveAgentConfiguration();
  interruptPlayback();
  if (state.controller) state.controller.abort();
  state.mode = mode;
  elements.modeButtons.forEach((button) => {
    const active = button.dataset.mode === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
  });

  const agentMode = mode === "agent";
  elements.routeCopy.textContent = agentMode
    ? "用户原话由音乐 Agent 内部模型结构化，再查询曲库。"
    : "外部智能体先完成意图理解；音乐服务只校验并执行结构化 FC。";
  elements.agentModelConfig.hidden = !agentMode;
  elements.functionToolCard.hidden = agentMode;
  elements.chatTitle.textContent = agentMode ? "Agent 模式" : "工具模式";
  elements.chatSubtitle.textContent = agentMode
    ? "自然语言 → Agent 推理 → 严格过滤 → 播放"
    : "结构化 FC → 协议校验 → 严格过滤 → 播放";
  elements.modePill.textContent = agentMode ? "AGENT" : "TOOL";
  elements.modePill.className = `mode-pill ${agentMode ? "agent" : "tool"}`;
  elements.queryInput.placeholder = agentMode
    ? "说出你想听的歌，或输入“下一首”……"
    : "粘贴 recommend_music 的 JSON 参数……";
  elements.queryInput.setAttribute("aria-label", agentMode ? "自然语言音乐诉求" : "结构化 Function Call JSON");
  elements.queryInput.value = agentMode ? "" : JSON.stringify({
    operation: "recommend",
    requirements: { languages: ["中文"], moods: ["快乐"] },
    exclusions: {},
    preferences: {},
  }, null, 2);
  refreshSessionLabel();
  addSystemDivider(agentMode ? "已切换到 Agent 模式" : "已切换到工具模式（不会调用模型）");
}

function refreshSessionLabel() {
  elements.sessionId.textContent = state.sessions[state.mode] || "尚未创建";
  elements.sessionId.title = state.sessions[state.mode] || "";
}

function addSystemDivider(text) {
  const node = document.createElement("div");
  node.className = "message-meta system-divider";
  node.textContent = text;
  elements.conversation.appendChild(node);
  scrollConversation();
}

function addUserMessage(text) {
  const article = document.createElement("article");
  article.className = "message user-message";
  article.innerHTML = `
    <div class="avatar user-avatar" aria-hidden="true">你</div>
    <div class="message-body">
      <div class="message-meta">测试用户 · ${state.mode === "agent" ? "Agent 模式" : "工具模式"}</div>
      <div class="message-bubble"><p></p></div>
    </div>`;
  article.querySelector("p").textContent = text;
  elements.conversation.appendChild(article);
  scrollConversation();
}

function addTypingMessage() {
  const article = document.createElement("article");
  article.className = "message agent-message";
  article.dataset.typing = "true";
  article.innerHTML = `
    <div class="avatar agent-avatar" aria-hidden="true">AI</div>
    <div class="message-body">
      <div class="message-meta">AI 音乐 Agent · 正在处理</div>
      <div class="message-bubble"><div class="typing-dots"><i></i><i></i><i></i></div></div>
    </div>`;
  elements.conversation.appendChild(article);
  scrollConversation();
  return article;
}

function addAgentResponse(payload) {
  const article = document.createElement("article");
  article.className = `message agent-message ${payload.status === "ok" ? "" : "message-error"}`;
  const body = document.createElement("div");
  body.className = "message-body";
  const meta = document.createElement("div");
  meta.className = "message-meta";
  const role = payload.demo?.mode === "tool" ? "工具执行 · 未调用模型" : "Agent 推理 · 内部 Function Call";
  meta.textContent = `AI 音乐 Agent · ${role}`;
  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  const message = document.createElement("p");
  message.textContent = payload.message || "已完成处理";
  bubble.appendChild(message);

  if (payload.song) {
    const song = document.createElement("div");
    song.className = "response-song";
    song.innerHTML = `<div class="response-song-icon">♪</div><div><strong></strong><small></small></div>`;
    song.querySelector("strong").textContent = payload.song.title;
    song.querySelector("small").textContent = [payload.song.type, payload.song.language, payload.song.vocal_gender].filter(Boolean).join(" · ");
    bubble.appendChild(song);
  }

  const details = document.createElement("details");
  details.className = "intent-details";
  const summary = document.createElement("summary");
  summary.textContent = "查看最终执行的结构化意图";
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify(payload.resolved_intent || {}, null, 2);
  details.append(summary, pre);
  bubble.appendChild(details);
  body.append(meta, bubble);

  const avatar = document.createElement("div");
  avatar.className = "avatar agent-avatar";
  avatar.setAttribute("aria-hidden", "true");
  avatar.textContent = "AI";
  article.append(avatar, body);
  elements.conversation.appendChild(article);
  scrollConversation();
}

function addErrorMessage(message) {
  addAgentResponse({ status: "error", message, resolved_intent: {}, demo: { mode: state.mode } });
}

function scrollConversation() {
  requestAnimationFrame(() => {
    elements.conversation.scrollTop = elements.conversation.scrollHeight;
  });
}

function parseToolIntent(raw) {
  let intent;
  try {
    intent = JSON.parse(raw);
  } catch (error) {
    throw new Error(`工具模式参数不是有效 JSON：${error.message}`);
  }
  if (!intent || Array.isArray(intent) || typeof intent !== "object") {
    throw new Error("工具模式参数必须是 JSON 对象");
  }
  if (typeof intent.operation !== "string" || !intent.operation) {
    throw new Error("工具模式参数必须包含 operation");
  }
  return intent;
}

function validateBeforeSend(raw) {
  if (!elements.agentKey.value.trim()) throw new Error("请先填写 Agent API Key");
  if (state.mode === "tool") {
    parseToolIntent(raw);
    return;
  }
  const config = state.agentConfiguration;
  if (!config.useServerDefault) {
    if (!config.baseUrl || !config.model) throw new Error("请填写模型 Base URL 和 Endpoint ID / Model");
    if (!/^https:\/\//i.test(config.baseUrl)) throw new Error("模型 Base URL 必须使用 HTTPS");
    if (config.timeout < 1 || config.timeout > 60) throw new Error("模型超时时间必须介于 1 和 60 秒之间");
  }
}

function buildRequest(raw) {
  const session = state.sessions[state.mode];
  if (state.mode === "tool") {
    const body = { mode: "tool", intent: parseToolIntent(raw) };
    if (session) body.session_id = session;
    return body;
  }
  const config = state.agentConfiguration;
  const body = { mode: "agent", query: raw, use_server_default: config.useServerDefault };
  if (session) body.session_id = session;
  if (!config.useServerDefault) {
    body.model_config = {
      base_url: config.baseUrl,
      model: config.model,
      api_key: config.apiKey,
      timeout_seconds: config.timeout,
    };
  }
  return body;
}

async function sendQuery(raw) {
  if (state.busy || !raw.trim()) return;
  if (state.mode === "agent") saveAgentConfiguration();
  try { validateBeforeSend(raw); } catch (error) { showToast(error.message); return; }

  interruptPlayback();
  if (state.controller) state.controller.abort();
  state.controller = new AbortController();
  state.busy = true;
  elements.sendButton.disabled = true;
  addUserMessage(raw.trim());
  const typing = addTypingMessage();

  try {
    const response = await fetch("/v1/demo/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${elements.agentKey.value.trim()}`,
      },
      body: JSON.stringify(buildRequest(raw.trim())),
      signal: state.controller.signal,
    });
    const payload = await response.json().catch(() => ({}));
    typing.remove();
    if (!response.ok) throw new Error(payload.error?.message || `请求失败（HTTP ${response.status}）`);
    if (payload.session_id) {
      state.sessions[state.mode] = payload.session_id;
      refreshSessionLabel();
    }
    addAgentResponse(payload);
    if (payload.action === "play_music" && payload.song?.audio_url) {
      loadSong(payload.song);
      try { await elements.audio.play(); } catch (_) { showToast("浏览器阻止了自动播放，请点击播放器的“播放”按钮"); }
    }
  } catch (error) {
    typing.remove();
    if (error.name !== "AbortError") addErrorMessage(error.message || "请求失败");
  } finally {
    state.busy = false;
    elements.sendButton.disabled = false;
    state.controller = null;
  }
}

function loadSong(song) {
  elements.audio.src = song.audio_url;
  elements.trackTitle.textContent = song.title || "未知歌曲";
  elements.trackMeta.textContent = [song.artist, song.type, song.language, song.vocal_gender].filter(Boolean).join(" · ");
  elements.playerCard.hidden = false;
  elements.playToggle.textContent = "播放";
  elements.progress.value = "0";
  elements.elapsed.textContent = "0:00";
  elements.duration.textContent = formatTime(song.duration_seconds || 0);
}

function interruptPlayback() {
  elements.audio.pause();
  elements.playToggle.textContent = "播放";
}

function formatTime(value) {
  if (!Number.isFinite(Number(value))) return "0:00";
  const seconds = Math.max(0, Math.floor(Number(value)));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function showToast(message) {
  window.clearTimeout(state.toastTimer);
  elements.toast.textContent = message;
  elements.toast.hidden = false;
  state.toastTimer = window.setTimeout(() => { elements.toast.hidden = true; }, 3600);
}

async function checkHealth() {
  try {
    const response = await fetch("/health", { cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) throw new Error();
    elements.serviceState.classList.add("ready");
    elements.serviceStateText.textContent = `服务正常 · ${payload.songs} 首记录`;
  } catch (_) {
    elements.serviceState.classList.add("error");
    elements.serviceStateText.textContent = "服务连接失败";
  }
}

async function loadFunctionTool() {
  try {
    const response = await fetch("/demo/function-tool.json", { cache: "no-store" });
    const tool = await response.json();
    if (!response.ok || tool?.type !== "function" || !tool?.function?.name) throw new Error();
    elements.functionToolName.textContent = tool.function.name;
    elements.functionToolSchema.textContent = JSON.stringify(tool, null, 2);
  } catch (_) {
    elements.functionToolSchema.textContent = "FC 定义读取失败，请检查 Agent 服务版本。";
  }
}

const coreAdmissionFields = [
  ["title", "歌名", "text", "必须确认；默认从文件名生成", true],
  ["type", "主类型", "text", "必须确认；例如民谣、欢乐、伤感、儿歌", true],
  ["language", "语种", "language", "必须确认；直接选择曲库中文标准值", true],
  ["vocal_gender", "演唱类型", "vocal_gender", "必须确认；男声、女声、童声或纯音乐等", true],
];

const optionalAdmissionFields = [
  ["genres", "曲风", "array", "对应 FC genres，多个值用逗号分隔"],
  ["moods", "情绪", "array", "对应 FC moods，多个值用逗号分隔"],
  ["scenes", "场景", "array", "对应 FC scenes，多个值用逗号分隔"],
  ["tempo", "速度", "text", "对应 FC tempos，例如舒缓、中速、明快"],
  ["vocal_style", "人声风格", "text", "对应 FC vocal_styles"],
  ["artist", "演唱者 / AI 虚拟歌手", "text", "可选；未填写时记为 AI虚拟歌手"],
  ["region", "地区", "text", "对应 FC regions"],
  ["topics", "主题", "array", "对应 FC topics"],
  ["lyric_keywords", "歌词关键词", "array", "对应 FC lyric_keywords；必须有歌词原文佐证"],
  ["energy", "能量 0-100", "number", "数值过滤字段"],
  ["valence", "情感效价 0-100", "number", "数值过滤字段"],
  ["description", "内容描述", "textarea", "可由模型生成候选"],
  ["prompt_summary", "生成风格摘要", "textarea", "可由模型生成候选"],
  ["lyrics", "歌词原文", "textarea", "用于语种、主题和歌词关键词识别"],
  ["creator", "AI 创作项目 / 上传者", "text", "可选；未填写时使用默认项目名"],
  ["generation_engine", "生成引擎", "text", "可选溯源信息，例如 Suno；不知道可留空"],
  ["source_provider", "来源平台", "text", "可选溯源信息；不知道可留空"],
];

const systemAdmissionFields = [
  ["id", "歌曲 ID", "text", "系统自动生成；如有业务编码可修改"],
  ["duration_seconds", "时长（秒）", "number", "系统从音频自动读取"],
  ["release_year", "年份", "number", "系统默认当前年份，用于年代筛选"],
];

const statusLabels = {
  queued: "等待分析",
  analyzing: "分析中",
  review_required: "待人工审核",
  validated: "校验通过",
  admitted: "已正式入库",
};

function switchView(view) {
  if (!['chat', 'admission'].includes(view)) return;
  state.view = view;
  elements.viewButtons.forEach((button) => button.classList.toggle('active', button.dataset.view === view));
  elements.chatWorkspace.hidden = view !== 'chat';
  elements.admissionWorkspace.hidden = view !== 'admission';
  if (view === 'admission') interruptPlayback();
}

function syncAgentKeys(source, target) {
  target.value = source.value;
}

function setAdmissionBusy(busy) {
  state.admission.busy = busy;
  elements.uploadBatch.disabled = busy;
  elements.validateBatch.disabled = busy;
  elements.confirmBatch.disabled = busy;
}

function renderUploadFiles() {
  const files = state.admission.files;
  elements.uploadFileList.replaceChildren();
  if (!files.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-upload-copy';
    empty.textContent = '尚未选择文件';
    elements.uploadFileList.appendChild(empty);
    return;
  }
  files.forEach((file, index) => {
    const row = document.createElement('div');
    row.className = 'upload-file-row';
    row.innerHTML = `
      <div><strong></strong><small></small></div>
      <label>可选歌词（提高语种、主题识别准确性）
        <textarea rows="2" data-upload-lyrics="${index}" placeholder="粘贴这首歌的歌词；没有可留空"></textarea>
      </label>`;
    row.querySelector('strong').textContent = file.name;
    row.querySelector('small').textContent = formatBytes(file.size);
    elements.uploadFileList.appendChild(row);
  });
}

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function customAdmissionModelConfig() {
  saveAgentConfiguration();
  const config = state.agentConfiguration;
  if (!config.baseUrl || !config.model) throw new Error('请先在对话测试的 Agent 模式填写自定义模型地址和 Model');
  return {
    base_url: config.baseUrl,
    model: config.model,
    api_key: config.apiKey,
    timeout_seconds: config.timeout,
  };
}

async function uploadAdmissionBatch() {
  if (state.admission.busy) return;
  const key = elements.admissionAgentKey.value.trim();
  if (!key) return showToast('请填写 Agent API Key');
  const files = state.admission.files;
  if (!files.length) return showToast('请至少选择一个音频文件');
  if (files.length > 20) return showToast('单批最多上传 20 首歌曲');
  if (files.some((file) => file.size > 64 * 1024 * 1024)) return showToast('单个音频不能超过 64 MB');
  const creator = elements.uploadCreator.value.trim();
  const engine = elements.uploadEngine.value.trim();
  const provider = elements.uploadProvider.value.trim();
  const initialMetadata = files.map((_, index) => {
    const lyrics = elements.uploadFileList.querySelector(`[data-upload-lyrics="${index}"]`)?.value.trim() || '';
    const metadata = { creator, generation_engine: engine, source_provider: provider };
    if (lyrics) metadata.lyrics = lyrics;
    return metadata;
  });
  const options = {
    initial_metadata: initialMetadata,
    use_ai: elements.admissionUseAi.checked,
    use_server_default: elements.admissionServerModel.checked,
  };
  try {
    if (options.use_ai && !options.use_server_default) options.model_config = customAdmissionModelConfig();
  } catch (error) {
    showToast(error.message);
    return;
  }
  const form = new FormData();
  files.forEach((file) => form.append('files', file, file.name));
  form.append('options', JSON.stringify(options));
  setAdmissionBusy(true);
  elements.uploadBatch.textContent = '正在上传…';
  try {
    const batch = await admissionFetch('/v1/admissions/batches', {
      method: 'POST',
      headers: { Authorization: `Bearer ${key}` },
      body: form,
    });
    state.admission.batch = batch;
    state.admission.selectedTrackId = batch.tracks[0]?.track_id || '';
    renderAdmissionBatch();
    startAdmissionPolling();
    showToast(`已创建批次，共 ${batch.tracks.length} 首；正在串行分析`);
  } catch (error) {
    showToast(error.message);
  } finally {
    setAdmissionBusy(false);
    elements.uploadBatch.textContent = '上传并开始分析';
  }
}

async function admissionFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (!headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${elements.admissionAgentKey.value.trim()}`);
  }
  const response = await fetch(path, { ...options, headers });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error?.message || `请求失败（HTTP ${response.status}）`);
  return payload;
}

function startAdmissionPolling() {
  window.clearTimeout(state.admission.pollTimer);
  const batch = state.admission.batch;
  if (!batch || !['queued', 'analyzing'].includes(batch.status)) return;
  state.admission.pollTimer = window.setTimeout(async () => {
    try {
      state.admission.batch = await admissionFetch(`/v1/admissions/batches/${batch.batch_id}`);
      renderAdmissionBatch();
      startAdmissionPolling();
    } catch (error) {
      showToast(error.message);
    }
  }, 1400);
}

function renderAdmissionBatch() {
  const batch = state.admission.batch;
  if (!batch) return;
  elements.admissionEmpty.hidden = true;
  elements.admissionReviewContent.hidden = false;
  elements.batchStatus.textContent = statusLabels[batch.status] || batch.status;
  elements.batchStatus.dataset.status = batch.status;
  elements.admissionBatchCopy.textContent = `${batch.batch_id} · ${batch.tracks.length} 首 · AI 语义补充${batch.use_ai ? '已开启' : '已关闭'}`;
  if (!batch.tracks.some((track) => track.track_id === state.admission.selectedTrackId)) {
    state.admission.selectedTrackId = batch.tracks[0]?.track_id || '';
  }
  elements.trackTabs.replaceChildren();
  batch.tracks.forEach((track, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `track-tab ${track.track_id === state.admission.selectedTrackId ? 'active' : ''}`;
    button.innerHTML = `<span>${String(index + 1).padStart(2, '0')}</span><div><strong></strong><small></small></div>`;
    button.querySelector('strong').textContent = track.candidate?.title || track.filename;
    button.querySelector('small').textContent = statusLabels[track.status] || track.status;
    button.addEventListener('click', () => {
      state.admission.selectedTrackId = track.track_id;
      renderAdmissionBatch();
    });
    elements.trackTabs.appendChild(button);
  });
  renderTrackReview(batch.tracks.find((track) => track.track_id === state.admission.selectedTrackId));
}

function renderTrackReview(track) {
  elements.trackReview.replaceChildren();
  if (!track) return;
  const heading = document.createElement('div');
  heading.className = 'track-review-heading';
  heading.innerHTML = `<div><span>上传文件</span><strong></strong><small></small></div><button type="button" id="save-track">保存当前修改</button>`;
  heading.querySelector('strong').textContent = track.filename;
  heading.querySelector('small').textContent = `${formatBytes(track.size_bytes)} · SHA256 ${track.sha256.slice(0, 12)}…`;
  elements.trackReview.appendChild(heading);

  if (track.warnings?.length) {
    const warning = document.createElement('div');
    warning.className = 'analysis-warning';
    warning.textContent = track.warnings.join('；');
    elements.trackReview.appendChild(warning);
  }
  const validation = document.createElement('div');
  validation.className = `validation-summary ${track.validation?.valid ? 'valid' : ''}`;
  validation.innerHTML = `<strong>${track.validation?.valid ? '元数据校验通过' : '尚未通过校验'}</strong><p></p>`;
  validation.querySelector('p').textContent = [
    ...(track.validation?.errors || []), ...(track.validation?.warnings || []),
  ].join('；') || '保存修改后点击“校验全部”';
  elements.trackReview.appendChild(validation);

  const mappingNotice = document.createElement('div');
  mappingNotice.className = 'canonical-notice';
  mappingNotice.innerHTML = '<strong>页面统一使用中文标准标签</strong><span>分析器返回的 pop、sad、male、English 等英文候选会自动转换为流行、伤感、男声、英语，无需手工逐项对应。</span>';
  elements.trackReview.appendChild(mappingNotice);

  appendMetadataSection(elements.trackReview, track, '需要确认', '只需确认这 4 项；模型候选不准确时再修改', coreAdmissionFields);

  const optionalDetails = document.createElement('details');
  optionalDetails.className = 'metadata-details';
  optionalDetails.innerHTML = '<summary><strong>可选检索标签</strong><span>用于更精准推荐，缺失不影响入库</span></summary>';
  appendMetadataGrid(optionalDetails, track, optionalAdmissionFields);
  elements.trackReview.appendChild(optionalDetails);

  const systemDetails = document.createElement('details');
  systemDetails.className = 'metadata-details';
  systemDetails.innerHTML = '<summary><strong>系统与溯源字段</strong><span>系统已生成，一般无需修改</span></summary>';
  appendMetadataGrid(systemDetails, track, systemAdmissionFields);
  elements.trackReview.appendChild(systemDetails);

  if (track.analysis) {
    const details = document.createElement('details');
    details.className = 'analysis-details';
    details.innerHTML = '<summary>仅供排查：查看分析器原始英文结果（无需填写或手工对应）</summary><pre></pre>';
    details.querySelector('pre').textContent = JSON.stringify(track.analysis, null, 2);
    elements.trackReview.appendChild(details);
  }
  const saveButton = elements.trackReview.querySelector('#save-track');
  saveButton.disabled = track.status === 'admitted' || ['queued', 'analyzing'].includes(track.status);
  saveButton.addEventListener('click', saveCurrentTrack);
}

function appendMetadataSection(parent, track, title, copy, fields) {
  const sectionTitle = document.createElement('div');
  sectionTitle.className = 'editor-section-title';
  sectionTitle.innerHTML = '<strong></strong><span></span>';
  sectionTitle.querySelector('strong').textContent = title;
  sectionTitle.querySelector('span').textContent = copy;
  parent.appendChild(sectionTitle);
  appendMetadataGrid(parent, track, fields);
}

function appendMetadataGrid(parent, track, fields) {
  const grid = document.createElement('div');
  grid.className = 'metadata-grid';
  fields.forEach(([field, label, type, help, required = false]) => {
    const wrapper = document.createElement('label');
    wrapper.className = `metadata-field ${type === 'textarea' ? 'wide' : ''} ${required ? 'required' : ''}`;
    const evidence = track.field_evidence?.[field];
    const source = evidenceSourceLabel(evidence);
    wrapper.innerHTML = `<span>${label}<i></i></span><small>${help}</small>`;
    wrapper.querySelector('i').textContent = source;
    let input;
    if (type === 'textarea') {
      input = document.createElement('textarea');
      input.rows = field === 'lyrics' ? 5 : 3;
    } else if (type === 'language' || type === 'vocal_gender') {
      input = document.createElement('select');
      const values = type === 'language'
        ? ['', '普通话', '粤语', '闽南语', '客家语', '中文方言', '英语']
        : ['', '男声', '女声', '中性声', '男女对唱', '多人合唱', '童声', '纯音乐'];
      values.forEach((optionValue) => {
        const option = document.createElement('option');
        option.value = optionValue;
        option.textContent = optionValue || '请选择';
        input.appendChild(option);
      });
    } else {
      input = document.createElement('input');
      input.type = type === 'number' ? 'number' : 'text';
    }
    input.dataset.metadataField = field;
    input.dataset.metadataType = type;
    const value = track.candidate?.[field];
    input.value = Array.isArray(value) ? value.join('，') : (value ?? '');
    input.disabled = track.status === 'admitted';
    wrapper.appendChild(input);
    grid.appendChild(wrapper);
  });
  parent.appendChild(grid);
}

function evidenceSourceLabel(evidence) {
  if (!evidence) return '待填写';
  const names = {
    system: '系统', filename: '文件名候选', pending_analysis: '待分析',
    user_upload: '上传者提供', user_review: '用户已修改', essentia: 'Essentia',
    essentia_bpm: 'Essentia BPM', essentia_mapping: 'Essentia 映射',
    derived_from_mood: '情绪派生', derived_from_genre: '曲风派生', text_model: '模型候选',
  };
  const confidence = Number.isFinite(Number(evidence.confidence))
    ? ` ${(Number(evidence.confidence) * 100).toFixed(0)}%` : '';
  return `${names[evidence.source] || evidence.source}${confidence}${evidence.needs_review ? ' · 待复核' : ''}`;
}

function metadataFromEditor() {
  const metadata = {};
  elements.trackReview.querySelectorAll('[data-metadata-field]').forEach((input) => {
    const field = input.dataset.metadataField;
    const type = input.dataset.metadataType;
    if (type === 'array') {
      metadata[field] = input.value.split(/[,，]/).map((item) => item.trim()).filter(Boolean);
    } else if (type === 'number') {
      metadata[field] = Number(input.value);
    } else {
      metadata[field] = input.value.trim();
    }
  });
  return metadata;
}

async function saveCurrentTrack(silent = false) {
  const batch = state.admission.batch;
  const trackId = state.admission.selectedTrackId;
  if (!batch || !trackId) return;
  const metadata = metadataFromEditor();
  setAdmissionBusy(true);
  try {
    const track = await admissionFetch(`/v1/admissions/batches/${batch.batch_id}/tracks/${trackId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ metadata }),
    });
    const index = batch.tracks.findIndex((item) => item.track_id === trackId);
    batch.tracks[index] = track;
    renderAdmissionBatch();
    if (!silent) showToast('当前歌曲元数据已保存');
  } catch (error) {
    if (!silent) showToast(error.message);
    throw error;
  } finally {
    setAdmissionBusy(false);
  }
}

async function validateAdmissionBatch() {
  if (!state.admission.batch || state.admission.busy) return;
  try {
    await saveCurrentTrack(true);
    setAdmissionBusy(true);
    state.admission.batch = await admissionFetch(`/v1/admissions/batches/${state.admission.batch.batch_id}/validate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    renderAdmissionBatch();
    const invalid = state.admission.batch.tracks.filter((track) => !track.validation?.valid).length;
    showToast(invalid ? `${invalid} 首仍有必填字段错误，请逐首修改` : '全部歌曲元数据校验通过');
  } catch (error) {
    showToast(error.message);
  } finally {
    setAdmissionBusy(false);
  }
}

async function confirmAdmissionBatch() {
  if (!state.admission.batch || state.admission.busy) return;
  if (!elements.confirmAiOriginal.checked || !elements.confirmMetadata.checked || !elements.confirmRights.checked) {
    return showToast('请完成三项人工确认后再正式入库');
  }
  try {
    await saveCurrentTrack(true);
    setAdmissionBusy(true);
    state.admission.batch = await admissionFetch(`/v1/admissions/batches/${state.admission.batch.batch_id}/confirm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        confirmation: {
          ai_original: true,
          metadata_reviewed: true,
          rights_confirmed: true,
          usage_scope: elements.confirmScope.value,
        },
      }),
    });
    renderAdmissionBatch();
    checkHealth();
    showToast('所选歌曲已正式写入曲库，可以立即通过 Agent 推荐');
  } catch (error) {
    showToast(error.message);
  } finally {
    setAdmissionBusy(false);
  }
}

elements.modeButtons.forEach((button) => button.addEventListener("click", () => switchMode(button.dataset.mode)));
elements.viewButtons.forEach((button) => button.addEventListener('click', () => switchView(button.dataset.view)));
elements.agentKey.addEventListener('input', () => syncAgentKeys(elements.agentKey, elements.admissionAgentKey));
elements.admissionAgentKey.addEventListener('input', () => syncAgentKeys(elements.admissionAgentKey, elements.agentKey));
elements.musicFiles.addEventListener('change', () => {
  state.admission.files = [...elements.musicFiles.files];
  renderUploadFiles();
});
['dragenter', 'dragover'].forEach((name) => elements.uploadDropzone.addEventListener(name, (event) => {
  event.preventDefault();
  elements.uploadDropzone.classList.add('dragging');
}));
['dragleave', 'drop'].forEach((name) => elements.uploadDropzone.addEventListener(name, (event) => {
  event.preventDefault();
  elements.uploadDropzone.classList.remove('dragging');
  if (name === 'drop' && event.dataTransfer?.files?.length) {
    state.admission.files = [...event.dataTransfer.files];
    renderUploadFiles();
  }
}));
elements.uploadBatch.addEventListener('click', uploadAdmissionBatch);
elements.validateBatch.addEventListener('click', validateAdmissionBatch);
elements.confirmBatch.addEventListener('click', confirmAdmissionBatch);
elements.useServerDefault.addEventListener("change", () => { saveAgentConfiguration(); updateCustomFields(); });
elements.provider.addEventListener("change", () => {
  if (elements.provider.value === "volcengine") elements.modelBaseUrl.value = "https://ark.cn-beijing.volces.com/api/v3";
  else if (elements.modelBaseUrl.value.includes("volces.com")) elements.modelBaseUrl.value = "";
  saveAgentConfiguration();
});
document.querySelectorAll("[data-reveal]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.querySelector(`#${button.dataset.reveal}`);
    const reveal = input.type === "password";
    input.type = reveal ? "text" : "password";
    button.textContent = reveal ? "隐藏" : "显示";
  });
});
document.querySelectorAll("[data-prompt]").forEach((button) => {
  button.addEventListener("click", () => {
    elements.queryInput.value = state.mode === "agent" ? button.dataset.prompt : JSON.stringify(JSON.parse(button.dataset.tool), null, 2);
    elements.queryInput.focus();
  });
});
elements.composer.addEventListener("submit", (event) => {
  event.preventDefault();
  const query = elements.queryInput.value;
  if (!query.trim()) return;
  if (state.mode === "agent") elements.queryInput.value = "";
  sendQuery(query);
});
elements.queryInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && state.mode === "agent") {
    event.preventDefault();
    elements.composer.requestSubmit();
  }
});
elements.queryInput.addEventListener("input", () => {
  elements.queryInput.style.height = "auto";
  elements.queryInput.style.height = `${Math.min(elements.queryInput.scrollHeight, 120)}px`;
});
elements.newSession.addEventListener("click", () => {
  if (state.controller) state.controller.abort();
  interruptPlayback();
  elements.audio.removeAttribute("src");
  elements.playerCard.hidden = true;
  state.sessions[state.mode] = "";
  refreshSessionLabel();
  addSystemDivider("已开始新的播放会话");
});
elements.playToggle.addEventListener("click", async () => {
  if (!elements.audio.src) return;
  if (elements.audio.paused) {
    try { await elements.audio.play(); } catch (_) { showToast("音频暂时无法播放，请检查签名 URL 是否过期"); }
  } else elements.audio.pause();
});
elements.audio.addEventListener("play", () => { elements.playToggle.textContent = "暂停"; });
elements.audio.addEventListener("pause", () => { elements.playToggle.textContent = "播放"; });
elements.audio.addEventListener("loadedmetadata", () => { elements.duration.textContent = formatTime(elements.audio.duration); });
elements.audio.addEventListener("timeupdate", () => {
  elements.elapsed.textContent = formatTime(elements.audio.currentTime);
  if (Number.isFinite(elements.audio.duration) && elements.audio.duration > 0) {
    elements.progress.value = String(Math.floor((elements.audio.currentTime / elements.audio.duration) * 1000));
  }
});
elements.progress.addEventListener("input", () => {
  if (Number.isFinite(elements.audio.duration)) elements.audio.currentTime = (Number(elements.progress.value) / 1000) * elements.audio.duration;
});
elements.audio.addEventListener("error", () => {
  if (elements.audio.src) showToast("音频加载失败或播放地址已过期，请重新点歌");
});

loadAgentConfiguration();
refreshSessionLabel();
renderUploadFiles();
checkHealth();
loadFunctionTool();
