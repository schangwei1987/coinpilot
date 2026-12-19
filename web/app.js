(function () {
  "use strict";

  const state = {
    user: null,
    csrf: null,
    view: "devices",
    catalog: null,
    devices: [],
    pendingDevices: [],
    agents: [],
    deviceWizard: null,
    pairResult: null,
    deviceAddressEdit: null,
    deviceNameEdit: null,
    showArchivedDevices: false,
    runsCursor: null,
    runsLoadingMore: false,
    users: [],
    userPasswordEdit: null,
    systemInfo: null,
    systemError: "",
    jobAttachments: [],
    attachmentsAttemptId: null,
    jobs: [],
    runFilter: "all",
    prefDevice: "",
    selectedTaskKey: "",
    formKey: null,
    selectedJobId: null,
    currentJob: null,
    logAttemptId: null,
    logCursor: 0,
    logEntries: [],
    logGaps: [],
    resolveNote: "",
    actionsKey: "",
    polling: false,
    online: true,
    plansTab: "templates",
    templates: [],
    groups: [],
    schedules: [],
    templateEditor: null,
    templateSubmitId: null,
    templateSubmitKey: null,
    groupEditor: null,
    scheduleEditor: null,
    schedulePreviewTimes: [],
    occurrencesScheduleId: null,
    scheduleOccurrences: null,
    screenDeviceId: null,
    screenUrl: null,
    screenCapturedAt: null,
    screenCached: false,
    screenError: "",
    screenLoading: false,
    screenLastFetch: 0,
    screenLive: false,
    screenLiveAbort: null,
    screenLiveStatus: "",
    screenLiveFallback: "",
    buildId: "",
    updateAvailable: null,
    updateTimer: null,
    fullscreenPending: false,
    statsDay: null,
    statsData: null,
    statsIncome: null,
    statsSelected: null,
    statsRecords: [],
    statsLastFetch: 0,
    incomeCollecting: false,
  };

  let liveDecoder = null;
  let liveGeneration = 0;
  let devicesRenderKey = "";
  let runsRenderKey = "";
  let pendingRenderKey = "";

  const $ = (id) => document.getElementById(id);

  // 用户正在主区域输入/选择时不要整块重写 DOM，否则输入框会立刻失去焦点。
  function isEditingMain() {
    const active = document.activeElement;
    if (!active) return false;
    const main = $("main");
    if (!main || !main.contains(active)) return false;
    if (active.isContentEditable) return true;
    return ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName);
  }

  function devicesDataKey() {
    return JSON.stringify([state.devices, state.pendingDevices]);
  }

  function canAutoRenderDevices() {
    return state.view === "devices" && !isEditingMain() &&
      !state.screenLive && !document.fullscreenElement &&
      !state.fullscreenPending;
  }

  function pageBuildId() {
    const meta = document.querySelector('meta[name="coinpilot-build"]');
    return meta ? (meta.getAttribute("content") || "") : "";
  }

  function handleServerBuild(build) {
    if (!build) return;
    if (!state.buildId) {
      state.buildId = build;
      return;
    }
    if (build !== state.buildId) {
      state.updateAvailable = build;
      const banner = $("update-banner");
      if (banner) banner.classList.remove("hidden");
      scheduleUpdateReload();
    }
  }

  function isIdleForUpdate() {
    const active = document.activeElement;
    if (active && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)) {
      return false;
    }
    if (state.templateEditor || state.groupEditor || state.scheduleEditor) {
      return false;
    }
    if (state.screenLive) return false;
    return true;
  }

  function scheduleUpdateReload() {
    if (state.updateTimer) return;
    state.updateTimer = setInterval(() => {
      if (!state.updateAvailable) return;
      if (!document.hidden && isIdleForUpdate()) {
        saveUiState();
        location.reload();
      }
    }, 2000);
  }

  function saveUiState() {
    try {
      sessionStorage.setItem("coinpilot.ui", JSON.stringify({
        view: state.view,
        selectedJobId: state.selectedJobId,
        runFilter: state.runFilter,
        plansTab: state.plansTab,
        selectedTaskKey: state.selectedTaskKey,
        prefDevice: state.prefDevice,
        statsSelected: state.statsSelected,
      }));
    } catch (e) {}
  }

  function loadUiState() {
    try {
      const raw = sessionStorage.getItem("coinpilot.ui");
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }

  function clearUiState() {
    try { sessionStorage.removeItem("coinpilot.ui"); } catch (e) {}
  }

  function applySidebarCollapsed(collapsed) {
    const app = $("app-view");
    if (app) app.classList.toggle("side-collapsed", Boolean(collapsed));
    const button = $("sidebar-toggle");
    if (button) {
      const label = collapsed ? "展开侧边栏" : "收起侧边栏";
      button.setAttribute("aria-label", label);
      button.title = label;
    }
  }

  function loadSidebarCollapsed() {
    try {
      return localStorage.getItem("coinpilot.sidebarCollapsed") === "1";
    } catch (e) {
      return false;
    }
  }

  const STATUS_LABELS = {
    queued: "排队中", leased: "已分配", running: "运行中",
    succeeded: "成功", failed: "失败", cancelled: "已取消", unknown: "结果未知",
    online: "在线", offline: "离线", unauthorized: "等待授权",
    unreachable: "不可达", identity_conflict: "身份冲突", revoked: "已撤销",
    offered: "已投递", accepted: "已接受", rejected: "已拒绝", expired: "已过期",
  };

  // 步骤结果使用独立映射，避免和作业/设备状态混用。
  const STEP_LABELS = {
    done: "完成", unavailable: "未执行", limit: "达到上限",
    blocked: "卡住", failed: "失败", skipped: "跳过", interrupted: "中断",
  };
  const SYSTEM_BALANCE_SCHEDULE_ID = "system-balance-snapshot";
  const STATS_FAILED_OUTCOMES = ["failed", "blocked", "interrupted", "unknown"];
  const STATS_STATE_LABELS = {
    done: "完成", failed: "失败", invalid: "无效", notrun: "未执行",
  };
  const STATS_OUTCOME_LABELS = {
    done: "完成", failed: "失败", blocked: "卡住", interrupted: "中断",
    unknown: "未知", skipped: "跳过", unavailable: "不可用", limit: "达到上限",
  };

  const SIDE_EFFECT_TIP =
    "该步骤已进入任务执行，可能已在手机完成领取/签到；重跑前请先核对";

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function badge(status) {
    const text = STATUS_LABELS[status] || status || "-";
    return `<span class="badge status-${esc(status || "queued")}">${esc(text)}</span>`;
  }

  function fmtTime(value) {
    if (!value) return "-";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString("zh-CN", { hour12: false });
  }

  function newKey() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return "id-" + Date.now().toString(36) + "-" +
      Math.random().toString(16).slice(2);
  }

  function setOnline(ok) {
    state.online = ok;
    const el = $("connection-state");
    if (!el) return;
    el.textContent = ok ? "已连接" : "连接中断";
    el.classList.toggle("offline", !ok);
  }

  let toastTimer = null;
  function toast(message) {
    const el = $("toast");
    el.textContent = message;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  async function api(path, options) {
    options = options || {};
    const method = options.method || "GET";
    const headers = Object.assign({}, options.headers || {});
    const init = { method, credentials: "same-origin", headers };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    if (method !== "GET" && state.csrf) {
      headers["X-CSRF-Token"] = state.csrf;
    }
    if (options.idempotencyKey) {
      headers["Idempotency-Key"] = options.idempotencyKey;
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (e) {
      setOnline(false);
      const err = new Error("无法连接服务器");
      err.network = true;
      throw err;
    }
    setOnline(true);
    handleServerBuild(response.headers.get("X-Coinpilot-Build") || "");
    let data = null;
    try {
      data = await response.json();
    } catch (e) {
      data = null;
    }
    if (!response.ok) {
      const message = data && data.error && data.error.message
        ? data.error.message : ("请求失败 (" + response.status + ")");
      const err = new Error(message);
      err.status = response.status;
      err.code = data && data.error ? data.error.code : "";
      if (response.status === 401 && path !== "/api/login" &&
          path !== "/api/session") {
        showLogin();
      }
      throw err;
    }
    return data;
  }

  function showLogin() {
    state.user = null;
    state.csrf = null;
    $("app-view").classList.add("hidden");
    $("login-view").classList.remove("hidden");
  }

  function showApp() {
    $("login-view").classList.add("hidden");
    $("app-view").classList.remove("hidden");
    $("current-user").textContent = state.user ? state.user.username : "";
  }

  // ------------------------------------------------------------ 数据刷新
  async function refreshJobs() {
    const data = await api("/api/jobs?limit=300");
    const fresh = data.jobs || [];
    const freshIds = new Set(fresh.map((job) => job.id));
    // 「加载更多」翻出的旧页保留在列表里，轮询只刷新第一页，
    // 避免每秒轮询把已展开的历史作业冲掉。
    const extra = state.jobs.filter((job) => !freshIds.has(job.id));
    state.jobs = fresh.concat(extra);
    state.runsCursor = data.next_cursor || null;
    updatePendingBadge();
    if (isEditingMain()) return;
    if (state.view === "runs" && !state.selectedJobId) {
      const key = JSON.stringify([state.jobs, state.runFilter]);
      if (key !== runsRenderKey) renderRunsList();
    }
    if (state.view === "pending") {
      const pending = state.jobs.filter((job) => job.status === "unknown");
      const key = JSON.stringify(pending);
      if (key !== pendingRenderKey) renderPending();
    }
  }

  async function loadMoreJobs() {
    if (!state.runsCursor || state.runsLoadingMore) return;
    state.runsLoadingMore = true;
    try {
      const params = new URLSearchParams({ limit: "300" });
      params.set("before_created_at", state.runsCursor.created_at);
      params.set("before_id", state.runsCursor.id);
      const data = await api("/api/jobs?" + params.toString());
      const seen = new Set(state.jobs.map((job) => job.id));
      (data.jobs || []).forEach((job) => {
        if (!seen.has(job.id)) {
          seen.add(job.id);
          state.jobs.push(job);
        }
      });
      state.runsCursor = data.next_cursor || null;
      if (state.view === "runs" && !state.selectedJobId) renderRunsList();
    } finally {
      state.runsLoadingMore = false;
    }
  }

  async function refreshDevices(render = true) {
    const query = state.showArchivedDevices ? "?include_archived=1" : "";
    const data = await api("/api/devices" + query);
    state.devices = data.devices || [];
    state.pendingDevices = data.pending_devices || [];
    if (state.view !== "devices" || !render) return;
    if (isEditingMain()) return;
    if (devicesDataKey() === devicesRenderKey) return;
    renderDevices();
  }

  async function refreshAgents() {
    const data = await api("/api/agents");
    state.agents = data.agents || [];
    return state.agents;
  }

  async function refreshUsers() {
    const data = await api("/api/users");
    state.users = data.users || [];
    if (state.view === "users" && !isEditingMain()) renderUsers();
    return state.users;
  }

  const PAIR_LABELS = {
    paired: "配对成功",
    pairing_code_invalid: "配对码错误或不匹配",
    pairing_refused: "连接被拒绝或地址不可达",
    pairing_timeout: "配对超时",
    pairing_failed: "配对失败",
    adb_unavailable: "代理找不到 adb",
  };

  function renderDeviceWizard() {
    const wizard = state.deviceWizard;
    if (!wizard) return "";
    const agentOptions = state.agents.map((agent) => {
      const suffix = agent.status === "online" ? "在线" : "离线";
      const upgrade = agent.compatible === false ? " · 需升级" : "";
      const selected = agent.id === wizard.agentId ? "selected" : "";
      return `<option value="${esc(agent.id)}" ${selected}>${esc(agent.name || agent.id)}（${esc(agent.id)}） · ${suffix}${upgrade}</option>`;
    }).join("");
    const pending = state.pendingDevices.map((item) => `
      <div class="pending-device">
        <div class="device-head">
          <span class="device-name">${esc(item.name ? item.name + " · " + item.address : item.address)}</span>
          ${badge(item.connection_status || "unknown")}
          <span class="muted">代理 ${esc(item.agent_id)}</span>
        </div>
        <div class="muted">${esc(item.error || "等待设备确认")} · 最后确认 ${esc(fmtTime(item.last_seen_at))}</div>
      </div>`).join("");
    let pairNote = "";
    if (state.pairResult) {
      const result = state.pairResult;
      const label = PAIR_LABELS[result.code] || result.code || (result.ok ? "配对成功" : "配对失败");
      pairNote = `<div class="pair-result ${result.ok ? "ok" : "bad"}" role="status">${esc(label)}${result.message ? "：" + esc(result.message) : ""}</div>`;
    }
    return `
      <div class="card device-wizard">
        <div class="device-head">
          <h3>添加设备</h3>
          <span class="muted">选择代理并登记连接地址；需要时先完成无线配对</span>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="refresh-devices">刷新状态</button>
          <button type="button" class="small" data-action="close-device-wizard">关闭</button>
        </div>
        <form id="device-wizard-form" class="form-grid">
          <label class="field">所属代理
            <select name="agent_id" required>
              <option value="">请选择代理</option>
              ${agentOptions}
            </select>
          </label>
          <label class="field">设备名称
            <input name="name" type="text" maxlength="100" value="${esc(wizard.name || "")}" placeholder="例如 手机-1">
          </label>
          <label class="field full">连接地址
            <input name="address" type="text" required value="${esc(wizard.address || "")}" placeholder="192.168.1.10:5555 或 USB 序列号">
            <small>登记后代理会连接并等待手机确认调试授权；地址复用会被身份核对阻止。</small>
          </label>
          <div class="form-actions full">
            <button type="submit" class="primary">登记并连接</button>
          </div>
        </form>
        ${wizard.error ? `<p class="error" role="alert">${esc(wizard.error)}</p>` : ""}
        <details class="pair-box" ${state.pairResult && !state.pairResult.ok ? "open" : ""}>
          <summary>Android 11+ 无线调试配对（可选）</summary>
          <form id="device-pair-form" class="form-grid">
            <label class="field full">配对地址
              <input name="pair_address" type="text" value="${esc(wizard.pairAddress || "")}" placeholder="192.168.1.10">
            </label>
            <label class="field">配对端口
              <input name="pairing_port" type="number" inputmode="numeric" min="1" max="65535" value="${esc(wizard.pairPort || "")}" placeholder="37123" required>
            </label>
            <label class="field">一次性配对码
              <input name="pairing_code" type="text" inputmode="numeric" autocomplete="one-time-code" value="${esc(wizard.pairCode || "")}" required>
            </label>
            <div class="form-actions full">
              <button type="submit" class="small">发起配对</button>
              <span class="muted">配对完成后，在上方填写手机当前调试端口并登记连接。</span>
            </div>
          </form>
          ${pairNote}
        </details>
        <div class="pending-list">
          <h4>待确认设备</h4>
          ${pending || `<div class="muted">暂无待确认设备</div>`}
        </div>
      </div>`;
  }

  async function loadCatalog() {
    if (!state.catalog) state.catalog = await api("/api/catalog");
    return state.catalog;
  }

  function updatePendingBadge() {
    const count = state.jobs.filter((job) => job.status === "unknown").length;
    const el = $("pending-badge");
    el.textContent = String(count);
    el.classList.toggle("hidden", count === 0);
  }

  // ------------------------------------------------------------ 设备
  function deviceMeta(device) {
    const parts = [];
    if (device.address) parts.push(device.address);
    const hardware = [device.model,
      device.android_version ? "Android " + device.android_version : ""]
      .filter(Boolean).join(" · ");
    if (hardware) parts.push(hardware);
    if (device.agent_id) {
      parts.push(device.agent_id + (device.agent_version ? " · " + device.agent_version : ""));
    }
    return parts;
  }

  function renderDevices() {
    const main = $("main");
    const rows = state.devices.map((device) => {
      const connection = device.connection_status || "offline";
      const archived = Boolean(device.archived_at);
      const flags = [];
      if (archived) flags.push(`<span class="badge status-cancelled">已删除</span>`);
      if (device.dispatch_paused) flags.push(`<span class="badge status-paused">已暂停</span>`);
      if (device.blocked_by_job_id) flags.push(`<span class="badge status-unknown">结果未知封锁</span>`);
      if (device.agent_upgrade_required) flags.push(`<span class="badge status-unknown">代理需升级</span>`);
      const active = device.active_job
        ? `<button type="button" class="small" data-action="open-job" data-job-id="${esc(device.active_job.id)}">${badge(device.active_job.status)} ${esc(device.active_job.id.slice(0, 8))}</button>`
        : (device.queued_jobs ? `<span>排队 ${device.queued_jobs}</span>` : `<span>空闲</span>`);

      const editingAddress = state.deviceAddressEdit &&
        state.deviceAddressEdit.deviceId === device.id;
      const renaming = state.deviceNameEdit &&
        state.deviceNameEdit.deviceId === device.id;
      if (editingAddress || renaming) {
        const form = editingAddress ? `
          <form id="device-address-form" class="inline-form" data-device-id="${esc(device.id)}">
            <input name="address" type="text" required value="${esc(state.deviceAddressEdit.address || "")}" placeholder="192.168.1.10:5555">
            <button type="submit" class="primary small">保存地址</button>
            <button type="button" class="small" data-action="cancel-device-address">取消</button>
          </form>` : `
          <form id="device-name-form" class="inline-form" data-device-id="${esc(device.id)}">
            <input name="name" type="text" maxlength="100" value="${esc(state.deviceNameEdit.name || "")}" placeholder="设备显示名（留空恢复上报名）">
            <button type="submit" class="primary small">保存名称</button>
            <button type="button" class="small" data-action="cancel-device-name">取消</button>
          </form>`;
        return `
          <div class="row">
            <div class="row-main">
              <div class="row-title"><span class="row-name">${esc(device.name || device.id)}</span></div>
              <div class="row-sub">${editingAddress ? "修改连接地址" : "重命名设备"}</div>
            </div>
            <div class="row-side">${form}</div>
          </div>`;
      }

      const actions = archived ? `
          <button type="button" class="primary small" data-action="restore-device" data-device-id="${esc(device.id)}">恢复设备</button>` : `
          <button type="button" class="primary small" data-action="submit-device" data-device-id="${esc(device.id)}">提交任务</button>
          <details class="menu">
            <summary aria-label="更多操作" title="更多操作">⋯</summary>
            <div class="menu-pop">
              <button type="button" data-action="view-screen" data-device-id="${esc(device.id)}">查看屏幕</button>
              <button type="button" data-action="toggle-device-pause" data-device-id="${esc(device.id)}" data-paused="${device.dispatch_paused ? "0" : "1"}">${device.dispatch_paused ? "恢复派发" : "暂停派发"}</button>
              <button type="button" data-action="reconnect-device" data-device-id="${esc(device.id)}">重新连接</button>
              <button type="button" data-action="edit-device-address" data-device-id="${esc(device.id)}">修改地址</button>
              <div class="sep"></div>
              <button type="button" class="danger" data-action="delete-device" data-device-id="${esc(device.id)}">删除设备</button>
            </div>
          </details>`;

      const meta = deviceMeta(device);
      const extra = [];
      if (device.archived_at) extra.push("删除于 " + fmtTime(device.archived_at));
      if (device.last_seen_at) extra.push("最后联系 " + fmtTime(device.last_seen_at));
      if (device.blocked_reason) extra.push("封锁：" + device.blocked_reason);
      if (device.paused_reason) extra.push("暂停：" + device.paused_reason);
      return `
        <div class="row">
          <div class="row-main">
            <div class="row-title">
              <button type="button" class="row-name name-button" data-action="edit-device-name" data-device-id="${esc(device.id)}" title="重命名设备">${esc(device.name || device.id)}</button>
              ${badge(connection)}
              ${flags.join(" ")}
              ${device.name && device.name !== device.id ? `<span class="row-sub-inline">${esc(device.id)}</span>` : ""}
            </div>
            <div class="row-sub">
              ${meta.map((item) => `<span>${esc(item)}</span>`).join("<span>·</span>")}
              ${meta.length ? "<span>·</span>" : ""}
              ${active}
              ${extra.map((item) => `<span>· ${esc(item)}</span>`).join("")}
            </div>
            ${connection === "identity_conflict" ? `<div class="row-sub row-sub-warn">当前地址上是另一台设备，已阻止执行。请核对两台设备信息后再修改地址。</div>` : ""}
          </div>
          <div class="row-side">${actions}</div>
        </div>`;
    }).join("");

    const pendingBanner = state.pendingDevices.length && !state.deviceWizard
      ? `<div class="card">
          <div class="device-head"><h3>待确认设备</h3><span class="muted">${state.pendingDevices.length} 台等待授权、配对或连接</span></div>
          ${state.pendingDevices.map((item) => `<div class="pending-device"><span class="device-name">${esc(item.name ? item.name + " · " + item.address : item.address)}</span> ${badge(item.connection_status || "unknown")} <span class="muted">${esc(item.agent_id)} · ${esc(item.error || "")}</span></div>`).join("")}
        </div>`
      : "";
    main.innerHTML = `
      ${renderScreenPanel()}
      <div class="page-head">
        <h2>设备</h2>
        <span class="muted">共 ${state.devices.length} 台</span>
        <label class="field checkbox"><input id="show-archived-devices" type="checkbox" ${state.showArchivedDevices ? "checked" : ""}><span>显示已删除</span></label>
        <span class="spacer"></span>
        <button type="button" class="small primary" data-action="open-device-wizard">添加设备</button>
        <button type="button" class="small" data-action="refresh-view">刷新</button>
      </div>
      ${renderDeviceWizard()}
      ${pendingBanner}
      ${rows ? `<div class="list device-list">${rows}</div>` : `<div class="card empty-state"><b>还没有登记设备</b>在手机上启动代理后，这里会出现待确认设备。</div>`}`;
    devicesRenderKey = devicesDataKey();
  }

  function liveSupported() {
    return typeof window.VideoDecoder === "function" &&
      typeof window.EncodedVideoChunk === "function";
  }

  function base64ToBytes(text) {
    const binary = atob(text || "");
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }

  function updateLiveStatus() {
    const label = $("screen-live-status");
    if (label) label.textContent = state.screenLiveStatus || "";
    const overlay = $("screen-live-overlay");
    if (overlay) {
      overlay.textContent = state.screenLiveStatus || "连接中";
      overlay.classList.toggle("hidden", state.screenLiveStatus === "实时");
    }
  }

  function stopScreenLive(fallbackMessage, rerender, resume) {
    liveGeneration += 1;
    const controller = state.screenLiveAbort;
    state.screenLiveAbort = null;
    if (controller) {
      try { controller.abort(); } catch (e) {}
    }
    if (liveDecoder) {
      try {
        if (liveDecoder.state !== "closed") liveDecoder.close();
      } catch (e) {}
      liveDecoder = null;
    }
    state.screenLive = false;
    state.screenLiveStatus = "";
    if (typeof fallbackMessage === "string") {
      state.screenLiveFallback = fallbackMessage;
    }
    if (rerender !== false && state.view === "devices" && !isEditingMain()) renderDevices();
    if (resume !== false && state.view === "devices" && state.screenDeviceId) {
      state.screenLastFetch = 0;
      fetchScreenshot(state.screenDeviceId);
    }
  }

  function clearScreen() {
    stopScreenLive("", false, false);
    if (state.screenUrl) URL.revokeObjectURL(state.screenUrl);
    state.screenDeviceId = null;
    state.screenUrl = null;
    state.screenCapturedAt = null;
    state.screenCached = false;
    state.screenError = "";
    state.screenLoading = false;
    state.screenLastFetch = 0;
    state.screenLiveFallback = "";
  }

  function openScreen(deviceId) {
    clearScreen();
    state.screenDeviceId = deviceId;
    if (state.view === "devices") renderDevices();
    fetchScreenshot(deviceId);
  }

  function createLiveDecoder(meta, generation, canvas) {
    const context = canvas ? canvas.getContext("2d") : null;
    const decoder = new VideoDecoder({
      output(frame) {
        try {
          if (generation !== liveGeneration || !state.screenLive) return;
          const target = $("screen-live-canvas");
          if (!target || !context) return;
          const width = frame.displayWidth || target.width ||
            Number(meta.width) || 640;
          const height = frame.displayHeight || target.height ||
            Number(meta.height) || 360;
          if (target.width !== width) target.width = width;
          if (target.height !== height) target.height = height;
          context.drawImage(frame, 0, 0, width, height);
          if (state.screenLiveStatus !== "实时") {
            state.screenLiveStatus = "实时";
            updateLiveStatus();
          }
        } finally {
          frame.close();
        }
      },
      error(error) {
        if (generation === liveGeneration && state.screenLive) {
          stopScreenLive("实时画面解码失败，已退回截图模式：" +
            (error && error.message ? error.message : "解码错误"));
        }
      },
    });
    const config = {
      codec: meta.codec || "avc1.42E01E",
      optimizeForLatency: true,
    };
    if (Number(meta.width) > 0) config.codedWidth = Number(meta.width);
    if (Number(meta.height) > 0) config.codedHeight = Number(meta.height);
    try {
      decoder.configure(config);
    } catch (e) {
      try { decoder.close(); } catch (ignored) {}
      return null;
    }
    return decoder;
  }

  async function runLiveStream(deviceId, controller, generation) {
    const response = await fetch(
      "/api/devices/" + encodeURIComponent(deviceId) + "/screen/stream",
      { credentials: "same-origin", cache: "no-store",
        signal: controller.signal });
    if (!response.ok || !response.body) {
      let message = "实时画面启动失败（" + response.status + "）";
      try {
        const data = await response.json();
        if (data && data.error && data.error.message) {
          message = data.error.message;
        }
      } catch (e) {}
      throw new Error(message);
    }
    const reader = response.body.getReader();
    const textDecoder = new TextDecoder();
    let buffer = "";
    let decoder = null;
    let lastPts = 0;
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        if (controller.signal.aborted || generation !== liveGeneration) break;
        buffer += textDecoder.decode(value, { stream: true });
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newline).trim();
          buffer = buffer.slice(newline + 1);
          if (!line) continue;
          let message;
          try { message = JSON.parse(line); } catch (e) { continue; }
          if (message.type === "meta") {
            const canvas = $("screen-live-canvas");
            decoder = createLiveDecoder(message, generation, canvas);
            if (!decoder) {
              throw new Error("当前浏览器不支持该视频格式");
            }
            state.screenLiveStatus = "等待画面";
            updateLiveStatus();
          } else if (message.type === "frame") {
            if (!decoder) continue;
            if (decoder.decodeQueueSize > 4 && !message.keyframe) continue;
            const pts = Number(message.pts) || (lastPts + 33333);
            lastPts = pts;
            decoder.decode(new EncodedVideoChunk({
              type: message.keyframe ? "key" : "delta",
              timestamp: pts,
              data: base64ToBytes(message.data),
            }));
          } else if (message.type === "end") {
            throw new Error(message.error || "实时画面已结束");
          }
        }
      }
      if (!controller.signal.aborted && generation === liveGeneration) {
        throw new Error("实时画面连接中断");
      }
    } finally {
      try { await reader.cancel(); } catch (e) {}
    }
  }

  function startScreenLive() {
    if (!state.screenDeviceId || state.screenLive) return;
    if (!liveSupported()) {
      state.screenLiveFallback =
        "当前浏览器不支持实时视频（WebCodecs），继续使用截图模式。";
      renderDevices();
      return;
    }
    state.screenLive = true;
    state.screenLiveStatus = "连接中";
    state.screenLiveFallback = "";
    const controller = new AbortController();
    state.screenLiveAbort = controller;
    const generation = ++liveGeneration;
    const deviceId = state.screenDeviceId;
    renderDevices();
    runLiveStream(deviceId, controller, generation).catch((error) => {
      if (controller.signal.aborted || generation !== liveGeneration) return;
      const message = error && error.message ? error.message : "启动失败";
      stopScreenLive("实时画面不可用（" + message + "），已退回截图模式。");
    });
  }

  async function fetchScreenshot(deviceId) {
    if (!deviceId || state.screenLoading) return;
    state.screenLoading = true;
    if (canAutoRenderDevices()) renderDevices();
    let response;
    try {
      response = await fetch(
        "/api/devices/" + encodeURIComponent(deviceId) + "/screenshot",
        { credentials: "same-origin", cache: "no-store" });
    } catch (e) {
      if (state.screenDeviceId === deviceId) {
        state.screenError = "无法连接服务器";
        state.screenLoading = false;
        state.screenLastFetch = Date.now();
        if (canAutoRenderDevices()) renderDevices();
      }
      return;
    }
    if (response.status === 401) {
      state.screenLoading = false;
      showLogin();
      return;
    }
    if (!response.ok) {
      let message = "暂时无法获取设备画面（" + response.status + "）";
      try {
        const data = await response.json();
        if (data && data.error && data.error.message) {
          message = data.error.message;
        }
      } catch (e) {}
      if (state.screenDeviceId === deviceId) {
        state.screenError = message;
        state.screenLoading = false;
        state.screenLastFetch = Date.now();
        if (canAutoRenderDevices()) renderDevices();
      }
      return;
    }
    if (state.screenDeviceId !== deviceId) {
      state.screenLoading = false;
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    if (state.screenUrl) URL.revokeObjectURL(state.screenUrl);
    state.screenUrl = url;
    state.screenCapturedAt = response.headers.get("X-Screenshot-Captured-At") || "";
    state.screenCached = response.headers.get("X-Screenshot-Cached") === "1";
    state.screenError = "";
    state.screenLoading = false;
    state.screenLastFetch = Date.now();
    if (canAutoRenderDevices()) renderDevices();
  }

  function renderScreenPanel() {
    if (!state.screenDeviceId) return "";
    const device = state.devices.find((item) => item.id === state.screenDeviceId);
    const name = device ? (device.name || device.id) : state.screenDeviceId;
    const supportsLive = liveSupported();
    const hasImage = Boolean(state.screenUrl);
    let body = "";
    let status = "";
    if (state.screenLive) {
      status = `<span class="muted" id="screen-live-status">${esc(state.screenLiveStatus || "连接中")}</span>`;
      const overlayHidden = state.screenLiveStatus === "实时" ? "hidden" : "";
      body = `<div class="screen-frame" id="screen-frame">
        <canvas id="screen-live-canvas" class="screen-image live-canvas"></canvas>
        <div id="screen-live-overlay" class="screen-placeholder live-overlay ${overlayHidden}">${esc(state.screenLiveStatus || "连接中")}</div>
      </div>`;
    } else {
      if (state.screenUrl) {
        body = `<div class="screen-frame" id="screen-frame">
          <img class="screen-image" src="${state.screenUrl}" alt="设备 ${esc(name)} 的截图">
        </div>`;
      } else if (state.screenLoading) {
        body = `<div class="screen-placeholder">正在获取截图…</div>`;
      } else if (state.screenError) {
        body = `<div class="screen-placeholder error">${esc(state.screenError)}</div>`;
      } else {
        body = `<div class="screen-placeholder">等待截图</div>`;
      }
      if (state.screenUrl) {
        status = state.screenCached
          ? `当前显示上次截图（设备可能离线或取图失败） · ${esc(fmtTime(state.screenCapturedAt))}`
          : `截图时间：${esc(fmtTime(state.screenCapturedAt))}`;
      } else if (state.screenLoading) {
        status = "按需获取中";
      }
    }
    const canFullscreen = state.screenLive || hasImage;
    let note = "";
    if (!state.screenLive) {
      if (!supportsLive) {
        note = `<div class="muted">当前浏览器不支持实时视频（WebCodecs），继续使用截图模式。</div>`;
      } else if (state.screenLiveFallback) {
        note = `<div class="muted">${esc(state.screenLiveFallback)}</div>`;
      }
    }
    const liveButton = state.screenLive
      ? `<button type="button" class="small danger" data-action="stop-live-screen">停止实时</button>`
      : `<button type="button" class="small" data-action="start-live-screen" ${supportsLive ? "" : "disabled"}>开启实时画面</button>`;
    return `
      <div class="card screen-panel">
        <div class="device-head">
          <h3>设备屏幕 · ${esc(name)}</h3>
          ${status}
          <span class="spacer"></span>
          ${liveButton}
          <button type="button" class="small" data-action="refresh-screen" ${(state.screenLoading || state.screenLive) ? "disabled" : ""}>刷新</button>
          <button type="button" class="small" data-action="fullscreen-screen" ${canFullscreen ? "" : "disabled"}>全屏</button>
          <button type="button" class="small" data-action="save-screen" ${(hasImage && !state.screenLive) ? "" : "disabled"}>保存截图</button>
          <button type="button" class="small" data-action="close-screen">关闭</button>
        </div>
        ${body}
        ${note}
      </div>`;
  }

  // ------------------------------------------------------------ 用户
  function renderUsers() {
    const main = $("main");
    if (!main) return;
    const current = state.user ? state.user.username : "";
    const rows = state.users.map((user) => {
      const editing = state.userPasswordEdit === user.username;
      return `
        <div class="row">
          <div class="row-main">
            <div class="row-title">
              <span class="row-name">${esc(user.username)}</span>
              ${user.username === current ? `<span class="badge status-online">当前登录</span>` : ""}
            </div>
            <div class="row-sub">
              <span>${esc(user.active_sessions || 0)} 个活动会话</span>
              <span>·</span>
              <span>创建于 ${esc(fmtTime(user.created_at))}</span>
            </div>
            ${editing ? `
              <form id="user-password-form" class="inline-form row-form" data-username="${esc(user.username)}">
                <input name="password" type="password" required placeholder="新密码" autocomplete="new-password">
                <button type="submit" class="primary small">保存新密码</button>
                <button type="button" class="small" data-action="user-password-cancel">取消</button>
              </form>` : ""}
          </div>
          <div class="row-side">
            <button type="button" class="small" data-action="user-password-open" data-username="${esc(user.username)}">重置密码</button>
            <details class="menu">
              <summary aria-label="更多操作" title="更多操作">⋯</summary>
              <div class="menu-pop">
                <button type="button" class="danger" data-action="user-kick" data-username="${esc(user.username)}">踢下线</button>
              </div>
            </details>
          </div>
        </div>`;
    }).join("");
    main.innerHTML = `
      <div class="page-head">
        <h2>用户</h2>
        <span class="muted">共 ${state.users.length} 个登录用户</span>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="refresh-view">刷新</button>
      </div>
      <form id="user-create-form" class="card">
        <h3>新建登录用户</h3>
        <div class="form-grid">
          <label class="field">用户名
            <input id="user-create-username" name="username" type="text" required maxlength="80" autocomplete="off">
          </label>
          <label class="field">密码
            <input id="user-create-password" name="password" type="password" required autocomplete="new-password">
          </label>
        </div>
        <div class="form-actions">
          <button type="submit" class="primary">创建用户</button>
        </div>
        <p id="user-create-error" class="error" role="alert"></p>
      </form>
      ${rows ? `<div class="list">${rows}</div>` : `<div class="card empty-state"><b>还没有登录用户</b>用上面的表单创建第一个控制台账号。</div>`}`;
  }

  // ------------------------------------------------------------ 系统
  async function loadSystem() {
    try {
      state.systemInfo = await api("/api/system");
      state.systemError = "";
    } catch (e) {
      state.systemError = e.message;
    }
    if (state.view === "system") renderSystem();
  }

  function fmtBytes(value) {
    const n = Number(value || 0);
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
    return (n / 1024 / 1024 / 1024).toFixed(2) + " GB";
  }

  function renderSystem() {
    const main = $("main");
    const info = state.systemInfo;
    if (!info) {
      main.innerHTML = `
        <div class="page-head"><h2>系统</h2><span class="spacer"></span>
          <button type="button" class="small" data-action="system-backup">立即备份</button>
          <button type="button" class="small" data-action="system-refresh">刷新</button></div>
        <div class="card ${state.systemError ? "" : "empty"}">${esc(state.systemError || "加载中…")}</div>`;
      return;
    }
    const version = info.version || {};
    const agents = (info.agents || []).map((agent) => `
      <div class="system-row">
        <div class="device-head">
          <span class="device-name">${esc(agent.name || agent.id)}</span>
          ${badge(agent.status)}
          ${agent.compatible ? "" : `<span class="badge status-unknown">需升级</span>`}
        </div>
        <div class="muted">${esc(agent.id)} · 版本 ${esc(agent.version || "未知")} · 协议 ${esc(agent.protocol_version || "-")} · 最后联系 ${esc(fmtTime(agent.last_seen_at))}</div>
        ${agent.compatible ? "" : `<div class="muted">原因：${esc((agent.upgrade_reasons || []).join("；"))}</div>`}
      </div>`).join("");
    const backups = (info.backups || []).map((item) => `
      <div class="system-row">
        <span class="device-name">${esc(item.name)}</span>
        <span class="muted">${esc(fmtBytes(item.bytes))} · ${esc(fmtTime(item.modified_at))}</span>
      </div>`).join("");
    const migrations = (info.migrations || []).map((item) => `
      <div class="system-row">
        <span>v${esc(item.version)} ${esc(item.name)}</span>
        <span class="muted">${esc(fmtTime(item.applied_at))}</span>
      </div>`).join("");
    const retention = info.retention || {};
    const storage = info.storage || {};
    const logs = storage.logs;
    main.innerHTML = `
      <div class="page-head">
        <h2>系统</h2>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="system-backup">立即备份</button>
        <button type="button" class="small" data-action="system-refresh">刷新</button>
      </div>
      ${state.systemError ? `<div class="card error">${esc(state.systemError)}</div>` : ""}
      <div class="device-grid">
        <section class="card">
          <h3>控制面版本</h3>
          <dl class="kv">
            <dt>程序版本</dt><dd>${esc(version.app_version || "-")}</dd>
            <dt>构建标识</dt><dd>${esc(version.build_id || "-")}</dd>
            <dt>接口版本</dt><dd>${esc(version.api_version || "-")}</dd>
            <dt>代理协议</dt><dd>${esc(version.protocol_version || "-")}</dd>
            <dt>数据库结构</dt><dd>v${esc(version.schema_version || 0)} / 最新 v${esc(version.schema_latest || 0)}</dd>
          </dl>
        </section>
        <section class="card">
          <h3>数据与日志存储</h3>
          <dl class="kv">
            <dt>主数据库</dt><dd>${esc(fmtBytes(storage.database_bytes))}</dd>
            <dt>WAL</dt><dd>${esc(fmtBytes(storage.wal_bytes))}</dd>
            <dt>日志尝试</dt><dd>${logs ? esc(logs.attempts) : "-"}</dd>
            <dt>日志占用</dt><dd>${logs ? esc(fmtBytes(logs.bytes)) : "-"}</dd>
          </dl>
        </section>
      </div>
      <section class="card">
        <h3>日志与事件保留</h3>
        <dl class="kv">
          <dt>日志保留</dt><dd>${retention.log_days != null ? esc(retention.log_days) + " 天" : "-"}</dd>
          <dt>事件保留</dt><dd>${retention.event_days != null ? esc(retention.event_days) + " 天" : "-"}</dd>
          <dt>清理间隔</dt><dd>${retention.interval_seconds != null ? esc(retention.interval_seconds) + " 秒" : "-"}</dd>
        </dl>
        <p class="muted">只清理已终态且超过保留期的日志和附件；排队、运行、结果未知作业不会被清理。</p>
      </section>
      <section class="card">
        <h3>代理连接与版本</h3>
        ${agents || `<div class="muted">还没有代理</div>`}
      </section>
      <section class="card">
        <h3>数据库迁移记录</h3>
        ${migrations || `<div class="muted">暂无记录</div>`}
      </section>
      <section class="card">
        <h3>迁移前备份</h3>
        ${backups || `<div class="muted">暂无备份</div>`}
      </section>`;
  }

  // ------------------------------------------------------------ 任务提交
  function catalogTasks() {
    const list = [];
    if (!state.catalog) return list;
    state.catalog.apps.forEach((app) => {
      app.tasks.forEach((task) => {
        list.push({ app, task, key: app.key + "|" + task.key });
      });
    });
    return list;
  }

  async function renderTasks() {
    const main = $("main");
    try {
      await Promise.all([loadCatalog(), refreshDevices()]);
    } catch (e) {
      main.innerHTML = `<div class="card">加载任务目录失败：${esc(e.message)}</div>`;
      return;
    }
    const tasks = catalogTasks();
    if (!state.selectedTaskKey || !tasks.some((t) => t.key === state.selectedTaskKey)) {
      state.selectedTaskKey = tasks.length ? tasks[0].key : "";
    }
    let options = "";
    state.catalog.apps.forEach((app) => {
      options += `<optgroup label="${esc(app.label)}">`;
      app.tasks.forEach((task) => {
        const key = app.key + "|" + task.key;
        options += `<option value="${esc(key)}" ${key === state.selectedTaskKey ? "selected" : ""}>${esc(task.label)}</option>`;
      });
      options += "</optgroup>";
    });
    let deviceOptions = "";
    state.devices.forEach((device) => {
      const label = (device.name || device.id) + " · " +
        (STATUS_LABELS[device.connection_status] || device.connection_status || "离线") +
        (device.blocked_by_job_id ? " · 需人工处理" : "");
      deviceOptions += `<option value="${esc(device.id)}" ${device.id === state.prefDevice ? "selected" : ""}>${esc(label)}</option>`;
    });
    main.innerHTML = `
      <div class="page-head">
        <h2>任务</h2>
        <span class="muted">表单由任务声明生成</span>
      </div>
      <div class="card">
        <div class="form-grid">
          <label class="field">任务
            <select id="task-select">${options}</select>
          </label>
          <label class="field">目标设备
            <select id="task-device">${deviceOptions || "<option value=''>暂无设备</option>"}</select>
          </label>
        </div>
      </div>
      <div id="task-form-area"></div>`;
    renderTaskForm();
  }

  function renderParamField(param, prefix) {
    const id = prefix + "-" + param.name;
    const label = `${esc(param.label)}${param.unit ? "（" + esc(param.unit) + "）" : ""}`;
    let input = "";
    const attrs = `id="${esc(id)}" data-param="${esc(param.name)}" data-kind="${esc(param.type)}"`;
    if (param.type === "bool") {
      return `
        <label class="field checkbox full">
          <input type="checkbox" ${attrs} ${param.default ? "checked" : ""}>
          <span>${label}<br><small>${esc(param.description)}</small></span>
        </label>`;
    }
    if (param.type === "string" && param.choices && param.choices.length) {
      const options = param.choices.map((choice) =>
        `<option value="${esc(choice)}" ${choice === param.default ? "selected" : ""}>${esc(choice)}</option>`).join("");
      input = `<select ${attrs}>${options}</select>`;
    } else if (param.type === "int" || param.type === "float") {
      const min = param.minimum != null ? `min="${esc(param.minimum)}"` : "";
      const max = param.maximum != null ? `max="${esc(param.maximum)}"` : "";
      const step = param.type === "int" ? "1" : "any";
      input = `<input type="number" ${attrs} value="${esc(param.default)}" ${min} ${max} step="${step}">`;
    } else {
      input = `<input type="text" ${attrs} value="${esc(param.default)}">`;
    }
    return `
      <label class="field" for="${esc(id)}">
        ${label}
        ${input}
        <small>${esc(param.description)}</small>
      </label>`;
  }

  function renderTaskForm() {
    const area = $("task-form-area");
    if (!area) return;
    const found = catalogTasks().find((t) => t.key === state.selectedTaskKey);
    if (!found) {
      area.innerHTML = `<div class="card empty">没有可提交的任务</div>`;
      return;
    }
    const task = found.task;
    const basic = task.params.filter((p) => !p.advanced);
    const advanced = task.params.filter((p) => p.advanced);
    let estimate = task.estimated_minutes
      ? `预计 ${esc(task.estimated_minutes[0])}~${esc(task.estimated_minutes[1])} 分钟`
      : "耗时视任务执行情况而定";
    let html = `
      <div class="card">
        <h3>${esc(found.app.label)} · ${esc(task.label)}</h3>
        <p>${esc(task.description)}</p>
        <p class="muted">${estimate}${task.revision > 1 ? " · 声明修订 " + esc(task.revision) : ""}</p>
        <form id="task-form" novalidate>
          <div class="form-grid">
            ${basic.map((p) => renderParamField(p, "task")).join("")}
            <label class="field">优先级
              <input id="task-priority" type="number" step="1" value="0">
              <small>数字越大越先派发，默认 0</small>
            </label>
          </div>
          ${advanced.length ? `
            <details class="card">
              <summary>高级设置（${advanced.length} 项）</summary>
              <div class="form-grid">${advanced.map((p) => renderParamField(p, "adv")).join("")}</div>
            </details>` : ""}
          <p id="task-form-error" class="error" role="alert"></p>
          <div class="form-actions">
            <button type="submit" class="primary" id="task-submit">提交到队列</button>
          </div>
        </form>
      </div>`;
    area.innerHTML = html;
    state.formKey = newKey();
  }

  function collectParams() {
    const params = {};
    document.querySelectorAll("#task-form [data-param]").forEach((input) => {
      const name = input.dataset.param;
      const kind = input.dataset.kind;
      if (kind === "bool") {
        params[name] = input.checked;
      } else if (input.value === "") {
        // 空值不提交，由任务程序使用默认值
      } else if (kind === "int") {
        params[name] = parseInt(input.value, 10);
      } else if (kind === "float") {
        params[name] = Number(input.value);
      } else {
        params[name] = input.value;
      }
    });
    return params;
  }

  async function submitTask(form) {
    const found = catalogTasks().find((t) => t.key === state.selectedTaskKey);
    const deviceId = $("task-device").value;
    const errorEl = $("task-form-error");
    const button = $("task-submit");
    errorEl.textContent = "";
    if (!found) return;
    if (!deviceId) {
      errorEl.textContent = "请选择目标设备";
      return;
    }
    if (!form.checkValidity()) {
      errorEl.textContent = "请检查参数格式和范围";
      return;
    }
    const priorityEl = $("task-priority");
    const priority = priorityEl && priorityEl.value !== ""
      ? parseInt(priorityEl.value, 10) : 0;
    if (!Number.isInteger(priority)) {
      errorEl.textContent = "优先级必须是整数";
      return;
    }
    if (!state.formKey) state.formKey = newKey();
    button.disabled = true;
    try {
      const data = await api("/api/jobs", {
        method: "POST",
        idempotencyKey: state.formKey,
        body: {
          device_id: deviceId,
          priority,
          tasks: [{
            app: found.app.key,
            task: found.task.key,
            params: collectParams(),
          }],
        },
      });
      toast("已提交到队列");
      state.formKey = null;
      openJob(data.job.id);
    } catch (e) {
      errorEl.textContent = e.message;
      if (e.status) state.formKey = newKey();
    } finally {
      if (button) button.disabled = false;
    }
  }

  // ------------------------------------------------------------ 运行与详情
  function jobTitle(job) {
    return job.title || "未命名作业";
  }

  function deviceLabel(deviceId, deviceName) {
    if (!deviceName) return deviceId || "-";
    const id = String(deviceId || "");
    const tail = id.includes(":") ? id.split(":").pop() : id;
    return `${deviceName}（${tail.slice(-6)}）`;
  }

  function jobDuration(job) {
    if (!job.started_at) return "-";
    const start = new Date(job.started_at).getTime();
    const end = job.finished_at ? new Date(job.finished_at).getTime()
      : Date.now();
    if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "-";
    const seconds = Math.round((end - start) / 1000);
    if (seconds < 60) return `${seconds} 秒`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} 分 ${seconds % 60} 秒`;
    return `${Math.floor(minutes / 60)} 时 ${minutes % 60} 分`;
  }

  function jobRow(job) {
    const source = job.source_label || job.source || "手动";
    const error = job.error ? String(job.error) : "";
    return `
      <button type="button" class="job-row" data-action="open-job" data-job-id="${esc(job.id)}">
        <span class="job-status">${badge(job.status)}</span>
        <span class="job-main"><strong>${esc(jobTitle(job))}</strong></span>
        <span class="job-device" title="${esc(deviceLabel(job.device_id, job.device_name))}">${esc(deviceLabel(job.device_id, job.device_name))}</span>
        <span class="job-id" title="${esc(job.id)}">${esc(job.id.slice(0, 12))}</span>
        <span class="job-source" title="${esc(source)}">${esc(source)}</span>
        <span class="job-time">${esc(fmtTime(job.created_at))}</span>
        <span class="job-duration">${esc(jobDuration(job))}</span>
        <span class="job-result${error ? " has-error" : ""}" title="${esc(error)}">${error ? esc(error.slice(0, 60)) : "—"}</span>
      </button>`;
  }

  function jobListHtml(jobs) {
    const rows = jobs.map(jobRow).join("");
    if (!rows) return "";
    return `<div class="job-list">
      <div class="job-list-head" aria-hidden="true">
        <span class="job-status">状态</span>
        <span class="job-main">任务</span>
        <span class="job-device">设备</span>
        <span class="job-id">作业号</span>
        <span class="job-source">来源</span>
        <span class="job-time">创建时间</span>
        <span class="job-duration">耗时</span>
        <span class="job-result">结果</span>
      </div>
      ${rows}
    </div>`;
  }

  const FILTERS = [
    ["all", "全部"], ["active", "进行中"], ["queued", "排队中"],
    ["unknown", "待处理"], ["succeeded", "成功"], ["failed", "失败"],
    ["cancelled", "已取消"],
  ];

  function filteredJobs() {
    const f = state.runFilter;
    return state.jobs.filter((job) => {
      if (f === "all") return true;
      if (f === "active") return ["leased", "running"].includes(job.status);
      return job.status === f;
    });
  }

  function renderRuns() {
    if (state.selectedJobId) {
      if (state.currentJob && state.currentJob.id === state.selectedJobId) {
        renderJobDetail(state.currentJob);
      } else {
        $("main").innerHTML = `<div class="card empty">正在加载作业…</div>`;
        refreshJobDetail();
      }
    } else {
      renderRunsList();
    }
  }

  function renderRunsList() {
    const main = $("main");
    const chips = FILTERS.map(([value, label]) =>
      `<button type="button" data-action="set-run-filter" data-filter="${value}" class="${value === state.runFilter ? "active" : ""}">${label}</button>`).join("");
    const rows = filteredJobs().map(jobRow).join("");
    const more = state.runsCursor
      ? `<div class="list-more"><button type="button" class="small" data-action="load-more-jobs" ${state.runsLoadingMore ? "disabled" : ""}>${state.runsLoadingMore ? "加载中…" : "加载更多"}</button></div>`
      : "";
    main.innerHTML = `
      <div class="page-head">
        <h2>运行</h2>
        <span class="muted">共显示 ${filteredJobs().length} 个作业</span>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="refresh-view">刷新</button>
      </div>
      <div class="tabs">${chips}</div>
      ${rows ? jobListHtml(filteredJobs()) : `<div class="card empty-state"><b>暂无作业</b>在设备页选择一台设备即可提交任务。</div>`}
      ${more}`;
    runsRenderKey = JSON.stringify([state.jobs, state.runFilter]);
  }

  function renderPending() {
    if (state.view !== "pending") return;
    const pending = state.jobs.filter((job) => job.status === "unknown");
    const main = $("main");
    main.innerHTML = `
      <div class="page-head">
        <h2>待处理</h2>
        <span class="muted">${pending.length} 个结果未知作业</span>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="refresh-view">刷新</button>
      </div>
      ${pending.length ? `<div class="panel-warning">结果未知的作业不会自动重试。请核对手机后进入详情，明确选择完成、确认未执行后重新排队或放弃。</div>
      ${jobListHtml(pending)}` :
        `<div class="card empty-state"><b>没有待处理作业</b>只有结果文件缺失、租约到期失联或代理回报结果不确定时，作业才会出现在这里。</div>`}`;
    pendingRenderKey = JSON.stringify(pending);
  }

  function openJob(jobId) {
    state.view = "runs";
    state.selectedJobId = jobId;
    saveUiState();
    state.currentJob = null;
    state.logAttemptId = null;
    state.logCursor = 0;
    state.logEntries = [];
    state.logGaps = [];
    state.resolveNote = "";
    state.actionsKey = "";
    updateNav();
    renderRuns();
  }

  function closeJob() {
    state.selectedJobId = null;
    state.currentJob = null;
    state.logEntries = [];
    saveUiState();
    renderRuns();
  }

  function resultSteps(job) {
    const wrapper = job && job.result;
    const result = wrapper && wrapper.result;
    const steps = result && Array.isArray(result.steps) ? result.steps : [];
    return steps;
  }

  function stepBadge(outcome) {
    const status = outcome || "unknown";
    const text = STEP_LABELS[status] || status;
    return `<span class="badge status-${esc(status)}">${esc(text)}</span>`;
  }

  function evidenceSummary(evidence) {
    if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) {
      return "";
    }
    const keys = Object.keys(evidence).filter((key) =>
      evidence[key] !== null && evidence[key] !== undefined &&
      evidence[key] !== "");
    if (!keys.length) return "";
    return keys.slice(0, 6).map((key) => {
      const value = evidence[key];
      const text = typeof value === "object"
        ? JSON.stringify(value) : String(value);
      return `${key}=${text.length > 40 ? text.slice(0, 40) + "…" : text}`;
    }).join(" · ");
  }

  function renderStepsHtml(job) {
    const steps = resultSteps(job);
    if (!steps.length) return `<div class="muted">还没有步骤结果</div>`;
    return steps.map((step) => {
      const name = step.name || step.task || step.item_id || "步骤";
      const outcome = step.outcome || step.status || "unknown";
      // 旧结果没有 entered 字段，回退到 attempted。
      const entered = step.entered !== undefined
        ? Boolean(step.entered) : Boolean(step.attempted);
      const parts = [stepBadge(outcome)];
      if (entered && (outcome === "done" || outcome === "limit")) {
        parts.push(`<span class="muted">已执行</span>`);
      } else if (step.may_have_side_effects &&
                 ["blocked", "failed", "interrupted"].includes(outcome)) {
        parts.push(`<span class="muted" title="${esc(SIDE_EFFECT_TIP)}">可能已产生副作用</span>`);
      }
      if (step.reason) parts.push(`<span>${esc(step.reason)}</span>`);
      if (step.error && step.error !== step.reason) {
        parts.push(`<span class="error">${esc(step.error)}</span>`);
      }
      const evidence = evidenceSummary(step.evidence);
      if (evidence) parts.push(`<span class="muted">${esc(evidence)}</span>`);
      if (Number(step.recoveries) > 0) {
        parts.push(`<span class="muted">已自动恢复 ${esc(step.recoveries)} 次</span>`);
      }
      const incidents = Array.isArray(step.incidents) ? step.incidents : [];
      if (incidents.length) {
        parts.push(`<span class="muted" title="${esc(incidents.join("\n"))}">事故现场 ${incidents.length} 份</span>`);
      }
      return `<div class="step"><strong>${esc(name)}</strong> ${parts.join(" ")}</div>`;
    }).join("");
  }

  function jobSectionKeys(job) {
    const attempts = job.attempts || [];
    return {
      steps: JSON.stringify(resultSteps(job)),
      attempts: JSON.stringify(attempts),
      events: JSON.stringify(job.events || []),
      attachments: JSON.stringify(
        attempts.map((attempt) => attempt.attachments || [])),
    };
  }

  function markJobSections(job) {
    const keys = jobSectionKeys(job);
    const ids = {
      steps: "job-steps", attempts: "job-attempts",
      events: "job-events", attachments: "job-attachments",
    };
    Object.keys(ids).forEach((name) => {
      const el = $(ids[name]);
      if (el) el.dataset.renderKey = keys[name];
    });
  }

  // 每秒轮询时数据没变就不重写 DOM，避免步骤结果等区域闪动、丢失选中文本。
  function updateJobSection(id, key, render) {
    const el = $(id);
    if (!el || el.dataset.renderKey === key) return;
    el.innerHTML = render();
    el.dataset.renderKey = key;
  }

  function renderAttemptsHtml(job) {
    const attempts = job.attempts || [];
    if (!attempts.length) return `<div class="muted">还没有执行尝试</div>`;
    const latest = attempts[attempts.length - 1];
    return attempts.map((attempt) => `
      <div class="attempt-block">
        <div class="device-head">
          <strong>第 ${esc(attempt.number)} 次</strong>
          ${badge(attempt.status)}
          ${attempt.id === latest.id ? `<span class="muted">最新</span>` : ""}
          <button type="button" class="small" data-action="select-log" data-attempt-id="${esc(attempt.id)}">查看日志</button>
        </div>
        <dl class="kv">
          <dt>开始</dt><dd>${esc(fmtTime(attempt.started_at || attempt.accepted_at))}</dd>
          <dt>结束</dt><dd>${esc(fmtTime(attempt.finished_at))}</dd>
          <dt>租约</dt><dd>${esc(attempt.lease_token)} · 到期 ${esc(fmtTime(attempt.lease_expires_at))}</dd>
          ${attempt.error ? `<dt>错误</dt><dd>${esc(attempt.error)}</dd>` : ""}
          ${attempt.resolution ? `<dt>处理</dt><dd>${esc(attempt.resolution)} (${esc(fmtTime(attempt.resolved_at))})</dd>` : ""}
        </dl>
      </div>`).join("");
  }

  function renderAttachmentsHtml(job) {
    const attempts = job.attempts || [];
    const items = [];
    attempts.forEach((attempt) => {
      (attempt.attachments || []).forEach((item) => {
        items.push({ attempt, item });
      });
    });
    if (!items.length) return `<div class="muted">没有失败附件</div>`;
    return items.map(({ attempt, item }) => {
      const url = "/api/attachments/" + encodeURIComponent(item.id) + "/content";
      const isImage = String(item.content_type || "").startsWith("image/");
      return `
        <div class="attachment-item">
          <div class="device-head">
            <strong>${esc(item.file_name || item.relative_path)}</strong>
            <span class="muted">第 ${esc(attempt.number)} 次 · ${esc(fmtBytes(item.size_bytes))} · ${esc(fmtTime(item.received_at))}</span>
            <a class="small-link" href="${url}" target="_blank" rel="noopener">打开</a>
          </div>
          <div class="muted">${esc(item.incident_id)} / ${esc(item.relative_path)}</div>
          ${isImage ? `<a href="${url}" target="_blank" rel="noopener"><img class="attachment-thumb" src="${url}" alt="${esc(item.file_name || "失败截图")}" loading="lazy"></a>` : ""}
        </div>`;
    }).join("");
  }

  function renderEventsHtml(job) {
    const events = (job.events || []).slice(-80).reverse();
    if (!events.length) return `<div class="muted">暂无设备事件</div>`;
    return events.map((event) => {
      const detail = event.detail && Object.keys(event.detail).length
        ? JSON.stringify(event.detail) : "";
      return `<div class="event-item">
        <span class="muted">${esc(fmtTime(event.ts))}</span>
        <strong>${esc(event.kind)}</strong>
        ${event.actor ? `<span class="muted">by ${esc(event.actor)}</span>` : ""}
        ${detail ? `<div class="muted">${esc(detail)}</div>` : ""}
      </div>`;
    }).join("");
  }

  function jobActionsHtml(job) {
    const parts = [];
    if (["queued", "leased", "running"].includes(job.status)) {
      parts.push(`<button type="button" class="danger small" data-action="cancel-job">取消作业</button>`);
      if (job.cancel_requested_at) {
        parts.push(`<span class="muted">已请求取消：${esc(fmtTime(job.cancel_requested_at))}</span>`);
      }
    }
    if (["failed", "cancelled"].includes(job.status)) {
      parts.push(`<button type="button" class="primary small" data-action="retry-job">重新执行</button>`);
    }
    if (job.status === "unknown") {
      parts.push(`
        <div class="card panel-warning full">
          <h3>结果未知，需要人工核对</h3>
          <p>进程结果无法确认，系统不会自动重跑。请先查看日志和手机当前界面，再选择处理方式：</p>
          <textarea id="resolve-note" placeholder="处理说明（可选）">${esc(state.resolveNote)}</textarea>
          <div class="actions-row">
            <button type="button" class="small" data-action="resolve-job" data-decision="complete">核对后标记完成</button>
            <button type="button" class="primary small" data-action="resolve-job" data-decision="requeue">确认未执行并重新排队</button>
            <button type="button" class="danger small" data-action="resolve-job" data-decision="abandon">放弃作业</button>
          </div>
        </div>`);
    }
    return parts.join(" ");
  }

  function renderJobDetail(job) {
    const main = $("main");
    const attempts = job.attempts || [];
    const latest = attempts.length ? attempts[attempts.length - 1] : null;
    if (!state.logAttemptId && latest) state.logAttemptId = latest.id;
    const actionsKey = JSON.stringify([job.status, job.cancel_requested_at,
      job.updated_at, attempts.length]);
    const previousNoteFocused = document.activeElement &&
      document.activeElement.id === "resolve-note";
    const existingNote = $("resolve-note") ? $("resolve-note").value : null;
    main.innerHTML = `
      <div class="page-head">
        <button type="button" class="small" data-action="back-runs">返回列表</button>
        <h2>作业详情</h2>
        ${badge(job.status)}
        <span class="spacer"></span>
        <button type="button" class="small" data-action="refresh-view">刷新</button>
      </div>
      <div id="job-actions" class="actions-row">${jobActionsHtml(job)}</div>
      <div class="card">
        <h3>基本信息</h3>
        <dl class="kv">
          <dt>作业编号</dt><dd>${esc(job.id)}</dd>
          <dt>任务</dt><dd>${esc(jobTitle(job))}${job.task_count > 1 ? `（${esc(job.task_count)} 步）` : ""}</dd>
          <dt>设备</dt><dd>${esc(deviceLabel(job.device_id, job.device_name))}</dd>
          <dt>来源</dt><dd>${esc(job.source_label || job.source || "手动")}</dd>
          <dt>提交人</dt><dd>${esc(job.created_by || "-")}</dd>
          <dt>创建时间</dt><dd>${esc(fmtTime(job.created_at))}</dd>
          <dt>开始时间</dt><dd>${esc(fmtTime(job.started_at))}</dd>
          <dt>结束时间</dt><dd>${esc(fmtTime(job.finished_at))}</dd>
          ${job.error ? `<dt>错误</dt><dd class="error">${esc(job.error)}</dd>` : ""}
        </dl>
      </div>
      <details class="card">
        <summary>计划快照（实际提交参数）</summary>
        <pre class="snapshot-json">${esc(JSON.stringify(job.plan_snapshot == null ? {} : job.plan_snapshot, null, 2))}</pre>
      </details>
      <div class="card"><h3>步骤结果</h3><div id="job-steps">${renderStepsHtml(job)}</div></div>
      <div class="card"><h3>执行尝试</h3><div id="job-attempts">${renderAttemptsHtml(job)}</div></div>
      <div class="card"><h3>任务日志</h3>
        <div class="muted" id="log-target"></div>
        <div id="job-log-gaps" class="log-gap"></div>
        <div id="job-logs" class="log-box"></div>
      </div>
      <div class="card"><h3>失败附件</h3><div id="job-attachments">${renderAttachmentsHtml(job)}</div></div>
      <div class="card"><h3>设备与操作事件</h3><div id="job-events">${renderEventsHtml(job)}</div></div>`;
    markJobSections(job);
    state.actionsKey = actionsKey;
    if (existingNote !== null) {
      const note = $("resolve-note");
      if (note) note.value = existingNote;
    } else if (state.resolveNote) {
      const note = $("resolve-note");
      if (note) note.value = state.resolveNote;
    }
    if (previousNoteFocused) {
      const note = $("resolve-note");
      if (note) note.focus();
    }
    renderLogs(true);
  }

  async function refreshJobDetail() {
    const jobId = state.selectedJobId;
    if (!jobId) return;
    let data;
    try {
      data = await api("/api/jobs/" + encodeURIComponent(jobId));
    } catch (e) {
      if (e.status === 404) closeJob();
      throw e;
    }
    if (state.selectedJobId !== jobId) return;
    const job = data.job;
    state.currentJob = job;
    if (state.view !== "runs" || !state.selectedJobId) return;
    if (!document.querySelector("#job-steps")) {
      renderJobDetail(job);
      return;
    }
    const attempts = job.attempts || [];
    if (!state.logAttemptId && attempts.length) {
      state.logAttemptId = attempts[attempts.length - 1].id;
    }
    // 更新不需要保持输入焦点的区域
    const actions = $("job-actions");
    const note = $("resolve-note");
    const actionsKey = JSON.stringify([job.status, job.cancel_requested_at,
      job.updated_at, attempts.length]);
    const noteValue = note ? note.value : state.resolveNote;
    const noteFocused = document.activeElement === note;
    if (actions && actionsKey !== state.actionsKey) {
      actions.innerHTML = jobActionsHtml(job);
      state.actionsKey = actionsKey;
      const newNote = $("resolve-note");
      if (newNote) newNote.value = noteValue;
      if (noteFocused && newNote) newNote.focus();
    }
    const keys = jobSectionKeys(job);
    updateJobSection("job-steps", keys.steps, () => renderStepsHtml(job));
    updateJobSection("job-attempts", keys.attempts, () => renderAttemptsHtml(job));
    updateJobSection("job-events", keys.events, () => renderEventsHtml(job));
    updateJobSection("job-attachments", keys.attachments, () => renderAttachmentsHtml(job));
    const statusBadge = document.querySelector(".page-head .badge");
    if (statusBadge) statusBadge.outerHTML = badge(job.status);
  }

  // ------------------------------------------------------------ 日志
  function renderLogs(force) {
    const box = $("job-logs");
    if (!box) return;
    const target = $("log-target");
    if (target) {
      target.textContent = state.logAttemptId
        ? "当前尝试：" + state.logAttemptId : "还没有可查看的日志";
    }
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    const gapEl = $("job-log-gaps");
    if (gapEl) {
      gapEl.textContent = state.logGaps.length
        ? "日志缺口：" + state.logGaps.map((g) => `${g.from}~${g.to}`).join("，")
        : "";
    }
    if (!state.logEntries.length) {
      box.innerHTML = `<span class="muted">暂无日志</span>`;
      return;
    }
    box.innerHTML = state.logEntries.map((entry) =>
      `<span class="log-line">#${esc(entry.seq)} ${esc(entry.text)}</span>`).join("");
    if (force || nearBottom) box.scrollTop = box.scrollHeight;
  }

  async function refreshLogs() {
    if (!state.selectedJobId) return;
    const job = state.currentJob;
    if (!job) return;
    const attempts = job.attempts || [];
    const latest = attempts.length ? attempts[attempts.length - 1] : null;
    if (!state.logAttemptId && latest) state.logAttemptId = latest.id;
    if (!state.logAttemptId) return;
    const attemptId = state.logAttemptId;
    let data;
    try {
      data = await api("/api/attempts/" + encodeURIComponent(attemptId) +
        "/log?after_seq=" + encodeURIComponent(state.logCursor));
    } catch (e) {
      if (e.status === 404) return;
      throw e;
    }
    if (state.selectedJobId !== (job && job.id) || state.logAttemptId !== attemptId) return;
    const entries = data.entries || [];
    let changed = false;
    if (entries.length) {
      entries.forEach((entry) => {
        if (!state.logEntries.some((item) => item.seq === entry.seq)) {
          state.logEntries.push(entry);
          changed = true;
        }
      });
      state.logEntries.sort((a, b) => a.seq - b.seq);
      const maxSeq = Math.max(...entries.map((item) => item.seq || 0));
      state.logCursor = Math.max(state.logCursor, maxSeq);
    }
    if (typeof data.acked_seq === "number" &&
        data.acked_seq > state.logCursor) {
      state.logCursor = data.acked_seq;
    }
    const gaps = data.gaps || [];
    if (JSON.stringify(gaps) !== JSON.stringify(state.logGaps)) {
      state.logGaps = gaps;
      changed = true;
    }
    if (changed || !$("job-logs").childElementCount) renderLogs(false);
  }

  // ------------------------------------------------------------ 模板/设备组/定时
  async function loadPlanData() {
    const [templates, groups, schedules] = await Promise.all([
      api("/api/templates"), api("/api/groups"), api("/api/schedules"),
      loadCatalog(), refreshDevices(),
    ]);
    state.templates = templates.templates || [];
    state.groups = groups.groups || [];
    state.schedules = schedules.schedules || [];
  }

  async function renderPlans() {
    const main = $("main");
    main.innerHTML = `
      <div class="page-head">
        <h2>计划</h2>
        <span class="muted">模板、设备组和定时规则</span>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="plans-refresh">刷新</button>
      </div>
      <div class="tabs">
        <button type="button" class="small ${state.plansTab === "templates" ? "active" : ""}" data-action="plans-tab" data-tab="templates">模板</button>
        <button type="button" class="small ${state.plansTab === "groups" ? "active" : ""}" data-action="plans-tab" data-tab="groups">设备组</button>
        <button type="button" class="small ${state.plansTab === "schedules" ? "active" : ""}" data-action="plans-tab" data-tab="schedules">定时</button>
      </div>
      <div id="plans-content"><div class="card empty">加载中…</div></div>`;
    try {
      await loadPlanData();
      renderPlansContent();
    } catch (e) {
      $("plans-content").innerHTML = `<div class="card">加载失败：${esc(e.message)}</div>`;
    }
  }

  function renderPlansContent() {
    const box = $("plans-content");
    if (!box) return;
    if (state.plansTab === "templates") {
      box.innerHTML = state.templateEditor
        ? renderTemplateEditor() : renderTemplateList();
    } else if (state.plansTab === "groups") {
      box.innerHTML = state.groupEditor
        ? renderGroupEditor() : renderGroupList();
    } else {
      box.innerHTML = state.scheduleEditor
        ? renderScheduleEditor() : renderScheduleList();
    }
  }

  function taskByKey(key) {
    return catalogTasks().find((item) => item.key === key) || null;
  }

  function readFieldValue(input) {
    const kind = input.dataset.kind;
    if (kind === "bool") return input.checked;
    if (input.value === "") return undefined;
    if (kind === "int") return parseInt(input.value, 10);
    if (kind === "float") return Number(input.value);
    return input.value;
  }

  function renderTemplateField(param, prefix, value) {
    const id = prefix + "-" + param.name;
    const attrs = `id="${esc(id)}" data-param="${esc(param.name)}"`;
    const label = `${esc(param.label)}${param.unit ? "（" + esc(param.unit) + "）" : ""}`;
    const description = `<small>${esc(param.description)}</small>`;
    if (param.type === "bool") {
      return `<label class="field checkbox full"><input type="checkbox" ${attrs} data-kind="bool" ${value ? "checked" : ""}><span>${label}<br>${description}</span></label>`;
    }
    let input;
    if (param.type === "string" && param.choices && param.choices.length &&
        param.choices.includes(value)) {
      input = `<select ${attrs} data-kind="string">${param.choices.map((choice) =>
        `<option value="${esc(choice)}" ${choice === value ? "selected" : ""}>${esc(choice)}</option>`).join("")}</select>`;
    } else if ((param.type === "int" || param.type === "float") &&
               !(typeof value === "string" && value.trim() !== "" &&
                 Number.isNaN(Number(value)))) {
      const min = param.minimum != null ? `min="${esc(param.minimum)}"` : "";
      const max = param.maximum != null ? `max="${esc(param.maximum)}"` : "";
      const step = param.type === "int" ? "1" : "any";
      input = `<input type="number" ${attrs} data-kind="${param.type}" value="${esc(value)}" ${min} ${max} step="${step}">`;
    } else {
      input = `<input type="text" ${attrs} data-kind="string" value="${esc(value)}">`;
    }
    return `<label class="field" for="${esc(id)}">${label}${input}${description}</label>`;
  }

  function templateStepHtml(step, index) {
    const options = catalogTasks().map((item) =>
      `<option value="${esc(item.key)}" ${item.key === step.taskKey ? "selected" : ""}>${esc(item.app.label)} · ${esc(item.task.label)}</option>`).join("");
    const found = taskByKey(step.taskKey) || catalogTasks()[0] || null;
    let fields = "";
    if (found) {
      fields = found.task.params.map((param) => {
        const hasValue = Object.prototype.hasOwnProperty.call(step.params || {}, param.name);
        const value = hasValue ? step.params[param.name] : param.default;
        return renderTemplateField(param, `tpl-${index}`, value);
      }).join("");
    }
    return `
      <div class="card" data-template-step="${index}">
        <div class="device-head">
          <strong>步骤 ${index + 1}</strong>
          <span class="spacer"></span>
          <button type="button" class="small danger" data-action="template-remove-step" data-index="${index}" ${state.templateEditor.steps.length <= 1 ? "disabled" : ""}>移除</button>
        </div>
        <label class="field">任务
          <select data-template-task>${options}</select>
        </label>
        ${fields ? `<div class="form-grid">${fields}</div>` : ""}
      </div>`;
  }

  function renderTemplateEditor() {
    const editor = state.templateEditor;
    const steps = editor.steps.map(templateStepHtml).join("");
    return `
      <form id="template-form" class="card">
        <div class="page-head"><h3>${editor.id ? "编辑模板" : "新建模板"}</h3></div>
        <div class="form-grid">
          <label class="field">模板名称
            <input id="template-name" type="text" value="${esc(editor.name)}" required>
          </label>
          <label class="field">执行轮数
            <input id="template-rounds" type="number" min="1" max="100" step="1" value="${esc(editor.rounds)}">
          </label>
          <label class="field">任务间隔（秒）
            <input id="template-interval" type="number" min="0" step="any" value="${esc(editor.taskInterval)}">
          </label>
        </div>
        <p class="muted">整份计划作为一个作业占用设备，步骤按顺序执行；多个同应用任务作为一个计划执行。</p>
        <div id="template-steps">${steps}</div>
        <div class="form-actions">
          <button type="button" class="small" data-action="template-add-step">添加步骤</button>
          <span class="spacer"></span>
          <button type="submit" class="primary">保存模板</button>
          <button type="button" data-action="template-cancel">取消</button>
        </div>
        <p id="template-form-error" class="error"></p>
      </form>`;
  }

  function renderTemplateList() {
    let submitPanel = "";
    if (state.templateSubmitId) {
      const targetOptions = [];
      state.devices.forEach((device) => {
        targetOptions.push(`<option value="device:${esc(device.id)}">设备 · ${esc(device.name || device.id)}</option>`);
      });
      state.groups.forEach((group) => {
        targetOptions.push(`<option value="group:${esc(group.id)}">设备组 · ${esc(group.name)} (${group.device_ids.length} 台)</option>`);
      });
      if (!state.templateSubmitKey) state.templateSubmitKey = newKey();
      submitPanel = `
        <form id="template-submit-form" class="card panel-warning">
          <h3>用模板提交</h3>
          <div class="form-grid">
            <label class="field">目标
              <select id="template-submit-target">${targetOptions.join("")}</select>
            </label>
            <label class="field">断点方式
              <select id="template-submit-resume">
                <option value="continue">继续原断点</option>
                <option value="fresh">忽略已完成记录重新执行</option>
              </select>
            </label>
            <label class="field">优先级
              <input id="template-submit-priority" type="number" step="1" value="0">
              <small>数字越大越先派发，默认 0</small>
            </label>
          </div>
          <div class="form-actions">
            <button type="submit" class="primary">提交作业</button>
            <button type="button" data-action="template-submit-cancel">取消</button>
          </div>
          <p id="template-submit-error" class="error"></p>
        </form>`;
    }
    const rows = state.templates.map((template) => {
      const plan = template.definition && template.definition.plan
        ? template.definition.plan : {};
      const count = Array.isArray(plan.tasks) ? plan.tasks.length : 0;
      const used = state.schedules.filter((item) => item.template_id === template.id).length;
      const steps = (plan.tasks || []).map((task) => task.app + "/" + task.task).join(" → ");
      return `
        <div class="row">
          <div class="row-main">
            <div class="row-title">
              <span class="row-name">${esc(template.name)}</span>
              <span class="row-sub-inline">修订 ${esc(template.revision)}</span>
            </div>
            <div class="row-sub">
              <span>${count} 个步骤</span><span>·</span>
              <span>${esc(plan.rounds || 1)} 轮</span>
              ${used ? `<span>·</span><span>被 ${used} 条定时规则使用</span>` : ""}
              ${steps ? `<span>·</span><span>${esc(steps)}</span>` : ""}
            </div>
          </div>
          <div class="row-side">
            <button type="button" class="primary small" data-action="template-submit-open" data-template-id="${esc(template.id)}">提交</button>
            <details class="menu">
              <summary aria-label="更多操作" title="更多操作">⋯</summary>
              <div class="menu-pop">
                <button type="button" data-action="template-edit" data-template-id="${esc(template.id)}">编辑</button>
                <button type="button" data-action="template-copy" data-template-id="${esc(template.id)}">复制</button>
                <div class="sep"></div>
                <button type="button" class="danger" data-action="template-delete" data-template-id="${esc(template.id)}" data-name="${esc(template.name)}" ${used ? "disabled" : ""}>删除模板</button>
              </div>
            </details>
          </div>
        </div>`;
    }).join("");
    return `
      ${submitPanel}
      <div class="page-head">
        <span class="muted">共 ${state.templates.length} 个模板</span>
        <span class="spacer"></span>
        <button type="button" class="primary small" data-action="template-new">新建模板</button>
      </div>
      ${rows ? `<div class="list">${rows}</div>` : `<div class="card empty-state"><b>还没有模板</b>模板是可复用的多步骤计划，可手动提交或交给定时规则执行。</div>`}`;
  }

  function collectTemplateStepsFromDom() {
    const editor = state.templateEditor;
    if (!editor) return;
    const nameEl = $("template-name");
    const roundsEl = $("template-rounds");
    const intervalEl = $("template-interval");
    if (nameEl) editor.name = nameEl.value;
    if (roundsEl) editor.rounds = Number(roundsEl.value);
    if (intervalEl) editor.taskInterval = Number(intervalEl.value);
    const containers = Array.from(
      document.querySelectorAll("#template-steps [data-template-step]"));
    if (!containers.length) return;
    editor.steps = containers.map((container) => {
      const select = container.querySelector("[data-template-task]");
      const params = {};
      container.querySelectorAll("[data-param]").forEach((input) => {
        const value = readFieldValue(input);
        if (value !== undefined) params[input.dataset.param] = value;
      });
      return { taskKey: select ? select.value : "", params };
    });
  }

  async function submitTemplateForm() {
    collectTemplateStepsFromDom();
    const editor = state.templateEditor;
    const errorEl = $("template-form-error");
    errorEl.textContent = "";
    if (!editor.name || !editor.name.trim()) {
      errorEl.textContent = "请填写模板名称";
      return;
    }
    if (!editor.steps.length) {
      errorEl.textContent = "至少需要一个步骤";
      return;
    }
    const body = {
      name: editor.name.trim(),
      rounds: editor.rounds,
      task_interval: editor.taskInterval,
      tasks: editor.steps.map((step) => {
        const found = taskByKey(step.taskKey);
        return found ? {
          app: found.app.key, task: found.task.key, params: step.params,
        } : null;
      }).filter(Boolean),
    };
    try {
      if (editor.id) {
        await api("/api/templates/" + encodeURIComponent(editor.id), {
          method: "POST", body,
        });
      } else {
        await api("/api/templates", { method: "POST", body });
      }
      toast("模板已保存");
      state.templateEditor = null;
      await loadPlanData();
      renderPlansContent();
    } catch (e) {
      errorEl.textContent = e.message;
    }
  }

  async function submitTemplateTargets() {
    const form = $("template-submit-form");
    const errorEl = $("template-submit-error");
    const target = $("template-submit-target").value;
    const resume = $("template-submit-resume").value;
    const templateId = state.templateSubmitId;
    errorEl.textContent = "";
    if (!target || !templateId) {
      errorEl.textContent = "请选择目标和模板";
      return;
    }
    const priorityEl = $("template-submit-priority");
    const priority = priorityEl && priorityEl.value !== ""
      ? parseInt(priorityEl.value, 10) : 0;
    if (!Number.isInteger(priority)) {
      errorEl.textContent = "优先级必须是整数";
      return;
    }
    if (!state.templateSubmitKey) state.templateSubmitKey = newKey();
    const body = { template_id: templateId, resume, priority };
    if (target.startsWith("device:")) body.device_id = target.slice(7);
    else body.group_id = target.slice(6);
    try {
      const data = await api("/api/jobs", {
        method: "POST", body, idempotencyKey: state.templateSubmitKey,
      });
      state.templateSubmitKey = null;
      state.templateSubmitId = null;
      if (data.job) {
        openJob(data.job.id);
      } else {
        toast(`已生成 ${data.jobs.length} 个作业`);
        state.selectedJobId = null;
        state.view = "runs";
        updateNav();
        await refreshJobs();
        renderRuns();
      }
      form.reset();
    } catch (e) {
      errorEl.textContent = e.message;
      if (e.status) state.templateSubmitKey = newKey();
    }
  }

  function renderGroupList() {
    const deviceName = (id) => {
      const device = state.devices.find((item) => item.id === id);
      return device ? (device.name || device.id) : id;
    };
    const rows = state.groups.map((group) => {
      const used = state.schedules.filter((item) =>
        item.target_type === "group" && item.target_id === group.id).length;
      const members = group.device_ids.map(deviceName).join("、");
      return `
      <div class="row">
        <div class="row-main">
          <div class="row-title">
            <span class="row-name">${esc(group.name)}</span>
          </div>
          <div class="row-sub">
            <span>${group.device_ids.length} 台设备</span>
            ${used ? `<span>·</span><span>被 ${used} 条定时规则使用</span>` : ""}
            <span>·</span><span>${esc(members || "没有成员")}</span>
          </div>
        </div>
        <div class="row-side">
          <details class="menu">
            <summary aria-label="更多操作" title="更多操作">⋯</summary>
            <div class="menu-pop">
              <button type="button" data-action="group-edit" data-group-id="${esc(group.id)}">编辑</button>
              <div class="sep"></div>
              <button type="button" class="danger" data-action="group-delete" data-group-id="${esc(group.id)}" data-name="${esc(group.name)}" ${used ? "disabled" : ""}>删除设备组</button>
            </div>
          </details>
        </div>
      </div>`;
    }).join("");
    return `
      <div class="page-head">
        <span class="muted">共 ${state.groups.length} 个设备组</span>
        <span class="spacer"></span>
        <button type="button" class="primary small" data-action="group-new">新建设备组</button>
      </div>
      ${rows ? `<div class="list">${rows}</div>` : `<div class="card empty-state"><b>还没有设备组</b>把多台设备编成一组，定时规则可以一次投给整组。</div>`}`;
  }

  function renderGroupEditor() {
    const editor = state.groupEditor;
    const deviceChecks = state.devices.map((device) => `
      <label class="field checkbox full">
        <input type="checkbox" data-group-device value="${esc(device.id)}" ${editor.deviceIds.includes(device.id) ? "checked" : ""}>
        <span>${esc(device.name || device.id)} <span class="muted">${esc(device.id)} · ${esc(STATUS_LABELS[device.connection_status] || device.connection_status || "")}</span></span>
      </label>`).join("");
    return `
      <form id="group-form" class="card">
        <div class="page-head"><h3>${editor.id ? "编辑设备组" : "新建设备组"}</h3></div>
        <label class="field">名称
          <input id="group-name" type="text" value="${esc(editor.name)}" required>
        </label>
        <h3>成员设备</h3>
        <div class="form-grid">${deviceChecks || `<div class="muted">暂无设备</div>`}</div>
        <div class="form-actions">
          <button type="submit" class="primary">保存</button>
          <button type="button" data-action="group-cancel">取消</button>
        </div>
        <p id="group-form-error" class="error"></p>
      </form>`;
  }

  async function submitGroupForm() {
    const errorEl = $("group-form-error");
    errorEl.textContent = "";
    const name = $("group-name").value.trim();
    const deviceIds = Array.from(
      document.querySelectorAll("[data-group-device]:checked")
    ).map((input) => input.value);
    if (!name) {
      errorEl.textContent = "请填写设备组名称";
      return;
    }
    const editor = state.groupEditor;
    try {
      if (editor.id) {
        await api("/api/groups/" + encodeURIComponent(editor.id), {
          method: "POST", body: { name, device_ids: deviceIds },
        });
      } else {
        await api("/api/groups", {
          method: "POST", body: { name, device_ids: deviceIds },
        });
      }
      toast("设备组已保存");
      state.groupEditor = null;
      await loadPlanData();
      renderPlansContent();
    } catch (e) {
      errorEl.textContent = e.message;
    }
  }

  function scheduleTargetOptions(type, selected) {
    const items = type === "group" ? state.groups : state.devices;
    const options = items.map((item) =>
      `<option value="${esc(item.id)}" ${item.id === selected ? "selected" : ""}>${type === "group" ? esc(item.name) + ` (${item.device_ids.length} 台)` : esc(deviceLabel(item.id, item.name)) + " · " + esc(STATUS_LABELS[item.connection_status] || item.connection_status || "")}</option>`).join("");
    const placeholder = `<option value="" ${!selected ? "selected" : ""}>未选择${type === "group" ? "设备组" : "设备"}</option>`;
    return placeholder + options;
  }

  function renderScheduleList() {
    const templateName = (id) => {
      const found = state.templates.find((item) => item.id === id);
      return found ? found.name : (id || "计划快照");
    };
    let occurrencesHtml = "";
    if (state.occurrencesScheduleId && state.scheduleOccurrences) {
      const occRows = state.scheduleOccurrences.map((item) => `
        <div class="row">
          <div class="row-main">
            <div class="row-title">
              <span class="row-name">${esc(item.device_name ? item.device_name + " · " + item.device_id : item.device_id)}</span>
              ${badge(item.outcome === "queued" ? "queued" : "skipped")}
            </div>
            <div class="row-sub">
              <span>${esc(fmtTime(item.scheduled_for))}</span>
              <span>·</span>
              <span>${esc(item.outcome === "queued" ? "已生成作业" : (item.reason || "跳过"))}</span>
            </div>
          </div>
        </div>`).join("");
      occurrencesHtml = `
        <div class="page-head">
          <h3 class="section-title">触发记录</h3>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="schedule-occurrences-close">关闭</button>
        </div>
        ${occRows ? `<div class="list">${occRows}</div>` : `<div class="card empty">暂无触发记录</div>`}`;
    }
    const rows = state.schedules.map((schedule) => {
      const target = !schedule.target_id
        ? "未选择目标"
        : (schedule.target_type === "group"
          ? "设备组 " + (state.groups.find((g) => g.id === schedule.target_id) || { name: schedule.target_id }).name
          : "设备 " + deviceLabel(schedule.target_id,
            (state.devices.find((d) => d.id === schedule.target_id) || {}).name));
      const policies = [
        schedule.resume === "fresh" ? "忽略已完成记录重新执行" : "继续原断点",
        "忙时" + (schedule.busy_policy === "queue" ? "排队" : "跳过"),
        schedule.misfire_policy === "latest"
          ? "补最近一次（宽限 " + schedule.grace_seconds + " 秒）" : "不补触发",
      ].join(" · ");
      return `
      <div class="row">
        <div class="row-main">
          <div class="row-title">
            <span class="row-name">${esc(schedule.name)}</span>
            <span class="badge ${schedule.enabled ? "status-online" : "status-offline"}">${schedule.enabled ? "已启用" : "已停用"}</span>
            ${schedule.id === SYSTEM_BALANCE_SCHEDULE_ID ? `<span class="badge status-online">内置</span>` : ""}
          </div>
          <div class="row-sub">
            <span class="job-id">${esc(schedule.cron)}</span>
            <span>·</span>
            <span>${esc(target)}</span>
            <span>·</span>
            <span>${esc(templateName(schedule.template_id))}</span>
            <span>·</span>
            <span>下次 ${esc(fmtTime(schedule.next_fire_at))}</span>
            <span>·</span>
            <span>${esc(policies)}</span>
          </div>
        </div>
        <div class="row-side">
          <button type="button" class="small" data-action="schedule-occurrences" data-schedule-id="${esc(schedule.id)}">触发记录</button>
          <details class="menu">
            <summary aria-label="更多操作" title="更多操作">⋯</summary>
            <div class="menu-pop">
              <button type="button" data-action="schedule-edit" data-schedule-id="${esc(schedule.id)}">编辑</button>
              <button type="button" data-action="schedule-toggle" data-schedule-id="${esc(schedule.id)}">${schedule.enabled ? "停用" : "启用"}</button>
              <div class="sep"></div>
              <button type="button" class="danger" data-action="schedule-delete" data-schedule-id="${esc(schedule.id)}" data-name="${esc(schedule.name)}" ${schedule.id === SYSTEM_BALANCE_SCHEDULE_ID ? `disabled title="内置规则不可删除"` : ""}>删除规则</button>
            </div>
          </details>
        </div>
      </div>`;
    }).join("");
    return `
      <div class="page-head">
        <span class="muted">共 ${state.schedules.length} 条规则</span>
        <span class="spacer"></span>
        <button type="button" class="primary small" data-action="schedule-new">新建定时规则</button>
      </div>
      ${occurrencesHtml}
      ${rows ? `<div class="list">${rows}</div>` : `<div class="card empty-state"><b>还没有定时规则</b>按 Cron 表达式把模板定期投给设备或设备组。</div>`}`;
  }

  function renderScheduleEditor() {
    const editor = state.scheduleEditor;
    const templateOptions = [`<option value="">保留当前计划快照</option>`].concat(
      state.templates.map((template) =>
        `<option value="${esc(template.id)}" ${template.id === editor.templateId ? "selected" : ""}>${esc(template.name)} · r${esc(template.revision)}</option>`)
    ).join("");
    const deviceOptions = scheduleTargetOptions(editor.targetType, editor.targetId);
    const preview = state.schedulePreviewTimes.length
      ? state.schedulePreviewTimes.map((text) => `<div>${esc(text)}</div>`).join("")
      : "";
    return `
      <form id="schedule-form" class="card">
        <div class="page-head"><h3>${editor.id ? "编辑定时规则" : "新建定时规则"}</h3></div>
        <div class="form-grid">
          <label class="field">名称
            <input id="schedule-name" type="text" value="${esc(editor.name)}" required>
          </label>
          <label class="field">模板
            <select id="schedule-template">${templateOptions}</select>
          </label>
          <label class="field">目标类型
            <select id="schedule-target-type">
              <option value="device" ${editor.targetType === "device" ? "selected" : ""}>单台设备</option>
              <option value="group" ${editor.targetType === "group" ? "selected" : ""}>设备组</option>
            </select>
          </label>
          <label class="field">目标
            <select id="schedule-target">${deviceOptions}</select>
          </label>
          <label class="field">Cron（分 时 日 月 周）
            <input id="schedule-cron" type="text" value="${esc(editor.cron)}" required>
          </label>
          <label class="field">时区
            <input id="schedule-timezone" type="text" value="${esc(editor.timezone)}" required>
          </label>
          <label class="field">断点方式
            <select id="schedule-resume">
              <option value="continue" ${editor.resume !== "fresh" ? "selected" : ""}>继续原断点</option>
              <option value="fresh" ${editor.resume === "fresh" ? "selected" : ""}>忽略已完成记录重新执行</option>
            </select>
          </label>
          <label class="field">设备忙时
            <select id="schedule-busy">
              <option value="skip" ${editor.busyPolicy === "skip" ? "selected" : ""}>跳过本次</option>
              <option value="queue" ${editor.busyPolicy === "queue" ? "selected" : ""}>排队</option>
            </select>
          </label>
          <label class="field">错过触发
            <select id="schedule-misfire">
              <option value="skip" ${editor.misfirePolicy === "skip" ? "selected" : ""}>不补</option>
              <option value="latest" ${editor.misfirePolicy === "latest" ? "selected" : ""}>宽限期内补最近一次</option>
            </select>
          </label>
          <label class="field">补跑宽限（秒）
            <input id="schedule-grace" type="number" min="0" step="1" value="${esc(editor.graceSeconds)}">
          </label>
          <label class="field">优先级
            <input id="schedule-priority" type="number" step="1" value="${esc(editor.priority)}">
          </label>
          <label class="field checkbox"><input id="schedule-enabled" type="checkbox" ${editor.enabled ? "checked" : ""}><span>启用规则</span></label>
        </div>
        <div class="actions-row">
          <button type="button" class="small" data-action="schedule-preview">预览后续 5 次触发</button>
        </div>
        <div id="schedule-preview-result" class="muted">${preview}</div>
        <div class="form-actions">
          <button type="submit" class="primary">保存规则</button>
          <button type="button" data-action="schedule-cancel">取消</button>
        </div>
        <p id="schedule-form-error" class="error"></p>
      </form>`;
  }

  function collectScheduleEditor() {
    const editor = state.scheduleEditor;
    if (!editor) return;
    const read = (id, fallback) => $(id) ? $(id).value : fallback;
    editor.name = read("schedule-name", editor.name);
    editor.templateId = read("schedule-template", editor.templateId);
    editor.targetType = read("schedule-target-type", editor.targetType);
    editor.targetId = read("schedule-target", editor.targetId);
    editor.cron = read("schedule-cron", editor.cron);
    editor.timezone = read("schedule-timezone", editor.timezone);
    editor.resume = read("schedule-resume", editor.resume);
    editor.busyPolicy = read("schedule-busy", editor.busyPolicy);
    editor.misfirePolicy = read("schedule-misfire", editor.misfirePolicy);
    editor.graceSeconds = Number(read("schedule-grace", editor.graceSeconds));
    editor.priority = Number(read("schedule-priority", editor.priority));
    editor.enabled = $("schedule-enabled") ? $("schedule-enabled").checked : editor.enabled;
  }

  async function previewScheduleForm() {
    collectScheduleEditor();
    const editor = state.scheduleEditor;
    const resultEl = $("schedule-preview-result");
    const errorEl = $("schedule-form-error");
    errorEl.textContent = "";
    try {
      const data = await api("/api/schedules/preview", {
        method: "POST",
        body: { cron: editor.cron, timezone: editor.timezone, count: 5 },
      });
      state.schedulePreviewTimes = data.times || [];
      resultEl.innerHTML = state.schedulePreviewTimes.map((text) =>
        `<div>${esc(text)}</div>`).join("");
    } catch (e) {
      resultEl.textContent = "";
      errorEl.textContent = e.message;
    }
  }

  async function submitScheduleForm() {
    collectScheduleEditor();
    const editor = state.scheduleEditor;
    const errorEl = $("schedule-form-error");
    errorEl.textContent = "";
    const body = {
      name: editor.name,
      cron: editor.cron,
      timezone: editor.timezone,
      target_type: editor.targetType,
      target_id: editor.targetId,
      resume: editor.resume || "continue",
      busy_policy: editor.busyPolicy,
      misfire_policy: editor.misfirePolicy,
      grace_seconds: editor.graceSeconds,
      priority: editor.priority,
      enabled: editor.enabled,
    };
    if (editor.templateId) body.template_id = editor.templateId;
    else if (!editor.id) {
      errorEl.textContent = "请选择模板";
      return;
    }
    try {
      if (editor.id) {
        await api("/api/schedules/" + encodeURIComponent(editor.id), {
          method: "POST", body,
        });
      } else {
        await api("/api/schedules", { method: "POST", body });
      }
      toast("定时规则已保存");
      state.scheduleEditor = null;
      state.schedulePreviewTimes = [];
      await loadPlanData();
      renderPlansContent();
    } catch (e) {
      errorEl.textContent = e.message;
    }
  }

  function editorFromTemplate(template) {
    const plan = template.definition && template.definition.plan
      ? template.definition.plan : {};
    let steps = (plan.tasks || []).map((item) => {
      const appKey = item.app || plan.default_app || "";
      return {
        taskKey: appKey + "|" + item.task,
        params: Object.assign({}, item.params || {}),
      };
    }).filter((step) => taskByKey(step.taskKey));
    if (!steps.length && catalogTasks().length) {
      steps = [{ taskKey: catalogTasks()[0].key, params: {} }];
    }
    return {
      id: template.id,
      name: template.name,
      rounds: plan.rounds || 1,
      taskInterval: Number(plan.task_interval || 0),
      steps,
    };
  }

  // ------------------------------------------------------------ 事件
  async function handleMainClick(event) {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "view-screen") {
      openScreen(target.dataset.deviceId);
      return;
    }
    if (action === "close-screen") {
      clearScreen();
      renderDevices();
      return;
    }
    if (action === "start-live-screen") {
      startScreenLive();
      return;
    }
    if (action === "stop-live-screen") {
      stopScreenLive("");
      return;
    }
    if (action === "refresh-screen") {
      fetchScreenshot(state.screenDeviceId);
      return;
    }
    if (action === "fullscreen-screen") {
      const frame = $("screen-frame");
      if (frame && frame.requestFullscreen) {
        state.fullscreenPending = true;
        frame.requestFullscreen().then(() => {
          state.fullscreenPending = false;
        }).catch(() => {
          state.fullscreenPending = false;
          toast("当前浏览器不支持全屏");
        });
      } else {
        toast("当前浏览器不支持全屏");
      }
      return;
    }
    if (action === "save-screen") {
      if (!state.screenUrl) return;
      const link = document.createElement("a");
      link.href = state.screenUrl;
      const suffix = (state.screenCapturedAt || new Date().toISOString())
        .replace(/[^0-9A-Za-z]+/g, "-");
      link.download = "device-" + suffix + ".jpg";
      document.body.appendChild(link);
      link.click();
      link.remove();
      return;
    }
    if (action === "open-device-wizard") {
      try {
        await refreshAgents();
      } catch (e) {
        toast(e.message);
      }
      const online = state.agents.find((item) => item.status === "online");
      state.deviceWizard = {
        agentId: online ? online.id : (state.agents[0] ? state.agents[0].id : ""),
        address: "", name: "", pairAddress: "", pairPort: "", pairCode: "",
        error: "",
      };
      state.pairResult = null;
      renderDevices();
      return;
    }
    if (action === "close-device-wizard") {
      state.deviceWizard = null;
      state.pairResult = null;
      renderDevices();
      return;
    }
    if (action === "refresh-devices") {
      try {
        await refreshDevices();
        toast("设备状态已刷新");
      } catch (e) {
        toast(e.message);
      }
      return;
    }
    if (action === "toggle-device-pause") {
      const deviceId = target.dataset.deviceId;
      const paused = target.dataset.paused === "1";
      target.disabled = true;
      try {
        await api("/api/devices/" + encodeURIComponent(deviceId) + "/pause", {
          method: "POST",
          body: { paused, reason: paused ? "人工暂停派发" : "" },
        });
        toast(paused ? "已暂停派发，当前作业继续" : "已恢复派发");
        await refreshDevices();
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "edit-device-address") {
      const device = state.devices.find(
        (item) => item.id === target.dataset.deviceId);
      if (device) {
        state.deviceAddressEdit = {
          deviceId: device.id, address: device.address || "",
        };
        renderDevices();
      }
      return;
    }
    if (action === "cancel-device-address") {
      state.deviceAddressEdit = null;
      renderDevices();
      return;
    }
    if (action === "edit-device-name") {
      const device = state.devices.find(
        (item) => item.id === target.dataset.deviceId);
      if (device) {
        state.deviceNameEdit = {
          deviceId: device.id, name: device.name || "",
        };
        renderDevices();
      }
      return;
    }
    if (action === "cancel-device-name") {
      state.deviceNameEdit = null;
      renderDevices();
      return;
    }
    if (action === "load-more-jobs") {
      try {
        await loadMoreJobs();
      } catch (e) { toast(e.message); }
      return;
    }
    if (action === "delete-device") {
      const deviceId = target.dataset.deviceId;
      const device = state.devices.find((item) => item.id === deviceId);
      const label = device ? (device.name || device.id) : deviceId;
      if (!window.confirm(`确认删除设备「${label}」？删除后将从列表隐藏并停止派发，历史作业保留。`)) return;
      target.disabled = true;
      try {
        await api("/api/devices/" + encodeURIComponent(deviceId) + "/delete", {
          method: "POST", body: {},
        });
        toast("设备已删除");
        await refreshDevices();
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "restore-device") {
      const deviceId = target.dataset.deviceId;
      target.disabled = true;
      try {
        await api("/api/devices/" + encodeURIComponent(deviceId) + "/restore", {
          method: "POST", body: {},
        });
        toast("设备已恢复");
        await refreshDevices();
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "reconnect-device") {
      const deviceId = target.dataset.deviceId;
      target.disabled = true;
      try {
        const data = await api("/api/devices/" + encodeURIComponent(deviceId) + "/reconnect", {
          method: "POST", body: {},
        });
        const message = data.result && data.result.message
          ? data.result.message : (data.ok ? "已发起重新连接" : "重新连接失败");
        toast(message);
        await refreshDevices();
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "system-refresh") {
      await loadSystem();
      return;
    }
    if (action === "system-backup") {
      if (!window.confirm("立即生成一份数据库在线备份？")) return;
      target.disabled = true;
      try {
        const data = await api("/api/system/backup", {
          method: "POST", body: {},
        });
        toast(`已生成备份：${data.backup.name}`);
        await loadSystem();
      } catch (e) { toast(e.message); }
      finally { target.disabled = false; }
      return;
    }
    if (action === "plans-refresh") {
      await renderPlans();
      return;
    }
    if (action === "plans-tab") {
      state.plansTab = target.dataset.tab;
      saveUiState();
      state.templateEditor = null;
      state.groupEditor = null;
      state.scheduleEditor = null;
      state.schedulePreviewTimes = [];
      state.occurrencesScheduleId = null;
      state.templateSubmitId = null;
      renderPlansContent();
      const tabs = document.querySelectorAll("[data-action=plans-tab]");
      tabs.forEach((button) => button.classList.toggle(
        "active", button.dataset.tab === state.plansTab));
      return;
    }
    if (action === "template-new") {
      const first = catalogTasks()[0];
      state.templateEditor = {
        id: null, name: "", rounds: 1, taskInterval: 0,
        steps: [{ taskKey: first ? first.key : "", params: {} }],
      };
      state.templateSubmitId = null;
      renderPlansContent();
      return;
    }
    if (action === "template-edit") {
      const template = state.templates.find(
        (item) => item.id === target.dataset.templateId);
      if (template) {
        state.templateEditor = editorFromTemplate(template);
        state.templateSubmitId = null;
        renderPlansContent();
      }
      return;
    }
    if (action === "template-cancel") {
      state.templateEditor = null;
      renderPlansContent();
      return;
    }
    if (action === "template-copy") {
      const templateId = target.dataset.templateId;
      target.disabled = true;
      try {
        const data = await api(
          "/api/templates/" + encodeURIComponent(templateId) + "/copy",
          { method: "POST", body: {} });
        toast(`已复制为「${data.template.name}」`);
        await loadPlanData();
        renderPlansContent();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "template-delete") {
      const templateId = target.dataset.templateId;
      const name = target.dataset.name || templateId;
      if (!window.confirm(`确认删除模板「${name}」？历史作业会保留计划快照。`)) return;
      target.disabled = true;
      try {
        await api(
          "/api/templates/" + encodeURIComponent(templateId) + "/delete",
          { method: "POST", body: {} });
        toast("模板已删除");
        if (state.templateEditor && state.templateEditor.id === templateId) {
          state.templateEditor = null;
        }
        if (state.templateSubmitId === templateId) state.templateSubmitId = null;
        await loadPlanData();
        renderPlansContent();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "template-add-step") {
      collectTemplateStepsFromDom();
      const first = catalogTasks()[0];
      state.templateEditor.steps.push({
        taskKey: first ? first.key : "", params: {},
      });
      renderPlansContent();
      return;
    }
    if (action === "template-remove-step") {
      collectTemplateStepsFromDom();
      const index = Number(target.dataset.index);
      if (state.templateEditor.steps.length > 1 && index >= 0) {
        state.templateEditor.steps.splice(index, 1);
        renderPlansContent();
      }
      return;
    }
    if (action === "template-submit-open") {
      state.templateSubmitId = target.dataset.templateId;
      state.templateSubmitKey = newKey();
      state.templateEditor = null;
      renderPlansContent();
      return;
    }
    if (action === "template-submit-cancel") {
      state.templateSubmitId = null;
      state.templateSubmitKey = null;
      renderPlansContent();
      return;
    }
    if (action === "group-new") {
      state.groupEditor = { id: null, name: "", deviceIds: [] };
      renderPlansContent();
      return;
    }
    if (action === "group-edit") {
      const group = state.groups.find(
        (item) => item.id === target.dataset.groupId);
      if (group) {
        state.groupEditor = {
          id: group.id, name: group.name,
          deviceIds: group.device_ids.slice(),
        };
        renderPlansContent();
      }
      return;
    }
    if (action === "group-cancel") {
      state.groupEditor = null;
      renderPlansContent();
      return;
    }
    if (action === "group-delete") {
      const groupId = target.dataset.groupId;
      const name = target.dataset.name || groupId;
      if (!window.confirm(`确认删除设备组「${name}」？成员设备本身不会被删除。`)) return;
      target.disabled = true;
      try {
        await api(
          "/api/groups/" + encodeURIComponent(groupId) + "/delete",
          { method: "POST", body: {} });
        toast("设备组已删除");
        if (state.groupEditor && state.groupEditor.id === groupId) {
          state.groupEditor = null;
        }
        await loadPlanData();
        renderPlansContent();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "schedule-new") {
      const firstTemplate = state.templates[0];
      const firstDevice = state.devices[0];
      const firstGroup = state.groups[0];
      const targetType = firstDevice ? "device" : "group";
      state.scheduleEditor = {
        id: null, name: "",
        templateId: firstTemplate ? firstTemplate.id : "",
        targetType,
        targetId: targetType === "device"
          ? (firstDevice ? firstDevice.id : "")
          : (firstGroup ? firstGroup.id : ""),
        cron: "0 8 * * *", timezone: "Asia/Shanghai",
        resume: "continue", busyPolicy: "skip", misfirePolicy: "skip",
        graceSeconds: 300, priority: 0, enabled: true,
      };
      state.schedulePreviewTimes = [];
      renderPlansContent();
      return;
    }
    if (action === "schedule-edit") {
      const schedule = state.schedules.find(
        (item) => item.id === target.dataset.scheduleId);
      if (schedule) {
        state.scheduleEditor = {
          id: schedule.id, name: schedule.name,
          templateId: schedule.template_id || "",
          targetType: schedule.target_type,
          targetId: schedule.target_id,
          cron: schedule.cron, timezone: schedule.timezone,
          resume: schedule.resume || "continue",
          busyPolicy: schedule.busy_policy,
          misfirePolicy: schedule.misfire_policy,
          graceSeconds: schedule.grace_seconds,
          priority: schedule.priority,
          enabled: Boolean(schedule.enabled),
        };
        state.schedulePreviewTimes = [];
        renderPlansContent();
      }
      return;
    }
    if (action === "schedule-cancel") {
      state.scheduleEditor = null;
      state.schedulePreviewTimes = [];
      renderPlansContent();
      return;
    }
    if (action === "schedule-preview") {
      await previewScheduleForm();
      return;
    }
    if (action === "schedule-toggle") {
      const schedule = state.schedules.find(
        (item) => item.id === target.dataset.scheduleId);
      if (!schedule) return;
      target.disabled = true;
      try {
        await api("/api/schedules/" + encodeURIComponent(schedule.id), {
          method: "POST", body: { enabled: !schedule.enabled },
        });
        toast(schedule.enabled ? "已停用规则" : "已启用规则");
        await loadPlanData();
        renderPlansContent();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "schedule-delete") {
      const scheduleId = target.dataset.scheduleId;
      const name = target.dataset.name || scheduleId;
      if (!window.confirm(`确认删除定时规则「${name}」？历史触发记录会保留。`)) return;
      target.disabled = true;
      try {
        await api(
          "/api/schedules/" + encodeURIComponent(scheduleId) + "/delete",
          { method: "POST", body: {} });
        toast("定时规则已删除");
        if (state.scheduleEditor && state.scheduleEditor.id === scheduleId) {
          state.scheduleEditor = null;
        }
        if (state.occurrencesScheduleId === scheduleId) {
          state.occurrencesScheduleId = null;
          state.scheduleOccurrences = null;
        }
        await loadPlanData();
        renderPlansContent();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "schedule-occurrences") {
      const scheduleId = target.dataset.scheduleId;
      try {
        const data = await api(
          "/api/schedules/" + encodeURIComponent(scheduleId) +
          "/occurrences?limit=50");
        state.occurrencesScheduleId = scheduleId;
        state.scheduleOccurrences = data.occurrences || [];
        renderPlansContent();
      } catch (e) { toast(e.message); }
      return;
    }
    if (action === "schedule-occurrences-close") {
      state.occurrencesScheduleId = null;
      state.scheduleOccurrences = null;
      renderPlansContent();
      return;
    }
    if (action === "user-password-open") {
      state.userPasswordEdit = target.dataset.username || null;
      renderUsers();
      return;
    }
    if (action === "user-password-cancel") {
      state.userPasswordEdit = null;
      renderUsers();
      return;
    }
    if (action === "user-kick") {
      const username = target.dataset.username || "";
      if (!window.confirm(`确认让用户「${username}」的所有登录会话失效？`)) return;
      target.disabled = true;
      try {
        const data = await api(
          "/api/users/" + encodeURIComponent(username) + "/kick",
          { method: "POST", body: {} });
        const revoked = data.result ? data.result.revoked : 0;
        toast(`已踢下线，失效 ${revoked} 个会话`);
        if (state.user && username === state.user.username) {
          showLogin();
        } else {
          await refreshUsers();
        }
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "set-run-filter") {
      state.runFilter = target.dataset.filter || "all";
      saveUiState();
      renderRunsList();
      return;
    }
    if (action === "refresh-view") {
      try {
        await Promise.all([
          refreshJobs(),
          refreshDevices(!(state.view === "devices" && state.screenLive &&
            state.screenDeviceId)),
          refreshUsers(),
        ]);
        if (state.view === "stats") {
          state.statsDay = null;
          state.statsLastFetch = 0;
          await refreshStats();
        }
        if (state.selectedJobId) {
          await refreshJobDetail();
          await refreshLogs();
        }
      } catch (e) { toast(e.message); }
      return;
    }
    if (action === "stats-prev-day" || action === "stats-next-day") {
      const current = state.statsDay ||
        (state.statsData && state.statsData.day);
      if (!current) return;
      state.statsDay = statsShiftDay(
        current, action === "stats-prev-day" ? -1 : 1);
      state.statsLastFetch = 0;
      try { await refreshStats(); } catch (e) { toast(e.message); }
      return;
    }
    if (action === "stats-today") {
      state.statsDay = null;
      state.statsLastFetch = 0;
      try { await refreshStats(); } catch (e) { toast(e.message); }
      return;
    }
    if (action === "stats-collect") {
      if (state.incomeCollecting) return;
      state.incomeCollecting = true;
      renderStats();
      try {
        const data = await api("/api/income/collect", {
          method: "POST", body: {},
        });
        const count = data.count || 0;
        const skipped = (data.skipped || []).length;
        if (count) {
          toast(`已提交 ${count} 台设备的余额采集` +
            (skipped ? `，${skipped} 台跳过` : ""));
          waitForIncomeJobs((data.jobs || []).map((job) => job.id));
        } else {
          toast(skipped
            ? `没有可采集的设备（${skipped} 台跳过：设备忙或已有待执行快照）`
            : "没有可采集的设备");
        }
      } catch (e) { toast(e.message); }
      finally {
        state.incomeCollecting = false;
        if (state.view === "stats") renderStats();
      }
      return;
    }
    if (action === "stats-refresh") {
      // 统计页刷新始终拉取当天数据，不沿用之前选择的日期。
      state.statsDay = null;
      state.statsLastFetch = 0;
      try {
        await refreshStats();
        toast("已刷新");
      } catch (e) { toast(e.message); }
      return;
    }
    if (action === "stats-cell") {
      state.statsSelected = {
        deviceId: target.dataset.device,
        app: target.dataset.app,
        task: target.dataset.task,
      };
      updateStatsMatrixSelection();
      try { await refreshStatsRecords(); }
      catch (e) { state.statsRecords = []; toast(e.message); }
      renderStatsDetail();
      return;
    }
    if (action === "stats-open-job") {
      const jobId = target.dataset.jobId;
      if (jobId) openJob(jobId);
      return;
    }
    if (action === "stats-resubmit") {
      const sel = state.statsSelected;
      const data = state.statsData;
      if (!sel || !data) return;
      const device = (data.devices || []).find((d) => d.id === sel.deviceId);
      const app = (data.apps || []).find((a) => a.key === sel.app);
      const task = app && (app.tasks || []).find((t) => t.key === sel.task);
      if (!device || !app || !task) return;
      const latest = (state.statsRecords || [])[0];
      const params = latest && latest.params && typeof latest.params === "object"
        ? latest.params : {};
      const paramText = Object.keys(params).length
        ? JSON.stringify(params) : "任务默认参数";
      if (!window.confirm(
        `确认在设备「${device.name}」重新提交任务「${app.label} / ${task.label}」？\n参数：${paramText}`)) {
        return;
      }
      target.disabled = true;
      try {
        const submit = (bodyParams) => api("/api/jobs", {
          method: "POST",
          idempotencyKey: newKey(),
          body: {
            device_id: sel.deviceId,
            tasks: [{ app: sel.app, task: sel.task, params: bodyParams }],
          },
        });
        try {
          await submit(params);
        } catch (e) {
          if (Object.keys(params).length && e.code === "invalid_params") {
            await submit({});
          } else {
            throw e;
          }
        }
        toast("已提交到队列");
        refreshJobs().catch(() => {});
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "submit-device") {
      state.prefDevice = target.dataset.deviceId || "";
      state.view = "tasks";
      saveUiState();
      updateNav();
      renderTasks();
      return;
    }
    if (action === "open-job") {
      openJob(target.dataset.jobId);
      return;
    }
    if (action === "back-runs") {
      closeJob();
      return;
    }
    if (action === "select-log") {
      const attemptId = target.dataset.attemptId;
      if (attemptId && attemptId !== state.logAttemptId) {
        state.logAttemptId = attemptId;
        state.logCursor = 0;
        state.logEntries = [];
        state.logGaps = [];
        renderLogs(true);
        try { await refreshLogs(); } catch (e) { toast(e.message); }
      }
      return;
    }
    if (action === "cancel-job") {
      if (!window.confirm("确认取消这个作业？已经发生的操作不会回滚。")) return;
      target.disabled = true;
      try {
        await api("/api/jobs/" + encodeURIComponent(state.selectedJobId) + "/cancel", { method: "POST" });
        toast("已发送取消请求");
        await refreshJobDetail();
        await refreshLogs();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "retry-job") {
      target.disabled = true;
      try {
        await api("/api/jobs/" + encodeURIComponent(state.selectedJobId) + "/retry", { method: "POST" });
        toast("已重新排队");
        await refreshJobDetail();
      } catch (e) { toast(e.message); target.disabled = false; }
      return;
    }
    if (action === "resolve-job") {
      const decision = target.dataset.decision;
      const labels = {
        complete: "确认标记为完成？",
        requeue: "确认手机上未执行，并重新排队？",
        abandon: "确认放弃这个作业？",
      };
      const noteEl = $("resolve-note");
      const note = noteEl ? noteEl.value : "";
      if (!window.confirm(labels[decision] || "确认处理？")) return;
      target.disabled = true;
      try {
        await api("/api/jobs/" + encodeURIComponent(state.selectedJobId) + "/resolve", {
          method: "POST",
          body: { decision, note },
        });
        state.resolveNote = "";
        toast("已处理");
        await refreshJobDetail();
        await refreshJobs();
      } catch (e) { toast(e.message); target.disabled = false; }
    }
  }

  async function handleMainChange(event) {
    const target = event.target;
    if (target.id === "task-select") {
      state.selectedTaskKey = target.value;
      renderTaskForm();
    } else if (target.id === "show-archived-devices") {
      state.showArchivedDevices = target.checked;
      target.blur();
      refreshDevices().catch((e) => toast(e.message));
    } else if (target.id === "resolve-note") {
      state.resolveNote = target.value;
    } else if (target.matches && target.matches("[data-template-task]")) {
      const container = target.closest("[data-template-step]");
      if (container && state.templateEditor) {
        collectTemplateStepsFromDom();
        const index = Number(container.dataset.templateStep);
        if (state.templateEditor.steps[index]) {
          state.templateEditor.steps[index].taskKey = target.value;
          state.templateEditor.steps[index].params = {};
          renderPlansContent();
        }
      }
    } else if (target.id === "schedule-target-type") {
      if (state.scheduleEditor) {
        collectScheduleEditor();
        state.scheduleEditor.targetType = target.value;
        const select = $("schedule-target");
        if (select) {
          select.innerHTML = scheduleTargetOptions(target.value, "");
          state.scheduleEditor.targetId = select.value;
        }
      }
    }
  }

  async function handleMainSubmit(event) {
    if (event.target.id === "task-form") {
      event.preventDefault();
      await submitTask(event.target);
    } else if (event.target.id === "template-form") {
      event.preventDefault();
      await submitTemplateForm();
    } else if (event.target.id === "template-submit-form") {
      event.preventDefault();
      await submitTemplateTargets();
    } else if (event.target.id === "group-form") {
      event.preventDefault();
      await submitGroupForm();
    } else if (event.target.id === "schedule-form") {
      event.preventDefault();
      await submitScheduleForm();
    } else if (event.target.id === "device-wizard-form") {
      event.preventDefault();
      await submitDeviceWizard(event.target);
    } else if (event.target.id === "device-pair-form") {
      event.preventDefault();
      await submitDevicePair(event.target);
    } else if (event.target.id === "device-address-form") {
      event.preventDefault();
      await submitDeviceAddress(event.target);
    } else if (event.target.id === "device-name-form") {
      event.preventDefault();
      await submitDeviceName(event.target);
    } else if (event.target.id === "user-create-form") {
      event.preventDefault();
      await submitUserCreate(event.target);
    } else if (event.target.id === "user-password-form") {
      event.preventDefault();
      await submitUserPassword(event.target);
    }
  }

  async function submitDeviceWizard(form) {
    const wizard = state.deviceWizard || {};
    const agentId = (form.querySelector("[name=agent_id]") || {}).value || "";
    const address = ((form.querySelector("[name=address]") || {}).value || "").trim();
    const name = ((form.querySelector("[name=name]") || {}).value || "").trim();
    wizard.agentId = agentId;
    wizard.address = address;
    wizard.name = name;
    wizard.error = "";
    state.deviceWizard = wizard;
    if (!agentId) {
      wizard.error = "请选择所属代理";
      renderDevices();
      return;
    }
    if (!address) {
      wizard.error = "请填写设备连接地址";
      renderDevices();
      return;
    }
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      const data = await api("/api/devices/register", {
        method: "POST",
        body: { agent_id: agentId, address, name },
      });
      const detail = data.result && data.result.message
        ? data.result.message : "";
      toast("已登记地址，等待设备上报" + (detail ? "：" + detail : ""));
      if (!wizard.pairAddress) wizard.pairAddress = address.split(":")[0];
      renderDevices();
      await refreshDevices();
    } catch (e) {
      wizard.error = e.message;
      renderDevices();
    }
  }

  async function submitDevicePair(form) {
    const wizard = state.deviceWizard || {};
    const agentId = wizard.agentId ||
      ((form.querySelector("[name=agent_id]") || {}).value || "");
    const address = ((form.querySelector("[name=pair_address]") || {}).value || "").trim();
    const portText = ((form.querySelector("[name=pairing_port]") || {}).value || "").trim();
    const code = ((form.querySelector("[name=pairing_code]") || {}).value || "").trim();
    wizard.pairAddress = address;
    wizard.pairPort = portText;
    wizard.pairCode = code;
    state.deviceWizard = wizard;
    if (!agentId) {
      toast("请先在上方选择所属代理");
      return;
    }
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      const data = await api("/api/devices/pair", {
        method: "POST",
        body: {
          agent_id: agentId, address, pairing_port: Number(portText),
          pairing_code: code,
        },
      });
      state.pairResult = data.pairing || null;
      const result = state.pairResult || {};
      toast(PAIR_LABELS[result.code] || (result.ok ? "配对成功" : "配对失败"));
    } catch (e) {
      state.pairResult = { ok: false, code: "request_failed", message: e.message };
      toast(e.message);
    }
    renderDevices();
  }

  async function submitDeviceAddress(form) {
    const deviceId = form.dataset.deviceId || "";
    const address = ((form.querySelector("[name=address]") || {}).value || "").trim();
    if (!address) {
      toast("请填写新的设备地址");
      return;
    }
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      await api("/api/devices/" + encodeURIComponent(deviceId) + "/address", {
        method: "POST", body: { address },
      });
      state.deviceAddressEdit = null;
      toast("已提交地址修改，等待设备按新地址上报");
      renderDevices();
      await refreshDevices();
    } catch (e) {
      toast(e.message);
      if (button) button.disabled = false;
    }
  }

  async function submitDeviceName(form) {
    const deviceId = form.dataset.deviceId || "";
    const name = ((form.querySelector("[name=name]") || {}).value || "").trim();
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      await api("/api/devices/" + encodeURIComponent(deviceId) + "/name", {
        method: "POST", body: { name },
      });
      state.deviceNameEdit = null;
      toast(name ? "设备名称已保存" : "已恢复代理上报的设备名");
      renderDevices();
      await refreshDevices();
    } catch (e) {
      toast(e.message);
      if (button) button.disabled = false;
    }
  }

  async function submitUserCreate(form) {
    const errorEl = $("user-create-error");
    errorEl.textContent = "";
    const username = ((form.querySelector("[name=username]") || {}).value || "").trim();
    const password = (form.querySelector("[name=password]") || {}).value || "";
    if (!username) { errorEl.textContent = "请填写用户名"; return; }
    if (!password) { errorEl.textContent = "请填写密码"; return; }
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      await api("/api/users", {
        method: "POST", body: { username, password },
      });
      toast("用户已创建");
      form.reset();
      await refreshUsers();
    } catch (e) {
      errorEl.textContent = e.message;
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function submitUserPassword(form) {
    const username = form.dataset.username || "";
    const password = (form.querySelector("[name=password]") || {}).value || "";
    if (!password) { toast("请输入新密码"); return; }
    if (!window.confirm(`确认重置用户「${username}」的密码？该用户所有登录会失效。`)) return;
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try {
      await api("/api/users/" + encodeURIComponent(username) + "/password", {
        method: "POST", body: { password },
      });
      toast("密码已重置");
      state.userPasswordEdit = null;
      if (state.user && username === state.user.username) {
        showLogin();
      } else {
        await refreshUsers();
      }
    } catch (e) {
      toast(e.message);
      if (button) button.disabled = false;
    }
  }

  // ------------------------------------------------------------ 统计页
  const STATS_PHONE_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4.5" y="1.75" width="7" height="12.5" rx="2" fill="none" stroke="currentColor" stroke-width="1.25"/><path d="M7 12.1h2" stroke="currentColor" stroke-width="1.25" stroke-linecap="round"/></svg>';
  const STATS_RESUBMIT_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M12.9 8a4.9 4.9 0 11-1.55-3.57" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M13.1 2.6v3.1H10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M7 5.9l3.1 2.1L7 10.1z" fill="currentColor"/></svg>';
  const STATS_EXTERNAL_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6.2 3.8h6v6M12.2 3.8L4.2 11.8" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const STATS_INFO_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M8 7.2v3.4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/><circle cx="8" cy="5.2" r=".8" fill="currentColor"/></svg>';
  const STATS_COLLECT_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13 8a5 5 0 11-1.5-3.55" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M13.2 2.7v3.1h-3.1" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="8" cy="8" r="2.1" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>';

  function statsShiftDay(day, delta) {
    const parts = String(day || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return day;
    const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + delta));
    const y = date.getUTCFullYear();
    const m = String(date.getUTCMonth() + 1).padStart(2, "0");
    const d = String(date.getUTCDate()).padStart(2, "0");
    return y + "-" + m + "-" + d;
  }

  function statsYuan(value) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(2) : "—";
  }

  function statsClock(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    return d.toLocaleTimeString("zh-CN", { hour12: false });
  }

  function statsDuration(start, end) {
    const s = new Date(start).getTime();
    const e = new Date(end).getTime();
    if (!Number.isFinite(s) || !Number.isFinite(e) || e < s) return "";
    const sec = Math.round((e - s) / 1000);
    if (sec < 60) return sec + "秒";
    const min = Math.floor(sec / 60);
    const rest = sec % 60;
    if (min < 60) return min + "分" + String(rest).padStart(2, "0") + "秒";
    return Math.floor(min / 60) + "时" + (min % 60) + "分";
  }

  function statsOutcomeCategory(outcome) {
    if (outcome === "done") return "done";
    if (STATS_FAILED_OUTCOMES.includes(outcome)) return "failed";
    return "other";
  }

  function statsSourceLabel(source) {
    return { manual: "手动", schedule: "定时", retry: "重试" }[source] || source || "";
  }

  function statsAppClass(key) {
    return key === "kuaishou" ? "ks" : key === "hema" ? "hm" : "";
  }

  function statsTasks(data) {
    const list = [];
    if (!data) return list;
    (data.apps || []).forEach((app) => {
      (app.tasks || []).forEach((task) => list.push({ app, task }));
    });
    return list;
  }

  function ensureStatsSelection() {
    const data = state.statsData;
    if (!data) {
      state.statsSelected = null;
      return;
    }
    const devices = data.devices || [];
    const tasks = statsTasks(data);
    const sel = state.statsSelected;
    const valid = sel && devices.some((d) => d.id === sel.deviceId) &&
      tasks.some((t) => t.app.key === sel.app && t.task.key === sel.task);
    if (valid) return;
    if (devices.length && tasks.length) {
      state.statsSelected = {
        deviceId: devices[0].id,
        app: tasks[0].app.key,
        task: tasks[0].task.key,
      };
    } else {
      state.statsSelected = null;
    }
  }

  function statsCurrentDay() {
    return state.statsDay || (state.statsData && state.statsData.day) || "";
  }

  async function refreshStatsRecords() {
    const sel = state.statsSelected;
    const day = statsCurrentDay();
    if (!sel || !day) {
      state.statsRecords = [];
      return;
    }
    const params = new URLSearchParams({
      day,
      device_id: sel.deviceId,
      app: sel.app,
      task: sel.task,
    });
    const data = await api("/api/task-records?" + params.toString());
    state.statsRecords = data.records || [];
  }

  async function waitForIncomeJobs(jobIds) {
    const pending = new Set((jobIds || []).filter(Boolean));
    const terminal = ["succeeded", "failed", "cancelled"];
    const deadline = Date.now() + 120000;
    while (pending.size && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      for (const id of Array.from(pending)) {
        try {
          const data = await api("/api/jobs/" + encodeURIComponent(id));
          const status = data.job && data.job.status;
          if (terminal.includes(status)) pending.delete(id);
        } catch (e) { pending.delete(id); }
      }
    }
    if (state.view === "stats") {
      state.statsLastFetch = 0;
      try { await refreshStats(); } catch (e) {}
    }
  }

  async function refreshStats() {
    if (state.view !== "stats") return;
    // statsDay 为 null 表示「今天」：请求不带 day，由服务端按当前自然日
    // 返回，跨零点轮询刷新也会自动切到新的一天。
    const query = state.statsDay
      ? "?day=" + encodeURIComponent(state.statsDay) : "";
    const data = await api("/api/task-status" + query);
    state.statsData = data;
    const income = await api(
      "/api/income?day=" + encodeURIComponent(data.day));
    state.statsIncome = income;
    ensureStatsSelection();
    await refreshStatsRecords();
    state.statsLastFetch = Date.now();
    if (state.view === "stats" && !isEditingMain()) renderStats();
  }

  function statsDetailHtml() {
    const data = state.statsData;
    if (!data || !state.statsSelected) {
      return `<div class="stats-empty">${STATS_PHONE_ICON}<span>请选择设备与任务</span></div>`;
    }
    const { deviceId, app: appKey, task: taskKey } = state.statsSelected;
    const device = (data.devices || []).find((d) => d.id === deviceId);
    const app = (data.apps || []).find((a) => a.key === appKey);
    const task = app && (app.tasks || []).find((t) => t.key === taskKey);
    if (!device || !app || !task) {
      return `<div class="stats-empty">${STATS_PHONE_ICON}<span>请选择设备与任务</span></div>`;
    }
    const cell = (device.cells || {})[appKey + ":" + taskKey] || { state: "notrun" };
    const stateLabel = STATS_STATE_LABELS[cell.state] || cell.state;
    const records = state.statsRecords || [];
    let doneCount = 0;
    let failCount = 0;
    let otherCount = 0;
    records.forEach((record) => {
      const cat = statsOutcomeCategory(record.outcome);
      if (cat === "done") doneCount += 1;
      else if (cat === "failed") failCount += 1;
      else otherCount += 1;
    });

    let recordsHtml = "";
    if (!records.length) {
      recordsHtml = `<div class="stats-empty">${STATS_PHONE_ICON}<span>${esc(state.statsDay || data.day)} 无记录</span></div>`;
    } else {
      recordsHtml = records.map((record) => {
        const cat = statsOutcomeCategory(record.outcome);
        const duration = statsDuration(record.started_at, record.finished_at);
        let evidence = "";
        if (record.evidence && typeof record.evidence === "object" &&
            Object.keys(record.evidence).length) {
          let text = JSON.stringify(record.evidence);
          if (text.length > 90) text = text.slice(0, 89) + "…";
          evidence = `<span class="stats-evidence" title="${esc(JSON.stringify(record.evidence))}">${esc(text)}</span>`;
        }
        return `
          <article class="stats-record">
            <div class="stats-record-top">
              <span class="stats-outcome-dot ${cat}"></span>
              <span class="stats-record-outcome">${esc(STATS_OUTCOME_LABELS[record.outcome] || record.outcome)}</span>
              <span class="stats-record-time">${esc(statsClock(record.started_at))}</span>
              <span class="stats-record-dur">${esc(duration)}</span>
              <button type="button" class="stats-link-btn stats-record-job" data-action="stats-open-job" data-job-id="${esc(record.job_id)}" title="打开作业详情">${esc(record.job_id)}${STATS_EXTERNAL_ICON}</button>
            </div>
            <div class="stats-record-reason">${esc(record.reason || "")}</div>
            ${record.error ? `<div class="stats-record-error">${esc(record.error)}</div>` : ""}
            <div class="stats-record-foot">
              <span>${esc(statsSourceLabel(record.source))}</span>
              <span class="row-sub-inline">${esc(record.attempt_id || "")}</span>
              ${evidence}
            </div>
          </article>`;
      }).join("");
    }

    return `
      <div class="stats-detail-head">
        <div class="stats-detail-title">
          <span class="stats-detail-device">${STATS_PHONE_ICON}${esc(device.name)}</span>
          <span class="stats-detail-task">${esc(task.label)}</span>
          <span class="stats-detail-meta">
            <span class="stats-state-badge"><span class="stats-state-dot ${esc(cell.state)}"></span>${esc(stateLabel)}</span>
            <span>·</span>
            <span>${esc(app.label)}</span>
            <span class="row-sub-inline">${esc(appKey)}/${esc(taskKey)}</span>
          </span>
        </div>
        <button type="button" class="stats-icon-btn" data-action="stats-resubmit" title="${device.blocked ? "设备被结果未知作业封锁，请先处理" : "重新提交任务"}" aria-label="重新提交任务"${device.blocked ? " disabled" : ""}>${STATS_RESUBMIT_ICON}</button>
      </div>
      <div class="stats-mini">
        <div class="stats-mini-item"><div class="k">记录</div><div class="v">${records.length}</div></div>
        <div class="stats-mini-item good"><div class="k">完成</div><div class="v">${doneCount}</div></div>
        <div class="stats-mini-item bad"><div class="k">失败</div><div class="v">${failCount}</div></div>
        <div class="stats-mini-item"><div class="k">无效</div><div class="v">${otherCount}</div></div>
      </div>
      <div class="stats-records">${recordsHtml}</div>`;
  }

  function renderStatsDetail() {
    const el = $("stats-detail");
    if (el) el.innerHTML = statsDetailHtml();
  }

  function updateStatsMatrixSelection() {
    const sel = state.statsSelected;
    document.querySelectorAll(".stats-cell-btn").forEach((button) => {
      const active = Boolean(sel) && button.dataset.device === sel.deviceId &&
        button.dataset.app === sel.app && button.dataset.task === sel.task;
      button.classList.toggle("selected", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function statsMatrixHtml(data, income) {
    const devices = data.devices || [];
    const incomeByDevice = {};
    ((income && income.devices) || []).forEach((item) => {
      const map = {};
      (item.apps || []).forEach((entry) => { map[entry.app] = entry; });
      incomeByDevice[item.id] = map;
    });
    let html = "<thead><tr>";
    html += `<th class="corner" scope="col"><span class="stats-corner-inner">${STATS_PHONE_ICON}设备</span></th>`;
    devices.forEach((device) => {
      const online = device.connection_status === "online";
      html += `<th class="stats-device-th" scope="col" title="${esc(device.name)}"><span class="stats-dev-head"><span class="stats-online-dot${online ? "" : " off"}"></span><span class="stats-dev-name">${esc(device.name)}</span></span></th>`;
    });
    html += "</tr></thead>";

    html += '<tbody class="stats-summary-body">';
    const summaryRows = [
      {
        label: "成功/有效/执行",
        render: (device) => {
          const stats = device.stats || {};
          return `<td class="stats-summary-cell">${esc(stats.success ?? 0)}/${esc(stats.valid ?? 0)}/${esc(stats.executed ?? 0)}</td>`;
        },
      },
      {
        label: "成功率",
        render: (device) => {
          const rate = (device.stats || {}).success_rate;
          if (rate === null || rate === undefined) {
            return '<td class="stats-summary-cell stats-rate-none">—</td>';
          }
          const cls = Number(rate) === 1 ? "stats-rate-ok" : "stats-rate-bad";
          return `<td class="stats-summary-cell ${cls}">${(Number(rate) * 100).toFixed(1)}%</td>`;
        },
      },
    ];
    summaryRows.forEach((row) => {
      html += `<tr><th class="stats-summary-label" scope="row">${row.label}</th>`;
      devices.forEach((device) => { html += row.render(device); });
      html += "</tr>";
    });
    html += "</tbody><tbody>";

    (data.apps || []).forEach((app) => {
      html += `<tr class="stats-app-row"><th class="stats-app-label" scope="rowgroup">${esc(app.label)}<span class="stats-count">${(app.tasks || []).length}</span></th>`;
      devices.forEach((device) => {
        const cell = (incomeByDevice[device.id] || {})[app.key];
        if (!cell || cell.amount_yuan === null || cell.amount_yuan === undefined) {
          html += `<td class="stats-income-cell empty" title="${esc(app.label)} · ${esc(device.name)}：无快照">—</td>`;
          return;
        }
        const stale = cell.stale
          ? '<span class="stats-stale-dot" title="数据过期" aria-label="数据过期"></span>'
          : "";
        const title = `${app.label} · ${device.name} · ${fmtTime(cell.captured_at)}`;
        html += `<td class="stats-income-cell" title="${esc(title)}">¥${statsYuan(cell.amount_yuan)}${stale}</td>`;
      });
      html += "</tr>";
      (app.tasks || []).forEach((task) => {
        html += `<tr><th class="stats-task-head" scope="row" title="${esc(app.label)} · ${esc(task.label)}"><span class="stats-task-label">${esc(task.label)}</span></th>`;
        devices.forEach((device) => {
          const cell = (device.cells || {})[app.key + ":" + task.key] || { state: "notrun" };
          const selected = Boolean(state.statsSelected) &&
            state.statsSelected.deviceId === device.id &&
            state.statsSelected.app === app.key &&
            state.statsSelected.task === task.key;
          const title = `${device.name} · ${app.label} / ${task.label}：${STATS_STATE_LABELS[cell.state] || cell.state}`;
          html += `<td><button type="button" class="stats-cell-btn state-${esc(cell.state)}${selected ? " selected" : ""}" data-action="stats-cell" data-device="${esc(device.id)}" data-app="${esc(app.key)}" data-task="${esc(task.key)}" title="${esc(title)}" aria-label="${esc(title)}" aria-pressed="${selected ? "true" : "false"}"><span class="stats-cell-box"></span></button></td>`;
        });
        html += "</tr>";
      });
    });
    html += "</tbody>";
    return html;
  }

  function renderStats() {
    if (state.view !== "stats") return;
    const main = $("main");
    const data = state.statsData;
    if (!data) {
      main.innerHTML = `
        <div class="page-head">
          <h2>统计</h2>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="stats-refresh">刷新</button>
        </div>
        <div class="card empty">加载中…</div>`;
      return;
    }
    const income = state.statsIncome || {};
    const summary = income.summary || {};
    const incomeApps = income.apps || data.apps || [];
    const day = state.statsDay || data.day;
    const overview = `
      <section class="stats-overview" aria-label="整体收益">
        <div class="stats-overview-main">
          <span class="stats-overview-label">整体收益
            <span class="stats-info" title="账户金币余额快照折算人民币；快手极速版 10000 金币 = 1 元，河马剧场 33000 金币 = 1 元；每日汇总取当日每设备每 APP 最新快照" aria-label="收益口径说明">${STATS_INFO_ICON}</span>
          </span>
          <strong class="stats-overview-value">¥${statsYuan(summary.total_yuan)}</strong>
          <span class="stats-overview-date" title="当日所有设备最新快照中的最后统计时间（精确到秒）">最后统计 ${summary.latest_captured_at ? esc(fmtTime(summary.latest_captured_at)) : "—"}</span>
        </div>
        <div class="stats-overview-actions">
          <div class="stats-overview-split">
            ${incomeApps.map((app) => `
              <span class="stats-overview-app">
                <span class="stats-app-sw ${statsAppClass(app.key)}"></span>${esc(app.label)}
                <b>¥${statsYuan((summary.by_app || {})[app.key])}</b>
              </span>`).join("")}
          </div>
          <button type="button" class="stats-icon-btn" data-action="stats-collect" title="${state.incomeCollecting ? "正在采集余额…" : "采集余额（读取各设备当前金币余额）"}" aria-label="采集余额"${state.incomeCollecting ? " disabled" : ""}>${STATS_COLLECT_ICON}</button>
        </div>
      </section>`;

    main.innerHTML = `
      <div class="page-head">
        <h2>统计</h2>
        <span class="spacer"></span>
        <div class="stats-date-picker" role="group" aria-label="选择日期" title="自然日 00:00–24:00 · ${esc(data.timezone || "")}">
          <button type="button" data-action="stats-prev-day" aria-label="前一天" title="前一天">‹</button>
          <span class="stats-date-label">${esc(day)}</span>
          <button type="button" data-action="stats-next-day" aria-label="后一天" title="后一天">›</button>
        </div>
        <button type="button" class="small" data-action="stats-today">今天</button>
        <button type="button" class="small" data-action="stats-refresh">刷新</button>
      </div>
      ${overview}
      <div class="stats-layout">
        <section class="stats-card" aria-label="任务矩阵">
          <div class="stats-card-head">
            <h3>
              <svg viewBox="0 0 16 16" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.25"><rect x="2" y="2.4" width="12" height="11.2" rx="2"/><path d="M2 6h12M6.2 6v7.6M10.2 6v7.6"/></g></svg>
              任务矩阵
              <span class="stats-info" title="成功/有效/执行：成功任务数 / 有效任务数（完成 + 失败）/ 执行任务数（当天有记录的任务数）；成功率 = 成功 / 有效，100% 绿色，其余红色" aria-label="统计口径说明">${STATS_INFO_ICON}</span>
            </h3>
            <div class="stats-legend" aria-label="状态图例">
              <span class="stats-legend-item"><span class="stats-legend-box done"></span>完成</span>
              <span class="stats-legend-item"><span class="stats-legend-box failed"></span>失败</span>
              <span class="stats-legend-item"><span class="stats-legend-box invalid"></span>无效</span>
              <span class="stats-legend-item"><span class="stats-legend-box notrun"></span>未执行</span>
            </div>
          </div>
          <div class="stats-matrix-scroll" tabindex="0" aria-label="任务状态矩阵，可横向与纵向滚动">
            <table class="stats-matrix">${statsMatrixHtml(data, income)}</table>
          </div>
        </section>
        <aside class="stats-card stats-detail" id="stats-detail" aria-label="任务详情">${statsDetailHtml()}</aside>
      </div>`;
  }

  const VIEW_META = {
    devices: { group: "工作", label: "设备" },
    tasks: { group: "工作", label: "任务" },
    runs: { group: "工作", label: "运行" },
    pending: { group: "工作", label: "待处理" },
    stats: { group: "工作", label: "统计" },
    plans: { group: "配置", label: "计划" },
    users: { group: "配置", label: "用户" },
    system: { group: "配置", label: "系统" },
  };

  function updateNav() {
    const meta = VIEW_META[state.view] || VIEW_META.devices;
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.classList.toggle("active", button.dataset.view === state.view);
    });
    const crumb = $("crumb");
    if (crumb) {
      crumb.innerHTML = `<span>${esc(meta.group)}</span><i>/</i><b>${esc(meta.label)}</b>`;
    }
    // 「更多」在小屏替代三个配置页：当前页在其中时，它自己也亮起
    const more = document.querySelector(".nav-more");
    if (more) {
      const inside = Boolean(more.querySelector(
        `[data-view="${state.view}"]`));
      more.classList.toggle("active", inside);
      more.open = false;
    }
  }

  function setView(view) {
    state.view = view;
    if (view !== "runs") state.selectedJobId = null;
    if (view !== "devices") clearScreen();
    saveUiState();
    updateNav();
    if (view === "devices") {
      renderDevices();
      refreshDevices().catch(() => {});
    } else if (view === "tasks") {
      renderTasks();
    } else if (view === "runs") {
      renderRuns();
      refreshJobs().catch(() => {});
    } else if (view === "pending") {
      renderPending();
      refreshJobs().catch(() => {});
    } else if (view === "stats") {
      // 进入统计页默认展示当天数据。
      state.statsDay = null;
      renderStats();
      state.statsLastFetch = 0;
      refreshStats().catch((e) => toast(e.message));
    } else if (view === "plans") {
      renderPlans();
    } else if (view === "users") {
      renderUsers();
      refreshUsers().catch(() => {});
    } else if (view === "system") {
      renderSystem();
      loadSystem();
    }
  }

  async function poll() {
    if (!state.user || document.hidden || state.polling) return;
    state.polling = true;
    try {
      await refreshJobs();
      if (state.view === "devices") {
        await refreshDevices(
          !state.screenDeviceId && !state.fullscreenPending &&
          !document.fullscreenElement);
      }
      if (state.view === "devices" && state.screenDeviceId &&
          !state.screenLive && !state.screenLoading &&
          Date.now() - state.screenLastFetch >= 2000) {
        await fetchScreenshot(state.screenDeviceId);
      }
      if (state.view === "runs" && state.selectedJobId) {
        await refreshJobDetail();
        await refreshLogs();
      }
      if (state.view === "users") {
        await refreshUsers();
      }
      if (state.view === "stats" &&
          Date.now() - state.statsLastFetch >= 10000) {
        await refreshStats();
      }
      setOnline(true);
    } catch (e) {
      if (!e.status) setOnline(false);
    } finally {
      state.polling = false;
    }
  }

  function syncDeviceEditors(target) {
    const name = target && target.name;
    if (!name) return;
    const form = target.closest("form");
    if (!form) return;
    if (form.id === "device-wizard-form" && state.deviceWizard) {
      if (name === "agent_id") state.deviceWizard.agentId = target.value;
      else if (name === "address") state.deviceWizard.address = target.value;
      else if (name === "name") state.deviceWizard.name = target.value;
    } else if (form.id === "device-pair-form" && state.deviceWizard) {
      if (name === "pair_address") state.deviceWizard.pairAddress = target.value;
      else if (name === "pairing_port") state.deviceWizard.pairPort = target.value;
      else if (name === "pairing_code") state.deviceWizard.pairCode = target.value;
    } else if (form.id === "device-address-form" && state.deviceAddressEdit) {
      if (name === "address") state.deviceAddressEdit.address = target.value;
    } else if (form.id === "device-name-form" && state.deviceNameEdit) {
      if (name === "name") state.deviceNameEdit.name = target.value;
    }
  }

  function bindEvents() {
    $("login-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const errorEl = $("login-error");
      errorEl.textContent = "";
      const button = event.target.querySelector("button[type=submit]");
      button.disabled = true;
      try {
        const data = await api("/api/login", {
          method: "POST",
          body: {
            username: $("login-username").value,
            password: $("login-password").value,
          },
        });
        state.csrf = data.csrf_token;
        state.user = data.user;
        showApp();
        await loadInitial();
      } catch (e) {
        errorEl.textContent = e.message;
      } finally {
        button.disabled = false;
      }
    });
    const reloadButton = $("reload-button");
    if (reloadButton) {
      reloadButton.addEventListener("click", () => {
        saveUiState();
        location.reload();
      });
    }
    $("logout-button").addEventListener("click", async () => {
      try { await api("/api/logout", { method: "POST" }); } catch (e) {}
      clearScreen();
      clearUiState();
      state.user = null;
      state.csrf = null;
      state.selectedJobId = null;
      showLogin();
    });
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        const more = button.closest(".nav-more");
        if (more) more.open = false;
        setView(button.dataset.view);
      });
    });
    const sidebarToggle = $("sidebar-toggle");
    if (sidebarToggle) {
      sidebarToggle.addEventListener("click", () => {
        const collapsed = !$("app-view").classList.contains("side-collapsed");
        applySidebarCollapsed(collapsed);
        try {
          localStorage.setItem("coinpilot.sidebarCollapsed", collapsed ? "1" : "0");
        } catch (e) {}
      });
    }
    // 点菜单外部时收起行尾菜单
    document.addEventListener("click", (event) => {
      document.querySelectorAll("details.menu[open]").forEach((menu) => {
        if (!menu.contains(event.target)) menu.open = false;
      });
    });
    const main = $("main");
    main.addEventListener("click", handleMainClick);
    main.addEventListener("change", handleMainChange);
    main.addEventListener("input", (event) => {
      if (event.target.id === "resolve-note") state.resolveNote = event.target.value;
      syncDeviceEditors(event.target);
    });
    main.addEventListener("change", (event) => {
      syncDeviceEditors(event.target);
    });
    main.addEventListener("submit", handleMainSubmit);
    document.addEventListener("fullscreenchange", () => {
      state.fullscreenPending = false;
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (state.screenLive) stopScreenLive("", false, false);
      } else {
        poll();
      }
    });
  }

  async function loadInitial() {
    try {
      await Promise.all([loadCatalog(), refreshDevices(), refreshJobs()]);
      const saved = loadUiState();
      if (saved && typeof saved === "object") {
        if (typeof saved.runFilter === "string") {
          state.runFilter = saved.runFilter;
        }
        if (typeof saved.plansTab === "string") {
          state.plansTab = saved.plansTab;
        }
        if (typeof saved.selectedTaskKey === "string") {
          state.selectedTaskKey = saved.selectedTaskKey;
        }
        if (typeof saved.prefDevice === "string") {
          state.prefDevice = saved.prefDevice;
        }
        if (saved.statsSelected && typeof saved.statsSelected === "object") {
          state.statsSelected = saved.statsSelected;
        }
        const view = ["devices", "tasks", "runs", "pending", "stats", "plans", "users", "system"]
          .includes(saved.view) ? saved.view : "devices";
        if (view === "runs" && saved.selectedJobId) {
          openJob(saved.selectedJobId);
          return;
        }
        setView(view);
        return;
      }
      setView("devices");
    } catch (e) {
      toast(e.message);
    }
  }

  async function init() {
    state.buildId = pageBuildId();
    applySidebarCollapsed(loadSidebarCollapsed());
    bindEvents();
    try {
      const data = await api("/api/session");
      if (data.authenticated) {
        state.csrf = data.csrf_token;
        state.user = data.user;
        showApp();
        await loadInitial();
      } else {
        showLogin();
      }
    } catch (e) {
      showLogin();
      $("login-error").textContent = e.message;
    }
    setInterval(poll, 1000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
