(function () {
  "use strict";

  const state = {
    user: null,
    csrf: null,
    view: "stats",
    deviceFilter: "all",
    statsSheetOpen: false,
    moreSheetOpen: false,
    logQuery: "",
    logFollow: true,
    logUnseen: 0,
    logStepOnly: false,
    logStepOpen: {},
    jobFolds: {},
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
    aboutInfo: null,
    aboutError: "",
    jobAttachments: [],
    attachmentsAttemptId: null,
    jobs: [],
    runFilter: "all",
    prefDevice: "",
    formKey: null,
    selectedJobId: null,
    // 从哪个页面进入作业详情，用于面包屑与返回按钮回到原位置。
    jobOrigin: null,
    currentJob: null,
    logAttemptId: null,
    logCursor: 0,
    logEntries: [],
    logGaps: [],
    resolveNote: "",
    actionsKey: "",
    attachmentOpen: {},
    attachmentSeen: {},
    snapshotMode: (function () {
      try {
        return localStorage.getItem("coinpilot.snapshotMode") === "json"
          ? "json" : "visual";
      } catch (e) { return "visual"; }
    })(),
    logLevelFilter: "all",
    eventsShowAll: false,
    eventsShowRaw: false,
    polling: false,
    online: true,
    plansTab: "templates",
    templates: [],
    groups: [],
    schedules: [],
    templateEditor: null,
    planSheetOpen: false,
    stepPicker: null,
    importDialog: null,
    exportDialog: null,
    resubmit: null,
    directSubmit: null,
    taskCenterSelected: "",
    taskCenterParams: {},
    taskCenterView: "all",
    taskGroupOpen: {},
    taskBasket: {
      steps: [], selectedUid: "", name: "手动计划", rounds: "1",
      taskInterval: "0", target: "", editingUid: "",
    },
    dragStepUid: null,
    templateSubmitId: null,
    templateSubmitKey: null,
    groupEditor: null,
    scheduleEditor: null,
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
    screenPreviewOpen: false,
    deviceStatus: {},
    deviceStatusAt: 0,
    deviceApps: {},
    deviceAppsAt: 0,
    deviceAppsBusy: "",
    controlBusy: "",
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
  let breadcrumbKey = "";
  let confirmState = null;
  let attachmentPreview = null;
  let uidSeq = 0;
  let overlayStack = [];
  let pendingOverlayBack = null;
  let historySuppress = false;
  let routeReady = false;
  let logScrollBound = false;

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
    // 排除每秒都会变化的时间字段，避免轮询导致整页重写（输入焦点、菜单、
    // 截图画面都会被打断）；重连状态只取对界面有意义的字段。
    const project = (device) => {
      const info = device.reconnect || {};
      return [device.id, device.name, device.address, device.transport,
        device.model, device.android_version, device.connection_status,
        device.dispatch_paused, device.paused_reason, device.archived_at,
        device.disabled_at, device.disabled_reason,
        device.agent_upgrade_required, device.control_supported,
        device.apps_supported,
        device.active_job ? device.active_job.id + ":" + device.active_job.status : "",
        device.queued_jobs || 0,
        info.active ? 1 : 0, info.attempt || 0, info.last_error || "",
        info.conflict ? 1 : 0];
    };
    return JSON.stringify([
      state.devices.map(project),
      state.pendingDevices.map((item) => [item.address, item.connection_status,
        item.error, item.reconnect && item.reconnect.last_error]),
    ]);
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
    if (confirmState || attachmentPreview) return false;
    if (state.resubmit || state.directSubmit || state.importDialog ||
        state.exportDialog || state.stepPicker) return false;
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

  // ------------------------------------------------------------ 路由与历史
  // 视图状态映射到 location.hash；浏览器前进/后退、安卓返回键与页内返回共用同一套栈。
  function routeState() {
    const st = { view: state.view, runFilter: state.runFilter || "" };
    if (state.view === "stats" && state.statsDay) st.statsDay = state.statsDay;
    if (state.view === "runs" && state.selectedJobId) {
      st.jobId = state.selectedJobId;
      st.jobOrigin = state.jobOrigin || "runs";
    }
    if (state.view === "plans") {
      st.plansTab = state.plansTab || "templates";
      if (state.templateEditor) st.templateId = state.templateEditor.id || "new";
      else if (state.groupEditor) st.groupId = state.groupEditor.id || "new";
      else if (state.scheduleEditor) st.scheduleId = state.scheduleEditor.id || "new";
      else if (state.occurrencesScheduleId) st.occurrences = state.occurrencesScheduleId;
    }
    return st;
  }

  function routeHash(st) {
    const r = st || routeState();
    if (r.view === "runs" && r.jobId) {
      return "#/runs/" + encodeURIComponent(r.jobId);
    }
    if (r.view === "stats" && r.statsDay) {
      return "#/stats/" + encodeURIComponent(r.statsDay);
    }
    if (r.view === "plans") {
      const tab = r.plansTab || "templates";
      if (r.templateId) {
        return "#/plans/templates/" + (r.templateId === "new" ? "new" : encodeURIComponent(r.templateId)) + "/edit";
      }
      if (r.groupId) {
        return "#/plans/groups/" + (r.groupId === "new" ? "new" : encodeURIComponent(r.groupId)) + "/edit";
      }
      if (r.scheduleId) {
        return "#/plans/schedules/" + (r.scheduleId === "new" ? "new" : encodeURIComponent(r.scheduleId)) + "/edit";
      }
      if (r.occurrences) {
        return "#/plans/schedules/" + encodeURIComponent(r.occurrences) + "/occurrences";
      }
      return "#/plans/" + tab;
    }
    return "#/" + (r.view || "stats");
  }

  function parseHash(hash) {
    const raw = String(hash || "").replace(/^#\/?/, "");
    const parts = raw.split("/").filter(Boolean).map((part) => {
      try { return decodeURIComponent(part); } catch (e) { return part; }
    });
    if (!parts.length) return null;
    const head = parts[0];
    if (head === "stats") {
      const st = { view: "stats", runFilter: "" };
      if (parts[1] && /^\d{4}-\d{2}-\d{2}$/.test(parts[1])) st.statsDay = parts[1];
      return st;
    }
    if (head === "runs" && parts[1]) return { view: "runs", jobId: parts[1] };
    if (head === "plans") {
      const tab = parts[1] === "groups" ? "groups" : (parts[1] === "schedules" ? "schedules" : "templates");
      const st = { view: "plans", plansTab: tab };
      if (tab === "templates" && parts[2] && parts[3] === "edit") st.templateId = parts[2];
      if (tab === "groups" && parts[2] && parts[3] === "edit") st.groupId = parts[2];
      if (tab === "schedules" && parts[2]) {
        if (parts[3] === "edit") st.scheduleId = parts[2];
        else if (parts[3] === "occurrences") st.occurrences = parts[2];
      }
      return st;
    }
    const views = ["stats", "devices", "tasks", "runs", "pending", "users", "system", "about"];
    if (views.includes(head)) {
      return { view: head, runFilter: head === "pending" ? "unknown" : "" };
    }
    return null;
  }

  function routeKey(st) {
    return routeHash(st);
  }

  function pushRoute(options) {
    if (historySuppress || !routeReady) return;
    const opts = options || {};
    const st = routeState();
    if (st.view === "runs" && st.jobId && st.canGoBack === undefined) {
      // 只有从站内页面跳进作业详情时，返回按钮才能 history.back() 回到原页；
      // 直接打开链接或新标签页时没有上一页可退，应走 closeJob 回到来源页。
      st.canGoBack = Boolean(history.state && history.state.view);
    }
    const hash = routeHash(st);
    try {
      if (opts.replace || (history.state && history.state.overlay)) {
        history.replaceState(st, "", hash);
      } else {
        history.pushState(st, "", hash);
      }
    } catch (e) {}
    saveUiState();
  }

  function overlayPush(kind) {
    if (historySuppress) return;
    overlayStack.push(kind);
    const st = Object.assign({}, routeState(), { overlay: kind });
    try { history.pushState(st, "", location.hash || routeHash()); } catch (e) {}
  }

  function overlayClosed(kind) {
    const idx = overlayStack.lastIndexOf(kind);
    if (idx >= 0) overlayStack.splice(idx, 1);
    if (historySuppress) return;
    if (history.state && history.state.overlay) {
      historySuppress = true;
      pendingOverlayBack = kind;
      try { history.back(); } catch (e) { historySuppress = false; pendingOverlayBack = null; }
      setTimeout(() => { historySuppress = false; pendingOverlayBack = null; }, 400);
    }
  }

  function closeOverlayDirect(kind) {
    if (kind === "confirm") {
      if (confirmState) confirmState.finish(false);
      return;
    }
    if (kind === "attachment") {
      closeAttachmentPreview();
      return;
    }
    if (kind === "dialog") {
      closeDialogs();
      return;
    }
    if (kind === "planSheet") {
      state.planSheetOpen = false;
      if (state.view === "plans") renderPlansContent();
      return;
    }
    if (kind === "statsSheet") {
      state.statsSheetOpen = false;
      closeStatsSheetDirect();
      return;
    }
    if (kind === "more") {
      closeMoreSheetDirect();
    }
  }

  function resetOverlays() {
    const prev = historySuppress;
    historySuppress = true;
    overlayStack = [];
    if (confirmState) confirmState.finish(false);
    closeAttachmentPreview();
    closeDialogs();
    state.planSheetOpen = false;
    state.statsSheetOpen = false;
    closeStatsSheetDirect();
    closeMoreSheetDirect();
    historySuppress = prev;
  }

  async function onPopState() {
    historySuppress = true;
    try {
      if (pendingOverlayBack) {
        pendingOverlayBack = null;
        return;
      }
      if (overlayStack.length) {
        const kind = overlayStack.pop();
        closeOverlayDirect(kind);
        return;
      }
      const target = history.state && history.state.view
        ? history.state : parseHash(location.hash);
      if (!target) return;
      if (routeKey(target) === routeKey(routeState())) return;
      // 必须等待 restoreRoute 完成再放开 historySuppress：
      // 否则 restoreRoute 内部会把进来时的 true 重新写回，导致后续路由推送永久失效。
      await restoreRoute(target);
    } finally {
      historySuppress = false;
    }
  }

  function scheduleEditorFrom(schedule) {
    return {
      id: schedule.id, name: schedule.name,
      templateId: schedule.template_id || "",
      targetType: schedule.target_type,
      targetId: schedule.target_id,
      timezone: schedule.timezone,
      resume: schedule.resume || "continue",
      busyPolicy: schedule.busy_policy,
      misfirePolicy: schedule.misfire_policy,
      graceSeconds: schedule.grace_seconds,
      priority: schedule.priority,
      enabled: Boolean(schedule.enabled),
      entries: window.CoinpilotPlan.scheduleEntries(schedule.cron).map((item) =>
        window.CoinpilotPlan.newScheduleEntry(item.cron, item.enabled)),
    };
  }

  /* 新建规则时的编辑器默认值，支持带入模板/目标（复制或按组新建）。 */
  function newScheduleEditor(prefill) {
    const base = prefill || {};
    const templateId = base.templateId !== undefined
      ? base.templateId
      : (state.templates[0] ? state.templates[0].id : "");
    const targetType = base.targetType || (state.devices.length ? "device" : "group");
    const items = targetType === "group" ? state.groups : state.devices;
    const targetId = base.targetId !== undefined
      ? base.targetId
      : (items[0] ? items[0].id : "");
    const entries = base.entries && base.entries.length
      ? base.entries
      : [window.CoinpilotPlan.newScheduleEntry(base.cron || "0 8 * * *", true)];
    return {
      id: null, name: base.name || "",
      templateId, targetType, targetId,
      timezone: base.timezone || "Asia/Shanghai",
      resume: base.resume || "continue",
      busyPolicy: base.busyPolicy || "skip",
      misfirePolicy: base.misfirePolicy || "skip",
      graceSeconds: base.graceSeconds !== undefined ? base.graceSeconds : 300,
      priority: base.priority !== undefined ? base.priority : 0,
      enabled: true,
      entries,
    };
  }

  async function loadScheduleOccurrencesDirect(scheduleId) {
    const data = await api(
      "/api/schedules/" + encodeURIComponent(scheduleId) +
      "/occurrences?limit=50");
    state.occurrencesScheduleId = scheduleId;
    state.scheduleOccurrences = data.occurrences || [];
  }

  async function restoreRoute(st) {
    if (!st || !st.view) return;
    const prevSuppress = historySuppress;
    historySuppress = true;
    try {
      if (st.runFilter) state.runFilter = st.runFilter;
      if (st.view === "runs" && st.jobId) {
        openJob(st.jobId, st.jobOrigin || "runs", { skipHistory: true });
        return;
      }
      if (st.view === "plans") {
        state.view = "plans";
        state.selectedJobId = null;
        state.jobOrigin = null;
        state.plansTab = st.plansTab || "templates";
        state.templateEditor = null;
        state.groupEditor = null;
        state.scheduleEditor = null;
        state.occurrencesScheduleId = null;
        state.scheduleOccurrences = null;
        state.planSheetOpen = false;
        resetOverlays();
        saveUiState();
        updateNav();
        await renderPlans();
        if (st.templateId) {
          if (st.templateId === "new") state.templateEditor = newTemplateEditor();
          else {
            const template = state.templates.find((item) => item.id === st.templateId);
            if (template) state.templateEditor = editorFromTemplate(template);
          }
        } else if (st.groupId) {
          if (st.groupId === "new") state.groupEditor = { id: null, name: "", deviceIds: [] };
          else {
            const group = state.groups.find((item) => item.id === st.groupId);
            if (group) state.groupEditor = { id: group.id, name: group.name, deviceIds: group.device_ids.slice() };
          }
        } else if (st.scheduleId) {
          if (st.scheduleId === "new") {
            state.scheduleEditor = newScheduleEditor();
          } else {
            const schedule = state.schedules.find((item) => item.id === st.scheduleId);
            if (schedule) state.scheduleEditor = scheduleEditorFrom(schedule);
          }
        } else if (st.occurrences) {
          await loadScheduleOccurrencesDirect(st.occurrences).catch(() => {
            state.occurrencesScheduleId = null;
            state.scheduleOccurrences = null;
          });
        }
        renderPlansContent();
        updateBreadcrumb();
        return;
      }
      if (st.view === "stats") {
        state.statsDay = st.statsDay || null;
        setView("stats", { skipHistory: true, keepStatsDay: true });
        return;
      }
      setView(st.view, { skipHistory: true });
    } finally {
      historySuppress = prevSuppress;
    }
  }

  function saveUiState() {
    try {
      sessionStorage.setItem("coinpilot.ui", JSON.stringify({
        view: state.view,
        selectedJobId: state.selectedJobId,
        jobOrigin: state.jobOrigin,
        runFilter: state.runFilter,
        plansTab: state.plansTab,
        selectedTaskKey: state.taskCenterSelected,
        prefDevice: state.prefDevice,
        statsSelected: state.statsSelected,
        statsDay: state.statsDay,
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
    done: "完成", unavailable: "不可用", limit: "部分完成",
    blocked: "卡住", failed: "失败", skipped: "跳过", interrupted: "中断",
  };
  const SYSTEM_BALANCE_SCHEDULE_ID = "system-balance-snapshot";
  const STATS_FAILED_OUTCOMES = ["failed", "blocked", "interrupted", "unknown"];
  const STATS_STATE_LABELS = {
    done: "完成", failed: "失败", invalid: "无效", notrun: "未执行",
  };
  const STATS_OUTCOME_LABELS = {
    done: "完成", failed: "失败", blocked: "卡住", interrupted: "中断",
    unknown: "未知", skipped: "跳过", unavailable: "不可用", limit: "部分完成",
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
    if (el) {
      el.textContent = ok ? "已连接" : "连接中断";
      el.classList.toggle("offline", !ok);
    }
    const dot = $("topbar-conn");
    if (dot) dot.classList.toggle("hidden", !ok);
    const moreDot = $("more-conn-dot");
    if (moreDot) moreDot.classList.toggle("offline", !ok);
    const moreText = $("more-conn-text");
    if (moreText) moreText.textContent = ok ? "已连接" : "连接中断";
  }

  let toastTimer = null;
  function toast(message) {
    const el = $("toast");
    el.textContent = message;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  // 统一的站内确认弹窗，替代 window.confirm，保证明暗主题与交互一致。
  function confirmDialog(options) {
    const opts = typeof options === "string" ? { message: options } : (options || {});
    const root = $("confirm-modal");
    if (!root) return Promise.resolve(false);
    if (confirmState) confirmState.finish(false);
    const titleEl = $("confirm-title");
    const messageEl = $("confirm-message");
    const okBtn = $("confirm-ok");
    const cancelBtn = $("confirm-cancel");
    const danger = Boolean(opts.danger);
    titleEl.textContent = opts.title || "确认操作";
    messageEl.textContent = opts.message || "";
    okBtn.textContent = opts.confirmLabel || "确认";
    cancelBtn.textContent = opts.cancelLabel || "取消";
    okBtn.classList.toggle("primary", !danger);
    okBtn.classList.toggle("danger-solid", danger);
    const previousFocus = document.activeElement;
    root.classList.remove("hidden");
    overlayPush("confirm");
    return new Promise((resolve) => {
      let settled = false;
      function onKeydown(event) {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          finish(false);
          return;
        }
        if (event.key !== "Tab") return;
        event.preventDefault();
        const buttons = [cancelBtn, okBtn];
        const index = buttons.indexOf(document.activeElement);
        if (index === -1) {
          buttons[event.shiftKey ? buttons.length - 1 : 0].focus();
        } else if (event.shiftKey) {
          buttons[(index - 1 + buttons.length) % buttons.length].focus();
        } else {
          buttons[(index + 1) % buttons.length].focus();
        }
      }
      function onBackdrop(event) {
        if (event.target === root) finish(false);
      }
      function onOk() { finish(true); }
      function onCancel() { finish(false); }
      function finish(result) {
        if (settled) return;
        settled = true;
        document.removeEventListener("keydown", onKeydown, true);
        root.removeEventListener("mousedown", onBackdrop);
        okBtn.removeEventListener("click", onOk);
        cancelBtn.removeEventListener("click", onCancel);
        root.classList.add("hidden");
        if (confirmState && confirmState.finish === finish) confirmState = null;
        overlayClosed("confirm");
        if (previousFocus && typeof previousFocus.focus === "function") {
          try { previousFocus.focus(); } catch (e) {}
        }
        resolve(result);
      }
      confirmState = { finish };
      document.addEventListener("keydown", onKeydown, true);
      root.addEventListener("mousedown", onBackdrop);
      okBtn.addEventListener("click", onOk);
      cancelBtn.addEventListener("click", onCancel);
      (danger ? cancelBtn : okBtn).focus();
    });
  }

  // ------------------------------------------------------------ 表单校验
  // 统一使用站内字段错误提示，禁用浏览器原生校验气泡。
  function fieldLabel(el) {
    const custom = el.getAttribute("aria-label");
    if (custom) return custom;
    const label = el.closest("label");
    if (label) {
      const clone = label.cloneNode(true);
      clone.querySelectorAll("small, .field-error, input, select, textarea, button")
        .forEach((node) => node.remove());
      const text = (clone.textContent || "").replace(/\s+/g, " ").trim();
      if (text) return text;
    }
    if (el.placeholder) return el.placeholder;
    return el.name || el.id || "此项";
  }

  function fieldValidationMessage(el) {
    const validity = el.validity;
    if (!validity) return "";
    const label = fieldLabel(el);
    if (validity.badInput) return `${label}需要是有效数字`;
    if (validity.valueMissing) {
      return el.tagName === "SELECT" ? `请选择${label}` : `请填写${label}`;
    }
    if (el.required && (el.tagName === "TEXTAREA" ||
        (el.tagName === "INPUT" && (el.type === "text" || el.type === "search"))) &&
        el.value.trim() === "") {
      return `请填写${label}`;
    }
    if (validity.rangeUnderflow) return `${label}不能小于 ${el.getAttribute("min")}`;
    if (validity.rangeOverflow) return `${label}不能大于 ${el.getAttribute("max")}`;
    if (validity.stepMismatch) {
      return el.getAttribute("step") === "1"
        ? `${label}必须是整数` : `${label}不符合步进要求`;
    }
    if (validity.tooLong) return `${label}最多 ${el.getAttribute("maxlength")} 个字符`;
    if (validity.tooShort) return `${label}至少 ${el.getAttribute("minlength")} 个字符`;
    if (validity.patternMismatch || validity.typeMismatch) return `${label}格式不正确`;
    if (validity.valid) return "";
    return `${label}不符合要求`;
  }

  function ensureFieldError(el) {
    if (el._fieldError && el._fieldError.isConnected) return el._fieldError;
    const errorEl = document.createElement("span");
    errorEl.className = "field-error";
    errorEl.setAttribute("role", "alert");
    const field = el.closest("label.field, .login-card label");
    if (field) {
      field.appendChild(errorEl);
    } else if (el.form) {
      el.form.appendChild(errorEl);
    } else {
      el.insertAdjacentElement("afterend", errorEl);
    }
    el._fieldError = errorEl;
    return errorEl;
  }

  function showFieldError(el, message) {
    const errorEl = ensureFieldError(el);
    errorEl.textContent = message;
    el.classList.add("invalid");
    el.setAttribute("aria-invalid", "true");
  }

  function clearFieldError(el) {
    el.classList.remove("invalid");
    el.removeAttribute("aria-invalid");
    if (el._fieldError) {
      el._fieldError.remove();
      el._fieldError = null;
    }
  }

  function refreshFieldError(el) {
    if (!el || !el.form || !el.classList.contains("invalid")) return;
    const message = fieldValidationMessage(el);
    if (message) showFieldError(el, message);
    else clearFieldError(el);
  }

  function validateForm(form) {
    if (!form) return true;
    form.querySelectorAll(".field-error").forEach((el) => el.remove());
    form.querySelectorAll(".invalid").forEach((el) => {
      el.classList.remove("invalid");
      el.removeAttribute("aria-invalid");
      el._fieldError = null;
    });
    form.querySelectorAll(".error").forEach((el) => { el.textContent = ""; });
    let firstInvalid = null;
    Array.from(form.elements).forEach((el) => {
      if (!el.willValidate || el.disabled) return;
      const message = fieldValidationMessage(el);
      if (!message) return;
      showFieldError(el, message);
      if (!firstInvalid) firstInvalid = el;
    });
    if (!firstInvalid) return true;
    const details = firstInvalid.closest("details");
    if (details) details.open = true;
    firstInvalid.focus();
    if (typeof firstInvalid.scrollIntoView === "function") {
      firstInvalid.scrollIntoView({ block: "nearest" });
    }
    return false;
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
    breadcrumbKey = "";
    if (confirmState) confirmState.finish(false);
    closeAttachmentPreview();
    $("app-view").classList.add("hidden");
    $("login-view").classList.remove("hidden");
  }

  function showApp() {
    $("login-view").classList.add("hidden");
    $("app-view").classList.remove("hidden");
    const username = state.user ? state.user.username : "";
    $("current-user").textContent = username;
    const moreName = $("more-username");
    if (moreName) moreName.textContent = username || "-";
    const avatar = $("more-avatar");
    if (avatar) avatar.textContent = (username || "?").slice(0, 1).toUpperCase();
  }

  function openMoreSheet() {
    if (state.moreSheetOpen) return;
    state.moreSheetOpen = true;
    const el = $("more-sheet");
    if (el) el.classList.remove("hidden");
    overlayPush("more");
  }

  function closeMoreSheetDirect() {
    state.moreSheetOpen = false;
    const el = $("more-sheet");
    if (el) el.classList.add("hidden");
  }

  function closeMoreSheet() {
    if (!state.moreSheetOpen) return;
    closeMoreSheetDirect();
    overlayClosed("more");
  }

  // 全站唯一的页面刷新入口（PC / 移动端共用顶栏按钮）：只刷新当前页面数据，
  // 已停在子页/编辑器时刷新数据而不跳回列表，也不打断正在填写的输入。
  async function runRefreshCurrentView() {
    const view = state.view;
    if (view === "stats") {
      state.statsDay = null;
      state.statsLastFetch = 0;
      await refreshStats();
    } else if (view === "devices") {
      const forceRender = canAutoRenderDevices();
      await refreshDevices(forceRender);
      if (forceRender) renderDevices();
      if (state.screenDeviceId && !state.screenLive) {
        await fetchScreenshot(state.screenDeviceId);
        await refreshDeviceStatus(state.screenDeviceId, true).catch(() => {});
        await refreshDeviceApps(state.screenDeviceId, true).catch(() => {});
      }
    } else if (view === "runs" && state.selectedJobId) {
      await refreshJobDetail();
      renderLogs(false);
      await refreshLogs();
    } else if (view === "runs" || view === "pending") {
      await refreshJobs();
    } else if (view === "tasks") {
      await loadPlanData();
      if (!isEditingMain()) renderTasks();
    } else if (view === "plans") {
      if (state.templateEditor || state.groupEditor || state.scheduleEditor) {
        await loadPlanData();
      } else if (state.occurrencesScheduleId) {
        const data = await api("/api/schedules/" +
          encodeURIComponent(state.occurrencesScheduleId) + "/occurrences?limit=50");
        state.scheduleOccurrences = data.occurrences || [];
        renderPlansContent();
      } else {
        const box = $("plans-content");
        if (box) box.innerHTML = `<div class="card empty">加载中…</div>`;
        await loadPlanData();
        renderPlansContent();
      }
    } else if (view === "users") {
      await refreshUsers();
    } else if (view === "system") {
      await loadSystem();
    } else if (view === "about") {
      await loadAbout();
    }
  }

  let refreshInFlight = null;
  async function refreshCurrentView() {
    if (refreshInFlight) return refreshInFlight;
    const btn = $("topbar-refresh");
    if (btn) btn.classList.add("loading");
    refreshInFlight = (async () => {
      try {
        await runRefreshCurrentView();
        toast("已刷新");
      } catch (e) {
        toast(e.message);
      } finally {
        if (btn) btn.classList.remove("loading");
      }
    })();
    try {
      return await refreshInFlight;
    } finally {
      refreshInFlight = null;
    }
  }

  function closePlanSubpage(clearFn) {
    const st = history.state || {};
    if (st.view === "plans" && (st.templateId || st.groupId || st.scheduleId || st.occurrences)) {
      history.back();
      return;
    }
    clearFn();
    renderPlansContent();
    updateBreadcrumb();
    pushRoute({ replace: true });
  }

  function closePlanSheet() {
    if (!state.planSheetOpen) return;
    if (overlayStack.lastIndexOf("planSheet") >= 0) {
      overlayClosed("planSheet");
      return;
    }
    state.planSheetOpen = false;
    renderPlansContent();
  }

  function goPlansRoot() {
    state.templateEditor = null;
    state.groupEditor = null;
    state.scheduleEditor = null;
    state.occurrencesScheduleId = null;
    state.scheduleOccurrences = null;
    state.planSheetOpen = false;
    renderPlansContent();
    updateBreadcrumb();
    pushRoute({ replace: true });
  }

  async function doLogout() {
    try { await api("/api/logout", { method: "POST" }); } catch (e) {}
    resetOverlays();
    clearScreen();
    clearUiState();
    state.user = null;
    state.csrf = null;
    state.selectedJobId = null;
    state.jobOrigin = null;
    state.view = "stats";
    routeReady = false;
    try { history.replaceState({}, "", location.pathname); } catch (e) {}
    showLogin();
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
    // 实时画面和全屏期间不重建页面，否则 canvas/解码器会被换掉。
    if (!canAutoRenderDevices()) return;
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
        <form id="device-wizard-form" class="form-grid" novalidate>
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
          <form id="device-pair-form" class="form-grid" novalidate>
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
    ["pending-badge", "more-pending-badge", "runs-badge"].forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.textContent = String(count);
      el.classList.toggle("hidden", count === 0);
    });
  }

  // ------------------------------------------------------------ 设备
  const CONTROL_LABELS = {
    status: "刷新状态",
    wake: "点亮屏幕",
    unlock: "解锁",
    screen_off: "熄屏",
    dim: "最暗省电",
    restore_brightness: "恢复亮度",
    mute: "静音",
    unmute: "恢复音量",
    stay_awake_on: "开启常亮",
    stay_awake_off: "关闭常亮",
  };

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

  function reconnectInfo(device) {
    const info = device.reconnect;
    if (!info || typeof info !== "object") return null;
    if (!info.active && !info.attempt && !info.last_error) return null;
    return info;
  }

  function deviceStatusOf(deviceId) {
    return state.deviceStatus[deviceId] || null;
  }

  function controlSupported(device) {
    return Boolean(device.control_supported) && !device.archived_at &&
      !device.disabled_at;
  }

  function appsSupported(device) {
    return Boolean(device.apps_supported) && !device.archived_at &&
      !device.disabled_at;
  }

  function deviceMatchesFilter(device) {
    const filter = state.deviceFilter || "all";
    if (filter === "disabled") return Boolean(device.disabled_at);
    if (device.disabled_at) return filter === "all";
    if (filter === "online") return device.connection_status === "online";
    if (filter === "running") return Boolean(device.active_job);
    if (filter === "offline") return device.connection_status === "offline";
    if (filter === "conflict") return device.connection_status === "identity_conflict";
    if (filter === "paused") return Boolean(device.dispatch_paused);
    return true;
  }

  function renderSummary() {
    const list = state.devices.filter((device) => !device.archived_at);
    const disabled = list.filter((d) => d.disabled_at);
    const usable = list.filter((d) => !d.disabled_at);
    const online = usable.filter((d) => d.connection_status === "online").length;
    const running = list.filter((d) => d.active_job).length;
    const offline = usable.filter((d) => d.connection_status === "offline").length;
    const conflict = usable.filter(
      (d) => d.connection_status === "identity_conflict").length;
    const paused = usable.filter((d) => d.dispatch_paused).length;
    const active = state.deviceFilter || "all";
    const items = [
      ["all", "全部", list.length], ["online", "在线", online],
      ["running", "运行中", running], ["offline", "离线", offline],
      ["conflict", "身份冲突", conflict], ["paused", "已暂停", paused],
      ["disabled", "已下线", disabled.length],
    ];
    return `<div class="dev-filter-row" role="group" aria-label="按状态筛选设备">${items.map(([key, label, count]) =>
      `<button type="button" class="dev-filter-chip${active === key ? " active" : ""}" data-action="device-filter" data-filter="${key}">${label} <b>${count}</b></button>`
    ).join("")}</div>`;
  }

  function renderPendingDevices() {
    if (!state.pendingDevices.length || state.deviceWizard) return "";
    const items = state.pendingDevices.map((item) => {
      const info = reconnectInfo(item);
      const note = info && info.last_error ? info.last_error : (item.error || "");
      return `<div class="notice">
        <div class="notice-main">
          <strong>待确认设备 · ${esc(item.address)}</strong>
          <span class="muted">代理 ${esc(item.agent_id)} · ${esc(note || "等待设备确认")} · 最后确认 ${esc(fmtTime(item.last_seen_at))}</span>
        </div>
        ${badge(item.connection_status || "unknown")}
        <button type="button" class="small" data-action="refresh-devices">重新检测</button>
      </div>`;
    }).join("");
    return `<div class="card pending-card">${items}</div>`;
  }

  function deviceDot(device) {
    if (device.archived_at) return "offline";
    if (device.disabled_at) return "disabled";
    const status = device.connection_status || "offline";
    if (status === "identity_conflict") return "bad";
    if (status === "offline") {
      const info = reconnectInfo(device);
      return info && info.active ? "warn pulse" : "offline";
    }
    return device.active_job ? "busy" : "online";
  }

  function deviceStatusText(device) {
    if (device.archived_at) return "已删除";
    if (device.disabled_at) return "已下线";
    const status = device.connection_status || "offline";
    if (status === "identity_conflict") return "身份冲突";
    if (status === "offline") {
      const info = reconnectInfo(device);
      if (info && info.active) return "离线 · 自动重连中";
      if (info && info.last_error) return "离线 · 重连失败";
      return "离线";
    }
    return device.active_job ? "在线 · 执行中" : "在线 · 空闲";
  }

  function deviceStatusTitle(device) {
    const parts = [deviceStatusText(device)];
    if (device.dispatch_paused && !device.disabled_at) {
      parts.push(device.paused_reason
        ? `已暂停派发（${device.paused_reason}）` : "已暂停派发");
    }
    if (device.blocked_by_job_id) {
      parts.push(device.blocked_reason
        ? `结果未知封锁（${device.blocked_reason}）` : "结果未知封锁");
    }
    if (device.agent_upgrade_required) parts.push("代理需升级");
    const job = device.active_job;
    if (job) {
      const progress = job.progress || {};
      let text = job.id ? `作业 ${String(job.id).slice(0, 8)}` : "作业";
      if (job.status) text += ` · ${STATUS_LABELS[job.status] || job.status}`;
      if (progress.total) {
        text += ` · 第 ${progress.index || 0}/${progress.total} 步`;
      }
      parts.push(text);
    }
    return parts.join(" · ");
  }

  function deviceFlags(device, selected) {
    const flags = [];
    if (device.archived_at) flags.push(`<span class="badge status-cancelled">已删除</span>`);
    if (device.disabled_at) flags.push(`<span class="badge status-cancelled">已下线</span>`);
    if (device.dispatch_paused && !device.disabled_at) flags.push(`<span class="badge status-paused">已暂停</span>`);
    if (device.active_job) flags.push(`<span class="badge status-${esc(device.active_job.status)}">运行中</span>`);
    if (device.blocked_by_job_id) flags.push(`<span class="badge status-unknown">结果未知封锁</span>`);
    if (device.agent_upgrade_required) flags.push(`<span class="badge status-unknown">代理需升级</span>`);
    if (selected) flags.push(`<span class="badge status-online">控制中</span>`);
    return flags.join("");
  }

  function renderDeviceSub(device) {
    const parts = [];
    if (device.archived_at) {
      parts.push(`删除于 ${fmtTime(device.archived_at)}`);
    } else if (device.disabled_at) {
      parts.push(`下线于 ${fmtTime(device.disabled_at)}`);
      if (device.disabled_reason) parts.push(`原因：${device.disabled_reason}`);
    } else if (device.active_job) {
      parts.push(`<button type="button" class="job-link" data-action="open-job" data-job-id="${esc(device.active_job.id)}">${badge(device.active_job.status)} ${esc(device.active_job.id.slice(0, 8))}</button>`);
    } else if (device.queued_jobs) {
      parts.push(`排队 ${device.queued_jobs}`);
    } else {
      parts.push("空闲");
    }
    if (device.last_seen_at) parts.push(`最后联系 ${fmtTime(device.last_seen_at)}`);
    if (device.paused_reason) parts.push(`暂停：${device.paused_reason}`);
    if (device.blocked_reason) parts.push(`封锁：${device.blocked_reason}`);
    return parts.map((item) => String(item).startsWith("<button")
      ? item : `<span>${esc(item)}</span>`).join('<span class="sep">·</span>');
  }

  function renderDeviceBanner(device) {
    if (device.disabled_at) {
      return `<div class="dev-banner muted-banner">设备已下线：代理停止重连，不再派发作业；恢复上线后自动重新连接。</div>`;
    }
    const info = reconnectInfo(device);
    if (info && info.active) {
      const attempt = info.attempt ? ` · 第 ${info.attempt} 次` : "";
      return `<div class="dev-banner warn">
        <span class="reconnect-line"><span class="spinner" aria-hidden="true"></span>
        自动重连中${attempt}${info.last_error ? " · " + esc(info.last_error) : ""}</span>
      </div>`;
    }
    if (device.connection_status === "offline" && info && info.last_error) {
      return `<div class="dev-banner bad">重连失败：${esc(info.last_error)}</div>`;
    }
    if (device.connection_status === "identity_conflict") {
      return `<div class="dev-banner bad">当前地址上是另一台设备，已阻止执行。请核对两台设备信息后再修改地址。</div>`;
    }
    return "";
  }

  function renderDeviceActions(device, selected) {
    if (device.archived_at) {
      return `<button type="button" class="primary small" data-action="restore-device" data-device-id="${esc(device.id)}">恢复设备</button>`;
    }
    if (device.disabled_at) {
      return `
        <button type="button" class="primary small" data-action="enable-device" data-device-id="${esc(device.id)}">恢复上线</button>
        <details class="menu">
          <summary aria-label="更多操作" title="更多操作">⋯</summary>
          <div class="menu-pop">
            <button type="button" class="danger" data-action="delete-device" data-device-id="${esc(device.id)}">删除设备</button>
          </div>
        </details>`;
    }
    const screenLabel = selected ? "收起控制" : "屏幕与控制";
    const screenButton = `<button type="button" class="small" data-action="view-screen" data-device-id="${esc(device.id)}">${screenLabel}</button>`;
    if (device.connection_status === "identity_conflict") {
      return `
        <button type="button" class="primary small" data-action="edit-device-address" data-device-id="${esc(device.id)}">修改地址</button>
        <details class="menu">
          <summary aria-label="更多操作" title="更多操作">⋯</summary>
          <div class="menu-pop">
            <button type="button" class="danger" data-action="delete-device" data-device-id="${esc(device.id)}">删除设备</button>
          </div>
        </details>`;
    }
    if (device.connection_status === "offline") {
      const info = reconnectInfo(device);
      const busy = Boolean(info && info.active);
      return `
        <button type="button" class="primary small" data-action="reconnect-device" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>${busy ? "重连中…" : "重新连接"}</button>
        ${screenButton}
        <details class="menu">
          <summary aria-label="更多操作" title="更多操作">⋯</summary>
          <div class="menu-pop">
            <button type="button" data-action="edit-device-address" data-device-id="${esc(device.id)}">修改地址</button>
            <button type="button" data-action="disable-device" data-device-id="${esc(device.id)}" data-name="${esc(device.name || device.id)}">下线设备</button>
            <div class="sep"></div>
            <button type="button" class="danger" data-action="delete-device" data-device-id="${esc(device.id)}">删除设备</button>
          </div>
        </details>`;
    }
    return `
      ${screenButton}
      <button type="button" class="primary small" data-action="submit-device" data-device-id="${esc(device.id)}">提交任务</button>
      <details class="menu">
        <summary aria-label="更多操作" title="更多操作">⋯</summary>
        <div class="menu-pop">
          <button type="button" data-action="toggle-device-pause" data-device-id="${esc(device.id)}" data-paused="${device.dispatch_paused ? "0" : "1"}">${device.dispatch_paused ? "恢复派发" : "暂停派发"}</button>
          <button type="button" data-action="reconnect-device" data-device-id="${esc(device.id)}">重新连接</button>
          <button type="button" data-action="edit-device-address" data-device-id="${esc(device.id)}">修改地址</button>
          <button type="button" data-action="disable-device" data-device-id="${esc(device.id)}" data-name="${esc(device.name || device.id)}">下线设备</button>
          <div class="sep"></div>
          <button type="button" class="danger" data-action="delete-device" data-device-id="${esc(device.id)}">删除设备</button>
        </div>
      </details>`;
  }

  function renderDeviceRow(device, selected) {
    const editingAddress = state.deviceAddressEdit &&
      state.deviceAddressEdit.deviceId === device.id;
    const renaming = state.deviceNameEdit &&
      state.deviceNameEdit.deviceId === device.id;
    if (editingAddress || renaming) {
      const form = editingAddress ? `
        <form id="device-address-form" class="inline-form" data-device-id="${esc(device.id)}" novalidate>
          <input name="address" type="text" required aria-label="设备连接地址" value="${esc(state.deviceAddressEdit.address || "")}" placeholder="192.168.1.10:5555">
          <button type="submit" class="primary small">保存地址</button>
          <button type="button" class="small" data-action="cancel-device-address">取消</button>
        </form>` : `
        <form id="device-name-form" class="inline-form" data-device-id="${esc(device.id)}" novalidate>
          <input name="name" type="text" maxlength="100" aria-label="设备名称" value="${esc(state.deviceNameEdit.name || "")}" placeholder="设备显示名（留空恢复上报名）">
          <button type="submit" class="primary small">保存名称</button>
          <button type="button" class="small" data-action="cancel-device-name">取消</button>
        </form>`;
      return `
        <div class="dev-row editing">
          <div class="dev-main">
            <div class="dev-top"><span class="dev-name">${esc(device.name || device.id)}</span></div>
            <div class="dev-sub">${editingAddress ? "修改连接地址" : "重命名设备"}</div>
          </div>
          <div class="dev-side">${form}</div>
        </div>`;
    }
    const connection = device.connection_status || "offline";
    const meta = deviceMeta(device);
    return `
      <article class="dev-row ${selected ? "selected" : ""} ${device.archived_at ? "archived" : ""} ${device.disabled_at && !device.archived_at ? "disabled" : ""}" data-device-id="${esc(device.id)}">
        <div class="dev-main">
          <div class="dev-top">
            <span class="dot ${deviceDot(device)}" aria-hidden="true"></span>
            <button type="button" class="dev-name name-button" data-action="edit-device-name" data-device-id="${esc(device.id)}" title="重命名设备">${esc(device.name || device.id)}</button>
            ${device.disabled_at ? "" : badge(connection)}
            ${deviceFlags(device, selected)}
            ${device.name && device.name !== device.id ? `<span class="dev-id">${esc(device.id)}</span>` : ""}
          </div>
          <div class="dev-meta">${meta.map((item) => `<span>${esc(item)}</span>`).join("")}</div>
          <div class="dev-sub">${renderDeviceSub(device)}</div>
          ${renderDeviceBanner(device)}
        </div>
        <div class="dev-side">${renderDeviceActions(device, selected)}</div>
      </article>`;
  }

  function renderDevices() {
    const main = $("main");
    if (!main) return;
    const list = state.devices.filter(
      (device) => (state.showArchivedDevices || !device.archived_at) &&
        deviceMatchesFilter(device));
    const rows = list.map((device) => {
      const selected = state.screenDeviceId === device.id;
      const panel = selected ? renderDevicePanel(device) : "";
      return `<div class="dev-block">${renderDeviceRow(device, selected)}${panel}</div>`;
    }).join("");
    main.innerHTML = `
      <div class="page-head">
        <h2>设备管理</h2>
        <span class="muted">共 ${state.devices.filter((d) => !d.archived_at).length} 台</span>
        <label class="field checkbox"><input id="show-archived-devices" type="checkbox" ${state.showArchivedDevices ? "checked" : ""}><span>显示已删除</span></label>
        <span class="spacer"></span>
        <button type="button" class="small primary" data-action="open-device-wizard">添加设备</button>
      </div>
      ${renderSummary()}
      ${renderDeviceWizard()}
      ${renderPendingDevices()}
      ${rows ? `<div class="dev-list">${rows}</div>` : `<div class="card empty-state"><b>${state.deviceFilter && state.deviceFilter !== "all" ? "该状态下没有设备" : "还没有登记设备"}</b>${state.deviceFilter && state.deviceFilter !== "all" ? "切换上方筛选查看其他设备。" : "在手机上启动代理后，这里会出现待确认设备。"}</div>`}`;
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
    state.screenPreviewOpen = Boolean(window.matchMedia &&
      window.matchMedia("(max-width: 720px)").matches);
    if (state.view === "devices") renderDevices();
    fetchScreenshot(deviceId);
    refreshDeviceStatus(deviceId, false).catch(() => {});
    refreshDeviceApps(deviceId, false).catch(() => {});
  }

  function scrollPanelIntoView() {
    const panel = document.querySelector(".inline-panel");
    if (!panel) return;
    const rect = panel.getBoundingClientRect();
    if (rect.top < 0 || rect.top > window.innerHeight * 0.6) {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      panel.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    }
  }

  async function refreshDeviceStatus(deviceId, force) {
    if (!deviceId) return;
    const now = Date.now();
    if (!force && now - state.deviceStatusAt < 5000 &&
        state.deviceStatus[deviceId]) {
      return;
    }
    try {
      const data = await api("/api/devices/" + encodeURIComponent(deviceId) + "/status");
      state.deviceStatus[deviceId] = data.state || {};
      state.deviceStatusAt = Date.now();
    } catch (e) {
      if (force) toast(e.message);
      return;
    }
    if (state.view === "devices" && state.screenDeviceId === deviceId &&
        canAutoRenderDevices()) {
      renderDevices();
    }
  }

  function deviceAppsOf(deviceId) {
    return state.deviceApps[deviceId] || null;
  }

  async function refreshDeviceApps(deviceId, force) {
    if (!deviceId || state.deviceAppsBusy === deviceId) return;
    const now = Date.now();
    if (!force && now - state.deviceAppsAt < 60000 &&
        state.deviceApps[deviceId]) {
      return;
    }
    state.deviceAppsBusy = deviceId;
    if (state.view === "devices" && canAutoRenderDevices()) renderDevices();
    try {
      const query = force ? "?refresh=1" : "";
      const data = await api("/api/devices/" +
        encodeURIComponent(deviceId) + "/apps" + query);
      state.deviceApps[deviceId] = data || { apps: [] };
      state.deviceAppsAt = Date.now();
    } catch (e) {
      // 失败不缓存，下次打开面板会重新读取。
      state.deviceApps[deviceId] = { error: e.message || String(e) };
      if (force) toast(e.message);
    } finally {
      state.deviceAppsBusy = "";
      if (state.view === "devices" && state.screenDeviceId === deviceId &&
          canAutoRenderDevices()) {
        renderDevices();
      }
    }
  }

  async function runDeviceControl(deviceId, control) {
    if (!deviceId || !control || state.controlBusy) return;
    state.controlBusy = deviceId;
    renderDevices();
    try {
      const data = await api(
        "/api/devices/" + encodeURIComponent(deviceId) + "/control",
        { method: "POST", body: { action: control } });
      if (data.state && Object.keys(data.state).length) {
        state.deviceStatus[deviceId] = data.state;
        state.deviceStatusAt = Date.now();
      }
      toast(data.ok ? (data.message || CONTROL_LABELS[control] || "已执行")
        : (data.message || "控制失败"));
    } catch (e) {
      toast(e.message);
    } finally {
      state.controlBusy = "";
      if (state.view === "devices" && canAutoRenderDevices()) renderDevices();
    }
  }

  function createLiveDecoder(meta, generation) {
    const decoder = new VideoDecoder({
      output(frame) {
        try {
          if (generation !== liveGeneration || !state.screenLive) return;
          // 面板会随状态刷新重建，canvas 可能已换成新节点；每次绘制时
          // 重新取当前 canvas 和 context，避免画到已脱离文档的旧节点。
          const target = $("screen-live-canvas");
          if (!target) return;
          const context = target.getContext("2d");
          if (!context) return;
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
            decoder = createLiveDecoder(message, generation);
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
    if (state.screenDeviceId !== deviceId) return;
    if (patchScreenshotImage(deviceId, url)) return;
    if (canAutoRenderDevices()) renderDevices();
  }

  // 轮询截图时只替换画面节点，避免整页重写打断输入、菜单和滚动位置。
  function patchScreenshotImage(deviceId, url) {
    if (state.screenLive) return false;
    const panel = document.querySelector(
      '.inline-panel[data-device-id="' + (window.CSS && CSS.escape
        ? CSS.escape(deviceId) : deviceId) + '"]');
    if (!panel) return false;
    const frame = panel.querySelector(".screen-frame");
    if (!frame) return false;
    const img = frame.querySelector("img.screen-image");
    if (!img) return false;
    img.src = url;
    const note = panel.querySelector(".phone-note");
    if (note) {
      note.textContent = state.screenCached
        ? "当前显示上次截图（设备可能离线或取图失败） · " + fmtTime(state.screenCapturedAt)
        : "截图时间：" + fmtTime(state.screenCapturedAt);
    }
    return true;
  }

  // ------------------------------------------------------------ 设备控制
  function renderDevicePanel(device) {
    const status = deviceStatusOf(device.id);
    const online = device.connection_status === "online";
    const supported = controlSupported(device);
    const busy = state.controlBusy === device.id;
    const screen = renderScreenPanelInfo(device);
    const subParts = [device.address];
    if (device.last_seen_at) subParts.push("最后联系 " + fmtTime(device.last_seen_at));
    if (state.screenLive) subParts.push("实时画面");

    let controls = "";
    if (device.disabled_at) {
      controls = `<div class="ctrl-tip">设备已下线，画面与控制已停用。点击「恢复上线」后会自动重新连接。</div>`;
    } else if (online && supported) {
      controls = `
        <div class="state-chips">${renderStateChips(status)}</div>
        <div class="ctrl-btns preview-toggle-row">
          <button type="button" class="small" data-action="toggle-preview" data-device-id="${esc(device.id)}">${state.screenPreviewOpen ? "收起画面" : "查看画面"}</button>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label">电源</div>
          <div class="ctrl-btns">
            <button type="button" class="small" data-action="device-control" data-control="wake" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>点亮屏幕</button>
            <button type="button" class="small" data-action="device-control" data-control="unlock" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>解锁</button>
            <button type="button" class="small" data-action="device-control" data-control="screen_off" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>熄屏</button>
          </div>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label">显示</div>
          <div class="ctrl-btns">
            <button type="button" class="small ${status && status.brightness === 0 ? "active" : ""}" data-action="device-control" data-control="dim" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>最暗省电</button>
            <button type="button" class="small" data-action="device-control" data-control="restore_brightness" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>恢复亮度</button>
          </div>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label">声音</div>
          <div class="ctrl-btns">
            <button type="button" class="small ${status && status.muted ? "active" : ""}" data-action="device-control" data-control="mute" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>静音</button>
            <button type="button" class="small" data-action="device-control" data-control="unmute" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>恢复音量</button>
          </div>
        </div>
        <div class="ctrl-group">
          <div class="ctrl-label">更多</div>
          <div class="ctrl-btns">
            <button type="button" class="small ${status && status.stay_awake ? "active" : ""}" data-action="device-control" data-control="${status && status.stay_awake ? "stay_awake_off" : "stay_awake_on"}" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>保持常亮：${status && status.stay_awake ? "开" : "关"}</button>
            <button type="button" class="small" data-action="device-status" data-device-id="${esc(device.id)}" ${busy ? "disabled" : ""}>刷新状态</button>
          </div>
        </div>
        <div class="ctrl-tip">控制指令由代理核对设备身份后执行；任务执行期间会启用「插电常亮」，可能覆盖这里的常亮开关。</div>`;
    } else if (device.connection_status === "offline") {
      const info = reconnectInfo(device);
      const reconnecting = Boolean(info && info.active);
      controls = `<div class="ctrl-tip warn">${reconnecting
        ? `设备离线，代理正在自动重连${info.attempt ? "（第 " + info.attempt + " 次）" : ""}。恢复后可查看画面并控制。`
        : "设备离线，画面与控制不可用。可点击「重新连接」立即重试。"}</div>
        <div class="ctrl-btns"><button type="button" class="small" data-action="reconnect-device" data-device-id="${esc(device.id)}" ${reconnecting ? "disabled" : ""}>${reconnecting ? "重连中…" : "重新连接"}</button></div>`;
    } else if (device.connection_status === "identity_conflict") {
      controls = `<div class="ctrl-tip bad">当前地址上是另一台设备，已阻止执行与控制。请核对后修改地址。</div>`;
    } else if (!supported) {
      controls = `<div class="ctrl-tip">当前代理版本不支持设备控制，请升级代理后再使用。</div>`;
    } else {
      controls = `<div class="ctrl-tip">设备尚未就绪，暂时无法控制。</div>`;
    }

    const collapsed = state.screenPreviewOpen ? "" : " preview-collapsed";
    return `
      <section class="inline-panel${collapsed}" data-device-id="${esc(device.id)}" aria-label="屏幕与控制">
        <div class="panel-head">
          <div class="panel-title">
            <h3><span class="title-prefix">屏幕与控制 · </span>${esc(device.name || device.id)}</h3>
            <span class="sub">${esc(subParts.join(" · "))}</span>
          </div>
          <span class="spacer"></span>
          ${state.screenLive ? `<span class="badge status-online">实时</span>` : ""}
          <div class="panel-actions">
            <span class="only-desktop">
              ${state.screenLive
                ? `<button type="button" class="small danger" data-action="stop-live-screen">停止实时</button>`
                : `<button type="button" class="small" data-action="start-live-screen" ${online && screen.supportsLive ? "" : "disabled"}>开启实时画面</button>`}
              <button type="button" class="small" data-action="refresh-screen" ${(state.screenLoading || state.screenLive || !online) ? "disabled" : ""}>刷新</button>
              <button type="button" class="small" data-action="save-screen" ${(screen.hasImage && !state.screenLive) ? "" : "disabled"}>保存截图</button>
              <button type="button" class="small" data-action="fullscreen-screen" ${screen.canFullscreen ? "" : "disabled"}>全屏</button>
            </span>
            <details class="menu panel-more only-mobile">
              <summary aria-label="更多画面操作" title="更多画面操作">⋯</summary>
              <div class="menu-pop">
                ${state.screenLive
                  ? `<button type="button" data-action="stop-live-screen">停止实时</button>`
                  : `<button type="button" data-action="start-live-screen" ${online && screen.supportsLive ? "" : "disabled"}>开启实时画面</button>`}
                <button type="button" data-action="refresh-screen" ${(state.screenLoading || state.screenLive || !online) ? "disabled" : ""}>刷新画面</button>
                <button type="button" data-action="save-screen" ${(screen.hasImage && !state.screenLive) ? "" : "disabled"}>保存截图</button>
                <button type="button" data-action="fullscreen-screen" ${screen.canFullscreen ? "" : "disabled"}>全屏</button>
              </div>
            </details>
            <button type="button" class="small" data-action="close-screen">收起</button>
          </div>
        </div>
        <div class="panel-body">
          <div class="phone-wrap">
            ${screen.body}
            ${screen.status ? `<span class="phone-note">${esc(screen.status)}</span>` : ""}
            ${screen.note ? `<span class="phone-note">${esc(screen.note.replace(/<[^>]+>/g, ""))}</span>` : ""}
          </div>
          <div class="controls">${controls}${renderDeviceApps(device)}</div>
        </div>
      </section>`;
  }

  function renderDeviceApps(device) {
    if (device.disabled_at || device.archived_at) return "";
    if (device.connection_status !== "online") return "";
    if (!appsSupported(device)) {
      return `<div class="ctrl-group">
          <div class="ctrl-label">应用</div>
          <div class="ctrl-tip">当前代理版本不支持读取应用版本，请升级代理后再使用。</div>
        </div>`;
    }
    const data = deviceAppsOf(device.id);
    const busy = state.deviceAppsBusy === device.id;
    let body;
    if (data && data.error) {
      body = `<div class="ctrl-tip bad">读取失败：${esc(data.error)}</div>`;
    } else if (data && Array.isArray(data.apps)) {
      const rows = data.apps.map((app) => {
        const pkg = app.package
          ? `<span class="app-pkg">${esc(app.package)}</span>` : "";
        if (!app.installed) {
          return `<div class="app-row">
              <div class="app-main"><span class="app-name">${esc(app.label)}</span>${pkg}</div>
              <span class="app-missing">未安装</span>
            </div>`;
        }
        const version = app.version_name || "-";
        const updated = app.updated_at
          ? `<span class="app-updated">更新 ${esc(app.updated_at)}</span>` : "";
        return `<div class="app-row">
            <div class="app-main"><span class="app-name">${esc(app.label)}</span>${pkg}</div>
            <div class="app-side"><span class="app-ver">${esc(version)}</span>${updated}</div>
          </div>`;
      }).join("");
      body = `<div class="app-list">${rows}</div>`;
    } else if (busy) {
      body = `<div class="ctrl-tip">正在读取应用版本…</div>`;
    } else {
      body = `<div class="ctrl-tip">尚未读取应用版本。</div>`;
    }
    const noteText = data && data.captured_at
      ? `<span class="app-note">读取于 ${fmtTime(data.captured_at)}${data.cached ? "（缓存）" : ""}</span>`
      : "";
    return `<div class="ctrl-group">
        <div class="app-head">
          <span class="ctrl-label">应用</span>
          <span class="app-head-side">
            ${noteText}
            <button type="button" class="icon-button${busy ? " busy" : ""}" data-action="device-apps" data-device-id="${esc(device.id)}" aria-label="刷新应用版本" title="刷新应用版本" ${busy ? "disabled" : ""}>
              <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M13 8a5 5 0 1 1-1.5-3.6"/><path d="M13 3.4v2.9h-2.9"/></svg>
            </button>
          </span>
        </div>
        ${body}
      </div>`;
  }

  function renderStateChips(status) {
    if (!status) {
      return `<span class="chip off">状态读取中…</span>`;
    }
    const chips = [];
    if (status.battery != null) {
      chips.push(`<span class="chip info">电量 <b>${esc(status.battery)}%</b>${status.charging ? " · 充电中" : ""}</span>`);
    }
    chips.push(`<span class="chip ${status.screen_on ? "good" : "off"}">屏幕 <b>${status.screen_on ? "亮" : "熄灭"}</b></span>`);
    if (status.screen_on) {
      chips.push(`<span class="chip ${status.locked ? "warn" : "good"}">${status.locked ? "锁屏中" : "已解锁"}</span>`);
    }
    if (status.brightness_percent != null) {
      const dim = status.brightness === 0;
      chips.push(`<span class="chip ${dim ? "warn" : ""}">亮度 <b>${dim ? "最暗" : status.brightness_percent + "%"}</b>${dim ? "" : " · " + esc(status.brightness_mode || "")}</span>`);
    }
    if (status.volume_percent != null) {
      chips.push(`<span class="chip ${status.muted ? "warn" : ""}">${status.muted ? "已静音" : "音量 <b>" + status.volume_percent + "%</b>"}</span>`);
    }
    if (status.stay_awake != null) {
      chips.push(`<span class="chip ${status.stay_awake ? "info" : "off"}">常亮 <b>${status.stay_awake ? "开" : "关"}</b></span>`);
    }
    return chips.join("");
  }

  function renderScreenPanelInfo(device) {
    const supportsLive = liveSupported();
    const hasImage = Boolean(state.screenUrl);
    const name = device.name || device.id;
    let body = "";
    let status = "";
    if (state.screenLive) {
      const overlayHidden = state.screenLiveStatus === "实时" ? "hidden" : "";
      body = `<div class="screen-frame" id="screen-frame">
        <canvas id="screen-live-canvas" class="screen-image live-canvas"></canvas>
        <div id="screen-live-overlay" class="screen-placeholder live-overlay ${overlayHidden}">${esc(state.screenLiveStatus || "连接中")}</div>
      </div>`;
      status = state.screenLiveStatus || "连接中";
    } else if (state.screenUrl) {
      body = `<div class="screen-frame" id="screen-frame">
        <img class="screen-image" src="${state.screenUrl}" alt="设备 ${esc(name)} 的截图">
      </div>`;
      status = state.screenCached
        ? "当前显示上次截图（设备可能离线或取图失败） · " + fmtTime(state.screenCapturedAt)
        : "截图时间：" + fmtTime(state.screenCapturedAt);
    } else if (state.screenLoading) {
      body = `<div class="screen-placeholder">正在获取截图…</div>`;
      status = "按需获取中";
    } else if (state.screenError) {
      body = `<div class="screen-placeholder error">${esc(state.screenError)}</div>`;
    } else {
      body = `<div class="screen-placeholder">等待截图</div>`;
    }
    let note = "";
    if (!state.screenLive) {
      if (!supportsLive) {
        note = "当前浏览器不支持实时视频（WebCodecs），继续使用截图模式。";
      } else if (state.screenLiveFallback) {
        note = state.screenLiveFallback;
      }
    }
    return { body, status, note, canFullscreen: state.screenLive || hasImage, hasImage, supportsLive };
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
              <form id="user-password-form" class="inline-form row-form" data-username="${esc(user.username)}" novalidate>
                <input name="password" type="password" required aria-label="新密码" placeholder="新密码" autocomplete="new-password">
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
        <h2>用户管理</h2>
        <span class="muted">共 ${state.users.length} 个登录用户</span>
        <span class="spacer"></span>
      </div>
      <form id="user-create-form" class="card" novalidate>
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
        <div class="page-head"><h2>系统管理</h2><span class="spacer"></span>
          <button type="button" class="small" data-action="system-backup">立即备份</button>
</div>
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
        <h2>系统管理</h2>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="system-backup">立即备份</button>
      </div>
      ${state.systemError ? `<div class="card error">${esc(state.systemError)}</div>` : ""}
      <div class="device-grid">
        <section class="card">
          <h3>控制面版本</h3>
          <dl class="kv">
            <dt>版本号</dt><dd>${esc(version.version || version.app_version || "-")}</dd>
            <dt>发布日期</dt><dd>${esc(version.date || "-")}</dd>
            <dt>提交号</dt><dd>${esc(version.commit || version.build_id || "-")}</dd>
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

  async function loadAbout() {
    try {
      state.aboutInfo = await api("/api/about");
      state.aboutError = "";
    } catch (e) {
      state.aboutError = e.message;
    }
    if (state.view === "about") renderAbout();
  }

  function renderAbout() {
    const main = $("main");
    const info = state.aboutInfo;
    if (!info) {
      main.innerHTML = `
        <div class="page-head"><h2>关于本站</h2><span class="spacer"></span>
</div>
        <div class="card ${state.aboutError ? "" : "empty"}">${esc(state.aboutError || "加载中…")}</div>`;
      return;
    }
    const version = info.version || {};
    const seq = version.seq != null
      ? String(version.seq).padStart(2, "0") : "-";
    const days = (info.changelog || []).map((day) => `
      <section class="changelog-day">
        <h3>${esc(day.date)}</h3>
        <ul class="changelog-list">${(day.items || []).map((item) => `<li>${esc(item)}</li>`).join("")}</ul>
      </section>`).join("");
    main.innerHTML = `
      <div class="page-head">
        <h2>关于本站</h2>
        <span class="spacer"></span>
      </div>
      ${state.aboutError ? `<div class="card error">${esc(state.aboutError)}</div>` : ""}
      <section class="card about-intro">
        <h3>CoinPilot 控制台</h3>
        <p class="muted">多设备任务调度与运行管理平台。</p>
      </section>
      <section class="card about-version">
        <h3>当前版本</h3>
        <div class="about-version-line">
          <span class="about-version-no">v${esc(version.version || "-")}</span>
          ${version.dirty ? `<span class="badge status-unknown">本地修改</span>` : ""}
        </div>
        <dl class="kv">
          <dt>发布日期</dt><dd>${esc(version.date || "-")}</dd>
          <dt>当日序号</dt><dd>${esc(seq)}</dd>
          <dt>提交号</dt><dd>${esc(version.commit || "-")}</dd>
          <dt>接口版本</dt><dd>${esc(version.api_version || "-")}</dd>
        </dl>
      </section>
      <section class="card about-changelog">
        <h3>更新日志</h3>
        ${days || `<div class="muted">暂无更新记录</div>`}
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

  function taskTargetOptions(selected) {
    const options = [];
    state.devices.forEach((device) => {
      const value = "device:" + device.id;
      const status = STATUS_LABELS[device.connection_status] || device.connection_status || "离线";
      options.push(`<option value="${esc(value)}" ${value === selected ? "selected" : ""}>设备 · ${esc(device.name || device.id)}（${esc(status)}）</option>`);
    });
    state.groups.forEach((group) => {
      const value = "group:" + group.id;
      options.push(`<option value="${esc(value)}" ${value === selected ? "selected" : ""}>设备组 · ${esc(group.name)} (${group.device_ids.length} 台)</option>`);
    });
    return options.join("");
  }

  function targetBodyFromValue(value) {
    const text = String(value || "");
    if (text.indexOf("group:") === 0) return { group_id: text.slice(6) };
    if (text.indexOf("device:") === 0) return { device_id: text.slice(7) };
    return {};
  }

  function manualStateKey() {
    return "manual-" + Date.now().toString(36) + "-" +
      Math.random().toString(36).slice(2, 6);
  }

  function readBasketTarget() {
    const el = $("basket-target");
    if (el) return el.value;
    return state.taskBasket.target || "";
  }

  function collectBasketFromDom() {
    const P = window.CoinpilotPlan;
    const basket = state.taskBasket;
    const read = (id, fallback) => $(id) ? $(id).value : fallback;
    basket.name = read("basket-name", basket.name);
    basket.rounds = read("basket-rounds", basket.rounds);
    basket.taskInterval = read("basket-interval", basket.taskInterval);
    basket.target = read("basket-target", basket.target);
    const name = String(basket.name || "").trim();
    if (!name) return { ok: false, error: "请填写计划名称" };
    const rounds = P.parsePlanNumber(basket.rounds, { integer: true, min: 1, max: 100 });
    if (rounds.error) return { ok: false, error: "轮数：" + rounds.error };
    const interval = P.parsePlanNumber(basket.taskInterval, { min: 0 });
    if (interval.error) return { ok: false, error: "任务间隔：" + interval.error };
    return { ok: true, name, rounds: rounds.value, taskInterval: interval.value };
  }

  function collectTaskCenterPanel() {
    const found = taskByKey(state.taskCenterSelected);
    const panel = document.querySelector("#task-center-params [data-param-panel]");
    if (!found || !panel) return { ok: true, params: state.taskCenterParams || {} };
    const collected = window.CoinpilotPlan.collectParams(panel, found.task);
    if (collected.firstError) {
      showParamErrors(panel, collected.errors);
      const errorEl = $("task-center-error");
      if (errorEl) errorEl.textContent = "有参数填写不正确，请先修正标红的字段";
      return { ok: false, errors: collected.errors };
    }
    const errorEl = $("task-center-error");
    if (errorEl) errorEl.textContent = "";
    state.taskCenterParams = collected.params;
    return { ok: true, params: collected.params };
  }

  // 右侧参数面板与计划篮步骤列表的 HTML；整页渲染与点选任务后的局部刷新共用。
  function taskCenterPanelHtml(selected, basket) {
    const P = window.CoinpilotPlan;
    if (!P || !selected) return '<div class="plan-empty-more">没有可提交的任务</div>';
    const est = P.estimateOf(selected.task);
    return `
      <div class="plan-params-head">
        <div class="plan-params-title">
          <h3>${esc(selected.task.label)}</h3>
          <code class="task-key-chip">${esc(selected.task.key)}</code>
          <span class="plan-app-badge ${appColorClass(selected.app.key)}">${esc(selected.app.label)}</span>
          <span class="badge">${esc(est ? "预计 " + P.formatMinutes(est[0]) + "~" + P.formatMinutes(est[1]) : "预计耗时未知")}</span>
          ${basket.editingUid ? '<span class="badge accent">正在编辑计划篮步骤</span>' : ""}
        </div>
        <div class="muted small">${esc(selected.task.description || "")}</div>
      </div>
      ${P.renderParamPanel({
        task: selected.task, taskKey: selected.key,
        params: state.taskCenterParams, view: state.taskCenterView,
        prefix: "task-center", advOpen: false,
      })}
      <p class="error" id="task-center-error" role="alert"></p>
      <div class="form-actions end">
        <button type="button" class="small" data-action="task-direct-submit">直接提交</button>
        ${basket.editingUid
          ? `<button type="button" class="primary small" data-action="task-add-to-basket">更新步骤</button>
             <button type="button" class="small" data-action="task-cancel-edit">取消编辑</button>`
          : `<button type="button" class="primary small" data-action="task-add-to-basket">加入计划</button>`}
      </div>`;
  }

  function basketStepsHtml(basket) {
    const P = window.CoinpilotPlan;
    if (!P || !basket.steps.length) {
      return '<div class="plan-empty-more">计划篮为空：在上方选好任务和参数后点「加入计划」，或从模板载入。</div>';
    }
    return P.renderStepList({
      steps: basket.steps, selectedUid: basket.selectedUid,
      lookup: (key) => taskByKey(key),
    });
  }

  // 点选任务后只刷新选中态、参数面板和计划篮步骤列表，
  // 不整页重绘，保留左侧任务列表的滚动位置。
  function updateTaskCenterPick() {
    const main = $("main");
    const panelCard = $("task-center-params");
    const P = window.CoinpilotPlan;
    const found = taskByKey(state.taskCenterSelected);
    if (!main || !panelCard || !P || !found) return false;
    const basket = state.taskBasket;
    main.querySelectorAll(".task-pick").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.taskKey === state.taskCenterSelected);
    });
    main.querySelectorAll(".task-group").forEach((group) => {
      group.classList.toggle("active", Boolean(group.querySelector(".task-pick.active")));
    });
    panelCard.innerHTML = taskCenterPanelHtml(found, basket);
    panelCard.scrollTop = 0;
    const stepsEl = $("task-basket-steps");
    if (stepsEl) stepsEl.innerHTML = basketStepsHtml(basket);
    // 单列布局（≤1100px）参数面板在列表下方，点选后滚到面板，
    // 免得用户还要越过整份任务列表自己往下找。
    if (window.matchMedia && window.matchMedia("(max-width: 1100px)").matches &&
        typeof panelCard.scrollIntoView === "function") {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      panelCard.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
    }
    return true;
  }

  async function renderTasks() {
    const main = $("main");
    try {
      await loadPlanData();
    } catch (e) {
      main.innerHTML = `<div class="card">加载任务目录失败：${esc(e.message)}</div>`;
      return;
    }
    const P = window.CoinpilotPlan;
    const tasks = catalogTasks();
    if (!state.taskCenterSelected || !taskByKey(state.taskCenterSelected)) {
      state.taskCenterSelected = tasks.length ? tasks[0].key : "";
      state.taskCenterParams = {};
      state.taskCenterView = "all";
    }
    const selected = taskByKey(state.taskCenterSelected);
    const basket = state.taskBasket;
    // 目标可能指向已删除/归档的设备或已删除的设备组，先校正再渲染，
    // 避免下拉框静默落到第一项而状态里还留着旧目标。
    const targetAlive = (value) => {
      const text = String(value || "");
      if (text.indexOf("device:") === 0) {
        return state.devices.some((item) => item.id === text.slice(7));
      }
      if (text.indexOf("group:") === 0) {
        return state.groups.some((item) => item.id === text.slice(6));
      }
      return false;
    };
    if (!targetAlive(basket.target)) {
      basket.target = state.devices.length
        ? "device:" + state.devices[0].id
        : (state.groups.length ? "group:" + state.groups[0].id : "");
    }
    const targetOptions = taskTargetOptions(basket.target);
    const panelHtml = taskCenterPanelHtml(selected, basket);
    // 任务按 APP 分组展示，可整组收起；默认只展开第一组，
    // 若当前选中的任务在其他组，那一组也默认展开，避免选中项被藏起来。
    const taskGroups = [];
    tasks.forEach((item) => {
      const last = taskGroups[taskGroups.length - 1];
      if (last && last.app.key === item.app.key) last.items.push(item);
      else taskGroups.push({ app: item.app, items: [item] });
    });
    const groupOpen = (group, index) => {
      const explicit = state.taskGroupOpen[group.app.key];
      if (typeof explicit === "boolean") return explicit;
      if (index === 0) return true;
      return Boolean(selected && selected.app.key === group.app.key);
    };
    const taskList = taskGroups.map((group, index) => {
      const open = groupOpen(group, index);
      const activeInside = group.items.some(
        (item) => item.key === state.taskCenterSelected);
      const items = group.items.map((item) => `
        <button type="button" class="task-pick${item.key === state.taskCenterSelected ? " active" : ""}" data-action="task-center-pick" data-task-key="${esc(item.key)}" title="${esc(item.app.label)} · ${esc(item.task.label)} (${esc(item.task.key)})">
          <span class="task-pick-name">${esc(item.task.label)}</span>
          <span class="task-pick-key">${esc(item.task.key)}</span>
        </button>`).join("");
      return `
        <div class="task-group${open ? " open" : ""}${activeInside ? " active" : ""}">
          <button type="button" class="task-group-head" data-action="task-group-toggle" data-app-key="${esc(group.app.key)}" aria-expanded="${open ? "true" : "false"}">
            <span class="task-group-label">${esc(group.app.label)}</span>
            <span class="task-group-caret" aria-hidden="true">▸</span>
            <span class="task-group-count">${group.items.length}</span>
          </button>
          <div class="task-group-items">${items}</div>
        </div>`;
    }).join("");
    const templateOptions = ['<option value="">选择模板…</option>'].concat(
      state.templates.map((template) =>
        `<option value="${esc(template.id)}">${esc(template.name)} · r${esc(template.revision)}</option>`)
    ).join("");
    const lookup = (key) => taskByKey(key);
    const enabledSteps = basket.steps.filter((step) => step.enabled !== false).length;
    const roundsNum = Number(basket.rounds);
    const estimate = P.planEstimate(basket.steps, lookup,
      Number.isFinite(roundsNum) && roundsNum > 0 ? roundsNum : 1);
    main.innerHTML = `
      <div class="page-head">
        <h2>任务中心</h2>
        <span class="muted small">选择任务 → 调整参数 → 加入计划 → 提交</span>
      </div>
      <div class="task-center-grid">
        <div class="card">
          <div class="card-head task-pick-head"><h3>选择任务</h3><span class="task-total-count">${tasks.length}</span></div>
          <div class="task-pick-list">${taskList || '<div class="muted">没有可提交的任务</div>'}</div>
        </div>
        <div class="card" id="task-center-params">
          ${panelHtml}
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h3>计划篮</h3><span class="badge accent">${basket.steps.length} 步</span>
          <span class="muted small">与模板编辑共用同一个步骤列表${estimate ? " · 预计 " + esc(P.formatRange(estimate)) : ""}</span>
          <span class="spacer"></span>
          <select id="basket-template" class="basket-template-select">${templateOptions}</select>
          <button type="button" class="small" data-action="basket-load-template">从模板载入</button>
          <button type="button" class="link" data-action="basket-clear">清空</button>
        </div>
        <div id="task-basket-steps">${basketStepsHtml(basket)}</div>
        <div class="basket-bar">
          <label class="field">计划名称<input id="basket-name" type="text" value="${esc(basket.name)}"></label>
          <label class="field">轮数<input id="basket-rounds" type="text" inputmode="numeric" value="${esc(basket.rounds)}"></label>
          <label class="field">任务间隔（秒）<input id="basket-interval" type="text" value="${esc(basket.taskInterval)}"></label>
          <label class="field">目标<select id="basket-target">${targetOptions || '<option value="">暂无设备</option>'}</select></label>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="basket-save-template" ${basket.steps.length ? "" : "disabled"}>保存为模板</button>
          <button type="button" class="primary small" data-action="basket-submit" ${basket.steps.length && enabledSteps ? "" : "disabled"}>提交计划</button>
        </div>
        <p class="error" id="basket-error" role="alert"></p>
      </div>`;
  }

  // ------------------------------------------------------------ 运行与详情
  function jobTitle(job) {
    return job.title || "未命名作业";
  }

  function jobBackLabel() {
    const origin = state.jobOrigin || "runs";
    const meta = VIEW_META[origin];
    return meta ? `返回${meta.label}` : "返回列表";
  }

  // 返回按钮上写明确的动作，完整说明放在 title/aria-label。
  function jobBackShort() {
    const origin = state.jobOrigin || "runs";
    if (origin === "runs") return "← 返回列表";
    const meta = VIEW_META[origin] || VIEW_META.runs;
    return `← 返回${meta.label}`;
  }

  function deviceLabel(deviceId, deviceName) {
    if (!deviceName) return deviceId || "-";
    const id = String(deviceId || "");
    const tail = id.includes(":") ? id.split(":").pop() : id;
    return `${deviceName}（${tail.slice(-6)}）`;
  }

  // 详情页只展示设备名称，完整编号放在悬浮提示里。
  function jobDeviceName(job) {
    return job.device_name || job.device_id || "-";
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

  function jobPlanTooltip(job) {
    const tasks = job.tasks || [];
    if (!tasks.length) return "";
    return tasks.map((task, index) =>
      `${index + 1}. ${task.app_label || appLabel(task.app)} · ${task.task_label || task.task}`).join("\n");
  }

  function jobProgressHtml(job) {
    const progress = job.progress || {};
    const total = progress.total == null ? 0 : progress.total;
    const index = progress.index == null ? 0 : progress.index;
    let cls = "zero";
    if (progress.state === "running") cls = "running";
    else if (progress.state === "done") cls = "done";
    else if (progress.state === "unknown") cls = "unknown";
    return `<span class="job-progress ${cls}" title="${esc(jobPlanTooltip(job))}">${esc(index)}/${esc(total)}</span>`;
  }

  function jobCurrentHtml(job) {
    const progress = job.progress || {};
    const tooltip = jobPlanTooltip(job);
    if (progress.state === "running" && progress.current) {
      return `<span class="job-current live" title="${esc(tooltip)}">${esc(progress.current)}</span>`;
    }
    if (progress.state === "unknown" && progress.current) {
      return `<span class="job-current unknown" title="${esc(tooltip)}">${esc(progress.current)}</span>`;
    }
    return `<span class="job-current" title="${esc(tooltip)}">—</span>`;
  }

  function jobExecBrief(job) {
    const progress = job.progress || {};
    const total = progress.total == null ? 0 : progress.total;
    const index = progress.index == null ? 0 : progress.index;
    let text = `进度 ${index}/${total}`;
    if ((progress.state === "running" || progress.state === "unknown") &&
        progress.current) {
      text += ` · ${progress.current}`;
    } else if (progress.state === "queued") {
      text += " · 待执行";
    }
    return text;
  }

  function jobRow(job) {
    const source = job.source_label || job.source || "手动";
    const error = job.error ? String(job.error) : "";
    const statusCls = job.status === "unknown" ? " unknown" : (job.status === "failed" ? " failed" : "");
    return `
      <button type="button" class="job-row${statusCls}" data-action="open-job" data-job-id="${esc(job.id)}">
        <span class="job-status">${badge(job.status)}</span>
        <span class="job-main"><strong>${esc(jobTitle(job))}</strong><span class="job-title-sub">${esc(jobExecBrief(job))}</span></span>
        ${jobProgressHtml(job)}
        ${jobCurrentHtml(job)}
        <span class="job-device" title="${esc(deviceLabel(job.device_id, job.device_name))}">${esc(deviceLabel(job.device_id, job.device_name))}</span>
        <span class="job-id" title="${esc(job.id)}">${esc(job.id.slice(0, 12))}</span>
        <span class="job-source" title="${esc(source)}">${esc(source)}</span>
        <span class="job-time">${esc(fmtTime(job.created_at))}</span>
        <span class="job-duration">${esc(jobDuration(job))}</span>
        <span class="job-result${error ? " has-error" : ""}" title="${esc(error)}">${error ? esc(error.slice(0, 60)) : "—"}</span>
        ${job.status === "unknown" ? `<span class="job-go-btn">去处理 ›</span>` : ""}
      </button>`;
  }

  function jobListHtml(jobs) {
    const rows = jobs.map(jobRow).join("");
    if (!rows) return "";
    return `<div class="job-list">
      <div class="job-list-head" aria-hidden="true">
        <span class="job-status">状态</span>
        <span class="job-main">任务</span>
        <span class="job-progress">进度</span>
        <span class="job-current">当前任务</span>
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
    ["unknown", "结果未知"], ["succeeded", "成功"], ["failed", "失败"],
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
    const unknownCount = state.jobs.filter((job) => job.status === "unknown").length;
    const chips = FILTERS.map(([value, label]) => {
      const suffix = value === "unknown" && unknownCount ? ` ${unknownCount}` : "";
      return `<button type="button" data-action="set-run-filter" data-filter="${value}" class="${value === state.runFilter ? "active" : ""}${value === "unknown" && unknownCount ? " alert" : ""}">${label}${suffix}</button>`;
    }).join("");
    const rows = filteredJobs().map(jobRow).join("");
    const more = state.runsCursor
      ? `<div class="list-more"><button type="button" class="small" data-action="load-more-jobs" ${state.runsLoadingMore ? "disabled" : ""}>${state.runsLoadingMore ? "加载中…" : "加载更多"}</button></div>`
      : "";
    const unknownNotice = state.runFilter === "unknown" && unknownCount
      ? `<div class="panel-warning">结果未知的作业不会自动重试。请核对手机后进入详情，明确选择完成、确认未执行后重新排队或放弃。</div>`
      : "";
    main.innerHTML = `
      <div class="page-head">
        <h2>运行记录</h2>
        <span class="muted">共显示 ${filteredJobs().length} 个作业</span>
        <span class="spacer"></span>
      </div>
      <div class="runs-filter-bar"><div class="tabs">${chips}</div></div>
      ${unknownNotice}
      ${rows ? jobListHtml(filteredJobs()) : `<div class="card empty-state"><b>暂无作业</b>在设备管理页选择一台设备即可提交任务。</div>`}
      ${more}`;
    runsRenderKey = JSON.stringify([state.jobs, state.runFilter]);
  }

  function renderPending() {
    if (state.view !== "pending") return;
    const pending = state.jobs.filter((job) => job.status === "unknown");
    const main = $("main");
    main.innerHTML = `
      <div class="page-head">
        <h2>异常处理</h2>
        <span class="muted">${pending.length} 个结果未知作业</span>
        <span class="spacer"></span>
      </div>
      ${pending.length ? `<div class="panel-warning">结果未知的作业不会自动重试。请核对手机后进入详情，明确选择完成、确认未执行后重新排队或放弃。</div>
      ${jobListHtml(pending)}` :
        `<div class="card empty-state"><b>没有异常作业</b>只有结果文件缺失、租约到期失联或代理回报结果不确定时，作业才会出现在这里。</div>`}`;
    pendingRenderKey = JSON.stringify(pending);
  }

  function openJob(jobId, origin, options) {
    const opts = options || {};
    // 记住来源页，详情页的面包屑和「返回」才能回到用户刚才所在的位置。
    const from = origin || (state.selectedJobId && state.jobOrigin
      ? state.jobOrigin : state.view);
    resetOverlays();
    state.jobOrigin = VIEW_META[from] ? from : "runs";
    state.view = "runs";
    state.selectedJobId = jobId;
    state.currentJob = null;
    state.logAttemptId = null;
    state.logCursor = 0;
    state.logEntries = [];
    state.logGaps = [];
    state.logQuery = "";
    state.logFollow = true;
    state.logUnseen = 0;
    state.logStepOnly = false;
    state.logStepOpen = {};
    state.resolveNote = "";
    state.actionsKey = "";
    state.attachmentOpen = {};
    state.attachmentSeen = {};
    state.logLevelFilter = "all";
    state.eventsShowAll = false;
    state.eventsShowRaw = false;
    saveUiState();
    updateNav();
    renderRuns();
    if (!opts.skipHistory) pushRoute();
  }

  function goBackToJobOrigin() {
    const st = history.state;
    if (st && st.view === "runs" && st.jobId === state.selectedJobId && st.canGoBack) {
      history.back();
      return;
    }
    closeJob();
  }

  function closeJob(options) {
    const opts = options || {};
    const origin = state.jobOrigin || "runs";
    state.selectedJobId = null;
    state.currentJob = null;
    state.jobOrigin = null;
    state.logAttemptId = null;
    state.logCursor = 0;
    state.logEntries = [];
    state.logGaps = [];
    state.logQuery = "";
    state.logUnseen = 0;
    state.attachmentOpen = {};
    state.attachmentSeen = {};
    state.logLevelFilter = "all";
    state.eventsShowAll = false;
    state.eventsShowRaw = false;
    closeAttachmentPreview();
    saveUiState();
    if (origin === "runs") {
      updateNav();
      renderRuns();
      if (!opts.skipHistory) pushRoute({ replace: true });
      return;
    }
    // 从统计页点进作业时保留所选日期和矩阵选中项，不回到「今天」。
    if (origin === "stats") {
      setView("stats", { skipHistory: true, keepStatsDay: true });
      if (!opts.skipHistory) pushRoute({ replace: true });
      return;
    }
    setView(VIEW_META[origin] ? origin : "runs", { skipHistory: true });
    if (!opts.skipHistory) pushRoute({ replace: true });
  }

  function resultSteps(job) {
    const wrapper = job && job.result;
    const result = wrapper && wrapper.result;
    const steps = result && Array.isArray(result.steps) ? result.steps : [];
    return steps;
  }

  // 运行中由代理逐步上报的 step_finished 事件（结束前也能先看到已完成的步骤）。
  function liveSteps(job) {
    const steps = [];
    const seen = new Set();
    ((job && job.events) || []).forEach((event) => {
      if (event.kind !== "step_finished") return;
      const detail = event.detail;
      if (!detail || typeof detail !== "object") return;
      const key = detail.seq != null ? String(detail.seq) : "";
      if (key) {
        if (seen.has(key)) return;
        seen.add(key);
      }
      steps.push(detail);
    });
    return steps;
  }

  function displaySteps(job) {
    const steps = resultSteps(job);
    return steps.length ? steps : liveSteps(job);
  }

  function taskLabelFor(appKey, taskKey) {
    if (!taskKey) return "";
    const found = taskByKey((appKey || "") + "|" + taskKey);
    return found ? found.task.label : String(taskKey);
  }

  function appLabel(key) {
    if (!key) return "";
    const apps = (state.catalog && state.catalog.apps) || [];
    const found = apps.find((app) => app.key === key);
    return found ? found.label : key;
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
    const steps = displaySteps(job);
    if (!steps.length) return `<div class="muted">还没有步骤结果</div>`;
    const rows = steps.map((step, index) => {
      const app = appLabel(step.app);
      const name = step.name || taskLabelFor(step.app, step.task) ||
        step.item_id || "步骤";
      const appCls = appColorClass(step.app);
      const titleHtml = app
        ? `<span class="task-chip cn${appCls ? " " + appCls : ""}">${esc(app)}</span> ${esc(name)}`
        : esc(name);
      const outcome = step.outcome || step.status || "unknown";
      // 旧结果没有 entered 字段，回退到 attempted。
      const entered = step.entered !== undefined
        ? Boolean(step.entered) : Boolean(step.attempted);
      const parts = [];
      if (step.reason) parts.push(`<span>${esc(step.reason)}</span>`);
      if (step.error && step.error !== step.reason) {
        parts.push(`<span class="error">${esc(step.error)}</span>`);
      }
      if (entered && (outcome === "done" || outcome === "limit")) {
        parts.push(`<span class="muted">已执行</span>`);
      } else if (step.may_have_side_effects &&
                 ["blocked", "failed", "interrupted"].includes(outcome)) {
        parts.push(`<span class="muted" title="${esc(SIDE_EFFECT_TIP)}">可能已产生副作用</span>`);
      }
      if (Number(step.recoveries) > 0) {
        parts.push(`<span class="muted">已自动恢复 ${esc(step.recoveries)} 次</span>`);
      }
      const evidence = evidenceSummary(step.evidence);
      if (evidence) {
        parts.push(`<span class="muted" title="${esc(evidence)}">证据 ${esc(evidence.slice(0, 40))}${evidence.length > 40 ? "…" : ""}</span>`);
      }
      const incidents = Array.isArray(step.incidents) ? step.incidents : [];
      if (incidents.length) {
        // 步骤结果里记录的是现场目录完整路径，附件表里存的是目录名。
        const incidentIds = incidents.map((value) => {
          const text = String(value || "").replace(/[\\/]+$/, "");
          const parts2 = text.split(/[\\/]/);
          return parts2[parts2.length - 1] || "";
        }).filter(Boolean);
        parts.push(`<button type="button" class="button-link" data-action="jump-incident" data-incident-ids="${esc(incidentIds.join(","))}" title="${esc(incidents.join("\n"))}">事故现场 ${esc(incidents.length)} 份</button>`);
      }
      return `<div class="step-row" id="job-step-${index + 1}">
        <span class="step-no">步骤 ${index + 1}</span>
        ${stepBadge(outcome)}
        <span class="step-task">${titleHtml}</span>
        <span class="reason">${parts.join(" ") || "—"}</span>
      </div>`;
    }).join("");
    return `<div class="step-table">
      <div class="step-row head" aria-hidden="true">
        <span>步骤</span><span>结果</span><span>任务</span><span>原因</span>
      </div>
      ${rows}
    </div>`;
  }

  function jobSectionKeys(job) {
    const attempts = job.attempts || [];
    return {
      steps: JSON.stringify(displaySteps(job)),
      attempts: JSON.stringify(attempts),
      events: JSON.stringify([job.events || [], state.eventsShowAll,
        state.eventsShowRaw]),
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

  function attemptDuration(attempt) {
    const start = attempt.started_at || attempt.accepted_at;
    if (!start) return "-";
    const startMs = new Date(start).getTime();
    const end = attempt.finished_at
      ? new Date(attempt.finished_at).getTime() : Date.now();
    if (Number.isNaN(startMs) || Number.isNaN(end) || end < startMs) return "-";
    const seconds = Math.round((end - startMs) / 1000);
    if (seconds < 60) return `${seconds} 秒`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} 分 ${seconds % 60} 秒`;
    return `${Math.floor(minutes / 60)} 时 ${minutes % 60} 分`;
  }

  function leaseSummary(attempt) {
    const status = attempt.status;
    if (status === "unknown" || status === "expired") {
      return {
        cls: "expired", pill: "租约已过期",
        sub: `${fmtTime(attempt.lease_expires_at)} 后未再续约，结果未知`,
      };
    }
    if (["offered", "accepted", "running"].includes(status)) {
      return {
        cls: "ok", pill: `租约 #${attempt.lease_token} · 有效`,
        sub: `每 10 秒自动续约 · 当前到期 ${fmtTime(attempt.lease_expires_at)}`,
      };
    }
    return {
      cls: "done", pill: `租约 #${attempt.lease_token} · 已结束`,
      sub: `任务结束时释放（最近到期时间 ${fmtTime(attempt.lease_expires_at)}）`,
    };
  }

  function renderAttemptsHtml(job) {
    const attempts = job.attempts || [];
    if (!attempts.length) return `<div class="muted">还没有执行尝试</div>`;
    const latest = attempts[attempts.length - 1];
    const toggle = `<div class="lease-toggle-row">
      <span class="muted">共 ${attempts.length} 次尝试</span>
    </div>`;
    const cards = attempts.slice().reverse().map((attempt) => {
      const lease = leaseSummary(attempt);
      return `<div class="attempt-block">
        <div class="device-head">
          <strong>第 ${esc(attempt.number)} 次</strong>
          ${badge(attempt.status)}
          ${attempt.id === latest.id ? `<span class="attempt-latest" title="最近一次执行尝试" aria-label="最新一次尝试">最新</span>` : ""}
          <span class="muted">${esc(fmtTime(attempt.started_at || attempt.accepted_at))} – ${esc(fmtTime(attempt.finished_at))} · ${esc(attemptDuration(attempt))}</span>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="select-log" data-attempt-id="${esc(attempt.id)}">查看日志</button>
        </div>
        <dl class="kv">
          <dt>开始</dt><dd>${esc(fmtTime(attempt.started_at || attempt.accepted_at))}</dd>
          <dt>结束</dt><dd>${esc(fmtTime(attempt.finished_at))}</dd>
          <dt>耗时</dt><dd>${esc(attemptDuration(attempt))}</dd>
          <dt>租约</dt><dd><span class="lease-line"><span class="lease-pill ${lease.cls}">${esc(lease.pill)}</span><span class="muted">${esc(lease.sub)}</span></span></dd>
          ${attempt.error ? `<dt>错误</dt><dd>${esc(attempt.error)}</dd>` : ""}
          ${attempt.resolution ? `<dt>处理</dt><dd>${esc(attempt.resolution)} (${esc(fmtTime(attempt.resolved_at))})</dd>` : ""}
        </dl>
        <details class="attempt-extra">
          <summary>技术细节（尝试编号 / 租约编号 / 租约到期时间）</summary>
          <div class="extra-box">尝试编号：${esc(attempt.id)}<br>租约编号（lease_token）：${esc(attempt.lease_token)}<br>租约到期时间（lease_expires_at）：${esc(fmtTime(attempt.lease_expires_at))}</div>
        </details>
      </div>`;
    }).join("");
    return toggle + cards;
  }

  // 失败附件统一归档到“尝试 → 事故现场 → 文件”：同一事故的截图和文本
  // 归在一张可折叠卡片里，避免一次作业几十个附件平铺。
  const INCIDENT_ROLE_ORDER = ["before", "after", "start", "end"];
  const INCIDENT_ROLE_LABELS = {
    before: "失败前", after: "失败后", start: "开始", end: "结束",
  };

  function attachmentUrl(item) {
    return "/api/attachments/" + encodeURIComponent(item.id) + "/content";
  }

  function attachmentKind(item) {
    const path = String(item.relative_path || item.file_name || "");
    const lower = path.toLowerCase();
    const contentType = String(item.content_type || "");
    if (contentType.startsWith("image/")) {
      const match = /(?:^|[_-])(before|after|start|end)\.[a-z0-9]+$/.exec(lower);
      const role = match ? match[1] : "";
      const rank = role ? INCIDENT_ROLE_ORDER.indexOf(role)
        : INCIDENT_ROLE_ORDER.length;
      return {
        image: true, previewable: true, rank,
        label: role ? INCIDENT_ROLE_LABELS[role] : "截图",
      };
    }
    if (lower.endsWith(".json")) {
      return { image: false, previewable: true, rank: 10, label: "事故信息" };
    }
    if (lower.endsWith("log_tail.txt") || lower.endsWith(".log")) {
      return { image: false, previewable: true, rank: 11, label: "日志尾部" };
    }
    if (lower.endsWith(".xml")) {
      return { image: false, previewable: true, rank: 12, label: "界面结构" };
    }
    if (lower.endsWith(".txt") || contentType.startsWith("text/")) {
      return { image: false, previewable: true, rank: 13, label: "文本" };
    }
    return { image: false, previewable: false, rank: 19, label: "文件" };
  }

  function incidentTime(incidentId) {
    const match = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})_/
      .exec(String(incidentId || ""));
    if (!match) return null;
    const date = new Date(+match[1], +match[2] - 1, +match[3],
      +match[4], +match[5], +match[6]);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function fmtIncidentTime(date) {
    if (!date) return "-";
    const pad = (n) => String(n).padStart(2, "0");
    const now = new Date();
    const sameDay = date.getFullYear() === now.getFullYear() &&
      date.getMonth() === now.getMonth() && date.getDate() === now.getDate();
    const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
    return sameDay ? clock : `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${clock}`;
  }

  // incident_id 形如 20261219-224208_192.168.0.201_5555_kuaishou_看广告得金币_316，
  // 拆出可读的「应用 · 任务」，设备地址等原始信息留在 title 里。
  function incidentTitle(incidentId) {
    const raw = String(incidentId || "");
    if (!raw || raw === "_incident") return "未分组现场";
    const match = /^\d{8}-\d{6}_(.+)$/.exec(raw);
    const rest = match ? match[1] : raw;
    const parts = rest.split("_");
    if (parts.length >= 4) {
      const app = appLabel(parts[2]);
      const task = parts.slice(3).join("_").replace(/_\d+$/, "");
      if (task) return app ? `${app} · ${task}` : task;
    }
    return rest;
  }

  function buildAttachmentGroups(job) {
    const groups = [];
    (job.attempts || []).forEach((attempt) => {
      const summaries = new Map();
      (attempt.incidents || []).forEach((incident) => {
        if (incident && incident.incident_id) {
          summaries.set(incident.incident_id, incident);
        }
      });
      const byIncident = new Map();
      (attempt.attachments || []).forEach((item) => {
        const incidentId = item.incident_id || "_incident";
        let group = byIncident.get(incidentId);
        if (!group) {
          group = { attempt, incidentId, items: [],
            summary: summaries.get(incidentId) || null };
          byIncident.set(incidentId, group);
          groups.push(group);
        }
        group.items.push(item);
      });
    });
    groups.forEach((group) => {
      const ordered = group.items.slice().sort((a, b) => {
        const ka = attachmentKind(a);
        const kb = attachmentKind(b);
        if (ka.image !== kb.image) return ka.image ? -1 : 1;
        if (ka.rank !== kb.rank) return ka.rank - kb.rank;
        return String(a.relative_path || "").localeCompare(
          String(b.relative_path || ""));
      });
      group.images = ordered.filter((item) => attachmentKind(item).image);
      group.files = ordered.filter((item) => !attachmentKind(item).image);
      group.size = group.items.reduce(
        (sum, item) => sum + Number(item.size_bytes || 0), 0);
      const parsed = incidentTime(group.incidentId);
      if (parsed) {
        group.stamp = parsed.getTime();
      } else {
        const fallback = Date.parse(group.items[0].received_at || "");
        group.stamp = Number.isNaN(fallback) ? 0 : fallback;
      }
      group.key = group.attempt.id + "::" + group.incidentId;
    });
    groups.sort((a, b) => {
      const na = Number(a.attempt.number || 0);
      const nb = Number(b.attempt.number || 0);
      if (na !== nb) return na - nb;
      if (a.stamp !== b.stamp) return a.stamp - b.stamp;
      return a.incidentId.localeCompare(b.incidentId);
    });
    return groups;
  }

  function renderIncidentHtml(group) {
    const open = Boolean(state.attachmentOpen[group.key]);
    const summary = group.summary || {};
    const parsed = incidentTime(group.incidentId);
    const time = parsed ? fmtIncidentTime(parsed)
      : fmtTime(group.items[0].received_at);
    const title = summary.task
      ? (summary.app ? `${appLabel(summary.app)} · ${summary.task}` : summary.task)
      : incidentTitle(group.incidentId);
    const reason = summary.reason ? String(summary.reason) : "";
    const recoveries = Number(summary.recoveries || 0);
    const thumbs = group.images.slice(0, 3).map((item) => {
      const kind = attachmentKind(item);
      return `<img class="incident-thumb" src="${esc(attachmentUrl(item))}" alt="${esc(kind.label)}" loading="lazy">`;
    }).join("");
    const shots = group.images.map((item) => {
      const kind = attachmentKind(item);
      return `<button type="button" class="incident-shot" data-action="preview-attachment" data-attachment-id="${esc(item.id)}" title="${esc(item.file_name || kind.label)}">
          <img src="${esc(attachmentUrl(item))}" alt="${esc(kind.label)}" loading="lazy">
          <span class="incident-shot-label">${esc(kind.label)}</span>
        </button>`;
    }).join("");
    const files = group.files.map((item) => {
      const kind = attachmentKind(item);
      const url = attachmentUrl(item);
      const name = item.file_name || item.relative_path || "附件";
      return `<div class="incident-file">
          <span class="attachment-tag">${esc(kind.label)}</span>
          <span class="incident-file-name" title="${esc(item.relative_path || name)}">${esc(name)}</span>
          <span class="muted">${esc(fmtBytes(item.size_bytes))}</span>
          <span class="spacer"></span>
          ${kind.previewable ? `<button type="button" class="small" data-action="preview-attachment" data-attachment-id="${esc(item.id)}">查看</button>` : ""}
          <a class="small-link" href="${esc(url)}" download="${esc(name)}">下载</a>
        </div>`;
    }).join("");
    return `
      <div class="incident-block${open ? " open" : ""}" data-incident-key="${esc(group.key)}" data-incident-id="${esc(group.incidentId)}">
        <button type="button" class="incident-head" data-action="toggle-incident" data-incident-key="${esc(group.key)}" aria-expanded="${open ? "true" : "false"}">
          <span class="incident-caret" aria-hidden="true">▸</span>
          <span class="incident-time">${esc(time)}</span>
          <span class="incident-title" title="${esc(group.incidentId)}">${esc(title)}</span>
          ${reason ? `<span class="incident-reason" title="${esc(reason)}">${esc(reason)}</span>` : ""}
          ${recoveries > 0 ? `<span class="muted incident-recoveries">恢复 ${esc(recoveries)} 次</span>` : ""}
          <span class="spacer"></span>
          ${thumbs ? `<span class="incident-thumbs">${thumbs}</span>` : ""}
          <span class="muted incident-count">${esc(group.items.length)} 个文件</span>
        </button>
        <div class="incident-body${open ? "" : " hidden"}">
          ${shots ? `<div class="incident-shots">${shots}</div>` : ""}
          ${files ? `<div class="incident-files">${files}</div>` : ""}
        </div>
      </div>`;
  }

  function renderAttachmentsHtml(job) {
    const groups = buildAttachmentGroups(job);
    if (!groups.length) return `<div class="muted">没有现场附件</div>`;
    // 默认全部折叠；只保留用户手动展开的状态，轮询重绘不丢。
    groups.forEach((group) => {
      if (!state.attachmentOpen[group.key]) {
        state.attachmentOpen[group.key] = false;
      }
    });
    const totalFiles = groups.reduce((sum, group) => sum + group.items.length, 0);
    const totalSize = groups.reduce((sum, group) => sum + group.size, 0);
    const anyOpen = groups.some((group) => state.attachmentOpen[group.key]);
    const attemptGroups = [];
    groups.forEach((group) => {
      const last = attemptGroups[attemptGroups.length - 1];
      if (last && last.attempt.id === group.attempt.id) {
        last.groups.push(group);
      } else {
        attemptGroups.push({ attempt: group.attempt, groups: [group] });
      }
    });
    const showAttemptHead = attemptGroups.length > 1;
    const toolbar = `<div class="attachment-summary-row">
      <span class="attachment-summary muted">${groups.length} 个事故现场 · ${totalFiles} 个文件 · ${esc(fmtBytes(totalSize))}</span>
      <span class="spacer"></span>
      <div class="attachment-toolbar">
        <button type="button" class="small" data-action="toggle-all-incidents">${anyOpen ? "全部折叠" : "全部展开"}</button>
        <button type="button" class="small" data-action="download-attachments-zip">打包下载 ZIP</button>
      </div>
    </div>`;
    return toolbar + attemptGroups.map(({ attempt, groups: list }) => {
      const head = showAttemptHead ? `
        <div class="attachment-attempt-head">
          <strong>第 ${esc(attempt.number)} 次尝试</strong>
          ${badge(attempt.status)}
          <span class="muted">${esc(list.length)} 个事故</span>
        </div>` : "";
      return head + list.map(renderIncidentHtml).join("");
    }).join("");
  }

  // ------------------------------------------------------------ 附件预览
  function openAttachmentPreview(attachmentId) {
    const job = state.currentJob;
    if (!job) return;
    const groups = buildAttachmentGroups(job);
    for (const group of groups) {
      const item = group.items.find((candidate) => candidate.id === attachmentId);
      if (!item) continue;
      if (attachmentKind(item).image) {
        const entries = [];
        groups.forEach((each) => {
          each.images.forEach((image) => entries.push({ item: image, group: each }));
        });
        let index = entries.findIndex((entry) => entry.item.id === attachmentId);
        if (index < 0) index = 0;
        showAttachmentPreview({ entries, index, single: null });
      } else {
        showAttachmentPreview({ entries: [], index: -1, single: { item, group } });
      }
      return;
    }
  }

  function currentPreviewEntry() {
    if (!attachmentPreview) return null;
    if (attachmentPreview.single) return attachmentPreview.single;
    return attachmentPreview.entries[attachmentPreview.index] || null;
  }

  function showAttachmentPreview(preview) {
    const root = $("attachment-modal");
    if (!root) return;
    if (!attachmentPreview) preview.previousFocus = document.activeElement;
    else preview.previousFocus = attachmentPreview.previousFocus;
    attachmentPreview = preview;
    root.classList.remove("hidden");
    overlayPush("attachment");
    renderAttachmentPreview();
    const closeBtn = $("attachment-modal-close");
    if (closeBtn) closeBtn.focus();
  }

  function closeAttachmentPreview() {
    if (!attachmentPreview) return;
    const previousFocus = attachmentPreview.previousFocus;
    attachmentPreview = null;
    const root = $("attachment-modal");
    if (root) root.classList.add("hidden");
    const body = $("attachment-modal-body");
    if (body) body.innerHTML = "";
    overlayClosed("attachment");
    if (previousFocus && typeof previousFocus.focus === "function") {
      try { previousFocus.focus(); } catch (e) {}
    }
  }

  function stepAttachmentPreview(delta) {
    if (!attachmentPreview || attachmentPreview.single) return;
    const count = attachmentPreview.entries.length;
    if (count < 2) return;
    attachmentPreview.index =
      (attachmentPreview.index + delta + count) % count;
    renderAttachmentPreview();
  }

  function previewEntryMatches(entry) {
    const current = currentPreviewEntry();
    return Boolean(current && current.item.id === entry.item.id);
  }

  function renderAttachmentPreview() {
    const preview = attachmentPreview;
    const entry = currentPreviewEntry();
    if (!preview || !entry) return;
    const item = entry.item;
    const kind = attachmentKind(item);
    const url = attachmentUrl(item);
    const title = $("attachment-modal-title");
    const meta = $("attachment-modal-meta");
    const body = $("attachment-modal-body");
    const prevBtn = $("attachment-modal-prev");
    const nextBtn = $("attachment-modal-next");
    const download = $("attachment-modal-download");
    const navigating = !preview.single && preview.entries.length > 1;
    if (title) title.textContent = item.file_name || item.relative_path || "附件";
    if (meta) {
      const bits = [];
      if (entry.group) {
        bits.push(incidentTitle(entry.group.incidentId));
        bits.push(fmtIncidentTime(incidentTime(entry.group.incidentId)));
      }
      bits.push(kind.label);
      bits.push(fmtBytes(item.size_bytes));
      bits.push(fmtTime(item.received_at));
      if (navigating) {
        bits.push(`${preview.index + 1} / ${preview.entries.length}`);
      }
      meta.textContent = bits.join(" · ");
    }
    if (prevBtn) prevBtn.classList.toggle("hidden", !navigating);
    if (nextBtn) nextBtn.classList.toggle("hidden", !navigating);
    if (download) {
      download.href = url;
      download.setAttribute("download", item.file_name || "attachment");
    }
    if (!body) return;
    if (kind.image) {
      body.innerHTML = "";
      const img = new Image();
      img.className = "attachment-preview-image";
      img.alt = item.file_name || kind.label;
      img.onerror = () => {
        if (attachmentPreview !== preview || !previewEntryMatches(entry)) return;
        body.innerHTML = `<div class="attachment-preview-loading error">图片加载失败</div>`;
      };
      img.src = url;
      body.appendChild(img);
    } else {
      body.innerHTML = `<div class="attachment-preview-loading muted">加载中…</div>`;
      loadAttachmentText(item, preview, entry).catch(() => {});
    }
  }

  async function loadAttachmentText(item, preview, entry) {
    const body = $("attachment-modal-body");
    if (!body) return;
    let response;
    try {
      response = await fetch(attachmentUrl(item), { credentials: "same-origin" });
    } catch (e) {
      if (attachmentPreview !== preview || !previewEntryMatches(entry)) return;
      body.innerHTML = `<div class="attachment-preview-loading error">无法连接服务器</div>`;
      return;
    }
    if (attachmentPreview !== preview || !previewEntryMatches(entry)) return;
    if (!response.ok) {
      body.innerHTML = `<div class="attachment-preview-loading error">读取失败 (${esc(response.status)})</div>`;
      return;
    }
    let text = await response.text();
    if (attachmentPreview !== preview || !previewEntryMatches(entry)) return;
    if (String(item.content_type || "").includes("json")) {
      try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (e) {}
    }
    const limit = 200000;
    const truncated = text.length > limit;
    if (truncated) text = text.slice(0, limit);
    body.innerHTML = "";
    if (truncated) {
      const note = document.createElement("div");
      note.className = "muted attachment-preview-note";
      note.textContent = `内容较长，仅显示前 ${limit} 个字符，完整内容请下载查看。`;
      body.appendChild(note);
    }
    const pre = document.createElement("pre");
    pre.className = "attachment-preview-text";
    pre.textContent = text;
    body.appendChild(pre);
  }

  function fmtClock(value) {
    if (!value) return "-";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleTimeString("zh-CN", { hour12: false });
  }

  function eventAttemptNumber(job, attemptId) {
    const found = (job.attempts || []).find((attempt) => attempt.id === attemptId);
    return found ? found.number : 0;
  }

  function incidentTaskInfo(incidentId) {
    const match = /^\d{8}-\d{6}_[^_]+_[^_]+_([^_]+)_(.+)_\d+$/.exec(incidentId || "");
    if (!match) return { app: "", task: "" };
    return { app: match[1], task: match[2] };
  }

  function buildEventItems(job) {
    const events = (job.events || []).filter((event) => event &&
      typeof event.kind === "string" && !event.kind.startsWith("step_"));
    const groups = [];
    events.forEach((event) => {
      if (event.kind === "attachment_received") {
        const detail = event.detail || {};
        const last = groups[groups.length - 1];
        if (last && last.type === "attachments" &&
            last.attemptId === detail.attempt_id &&
            last.incidentId === detail.incident_id) {
          last.files.push(detail);
          last.size += Number(detail.size_bytes || 0);
          return;
        }
        groups.push({
          type: "attachments", ts: event.ts, t: fmtClock(event.ts),
          attemptId: detail.attempt_id, incidentId: detail.incident_id,
          files: [detail], size: Number(detail.size_bytes || 0),
        });
        return;
      }
      groups.push({ type: "event", ts: event.ts, t: fmtClock(event.ts),
        event });
    });
    return groups.reverse();
  }

  function describeEventItem(item, job) {
    if (item.type === "attachments") {
      const info = incidentTaskInfo(item.incidentId);
      const number = eventAttemptNumber(job, item.attemptId);
      const taskText = info.app || info.task
        ? (info.app ? `${appLabel(info.app)} · ${info.task}` : info.task)
        : "失败现场";
      const bits = [];
      if (number) bits.push(`第 ${number} 次尝试`);
      bits.push(taskText);
      bits.push(fmtBytes(item.size));
      return {
        dot: "attach",
        title: `收到 ${item.files.length} 个现场附件`,
        sub: bits.join(" · "),
        raw: JSON.stringify({
          kind: "attachment_received", attempt_id: item.attemptId,
          incident_id: item.incidentId,
          files: item.files.map((file) => file.relative_path),
          size_bytes: item.size,
        }, null, 2),
      };
    }
    const event = item.event;
    const detail = event.detail || {};
    const actor = event.actor || "系统";
    const number = detail.attempt_id
      ? eventAttemptNumber(job, detail.attempt_id) : 0;
    const attemptLabel = number ? `第 ${number} 次尝试` : "";
    const raw = JSON.stringify(event, null, 2);
    switch (event.kind) {
      case "job_created":
        return {
          dot: "info", title: "创建作业",
          sub: `管理员 ${actor} · 来源：${detail.source === "schedule" ? "定时" : detail.source === "retry" ? "重试" : "手动"}`,
          raw,
        };
      case "job_dispatched":
        return {
          dot: "info", title: `派发到设备 · ${attemptLabel}`,
          sub: `租约 #${detail.lease_token} · 等待设备接收`, raw,
        };
      case "attempt_accepted":
        return { dot: "info", title: `设备已接收 ${attemptLabel}`, sub: "", raw };
      case "attempt_started":
        return { dot: "info", title: `${attemptLabel}开始执行`, sub: "", raw };
      case "attempt_rejected":
        return {
          dot: "warn", title: `设备拒绝 ${attemptLabel}`,
          sub: detail.reason || "", raw,
        };
      case "job_cancel_requested":
        return {
          dot: "warn", title: "请求取消作业",
          sub: `管理员 ${actor} 请求取消作业，等待设备停止当前任务`, raw,
        };
      case "job_cancelled":
        return { dot: "warn", title: "作业已取消", sub: "", raw };
      case "job_requeued": {
        const reason = detail.reason === "manual_retry" ? "手动重试"
          : detail.reason === "lease_expired_unaccepted" ? "租约到期未被接收"
            : (detail.reason || "");
        return {
          dot: "warn", title: "作业重新排队",
          sub: `管理员 ${actor} · ${reason}`, raw,
        };
      }
      case "job_finished": {
        const map = {
          succeeded: ["作业结束：成功", "ok"],
          failed: ["作业结束：失败", "fail"],
          cancelled: ["作业结束：已取消", "warn"],
        };
        const pair = map[detail.outcome] || [`作业结束：${detail.outcome}`, "warn"];
        const attempt = (job.attempts || []).find(
          (item2) => item2.id === detail.attempt_id);
        const reason = attempt && attempt.error ? `原因：${attempt.error}` : "";
        return {
          dot: pair[1], title: `${pair[0]} · ${attemptLabel}`,
          sub: reason, raw,
        };
      }
      case "job_unknown":
        return {
          dot: "warn", title: "作业结果未知", sub: detail.reason || "", raw,
        };
      case "job_unknown_resolved": {
        const decisionMap = {
          complete: "标记完成", requeue: "重新排队", abandon: "放弃",
        };
        const bits = [`管理员 ${actor}`,
          decisionMap[detail.decision] || detail.decision || ""];
        if (detail.note) bits.push(detail.note);
        return {
          dot: "info", title: "处理结果未知作业",
          sub: bits.filter(Boolean).join(" · "), raw,
        };
      }
      case "device_connection":
        return {
          dot: detail.status === "online" ? "ok" : "warn",
          title: `设备${detail.status === "online" ? "上线" : "离线"}`,
          sub: "", raw,
        };
      case "device_paused":
        return { dot: "warn", title: "设备暂停派发", sub: detail.reason || "", raw };
      case "device_resumed":
        return { dot: "info", title: "设备恢复派发", sub: "", raw };
      default: {
        const detailText = Object.keys(detail).length
          ? JSON.stringify(detail) : "";
        return { dot: "info", title: event.kind, sub: detailText, raw };
      }
    }
  }

  function renderEventsHtml(job) {
    const items = buildEventItems(job).map((item) =>
      Object.assign({}, item, describeEventItem(item, job)));
    if (!items.length) return `<div class="muted">暂无设备事件</div>`;
    const shown = state.eventsShowAll ? items : items.slice(0, 15);
    const rows = shown.map((item) => `<div class="event-row">
        <span class="ev-time">${esc(item.t)}</span>
        <span class="ev-title"><i class="ev-dot ${item.dot}"></i><span>${esc(item.title)}</span></span>
        <span class="ev-sub">${esc(item.sub || "—")}</span>
        <div class="ev-raw">${esc(item.raw)}</div>
      </div>`).join("");
    const more = items.length > 15
      ? `<div class="event-more"><button type="button" class="small" data-action="toggle-events-all">${state.eventsShowAll ? "收起" : `显示全部 ${items.length} 条`}</button></div>`
      : "";
    return `<div class="event-row head" aria-hidden="true"><span>时间</span><span>事件</span><span>详情</span></div>${rows}${more}`;
  }

  // ------------------------------------------------------------ 计划快照（精简可视化）
  function planOfSnapshot(snapshot) {
    if (!snapshot || typeof snapshot !== "object") return null;
    const plan = snapshot.plan;
    return plan && typeof plan === "object" ? plan : snapshot;
  }

  function exprExplain(value) {
    if (typeof value !== "string") return "";
    const match = /^(random|randint|uniform)\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)$/i.exec(value.trim());
    if (match) {
      const word = match[1].toLowerCase() === "randint" ? "每次随机取整数" : "每次随机取";
      return `${word} ${match[2]}–${match[3]} 之间的值`;
    }
    if (/^choice\(/i.test(value.trim())) return "每次从给定选项中随机选一个";
    if (/^(random|randint|uniform|choice)\(/i.test(value.trim())) return `随机表达式：${value}`;
    return "";
  }

  function snapshotValueText(value, unit) {
    const suffix = unit || "";
    if (typeof value === "string" && window.CoinpilotPlan.isExpression(value)) {
      const match = /^(random|randint|uniform)\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)$/i.exec(value.trim());
      const text = match ? `随机 ${match[2]}–${match[3]}${suffix}` : value;
      const tip = value + (exprExplain(value) ? " · " + exprExplain(value) : "");
      return `<b title="${esc(tip)}">${esc(text)}</b>`;
    }
    if (typeof value === "boolean") return `<b>${value ? "开启" : "关闭"}</b>`;
    return `<b>${esc(String(value))}${esc(suffix)}</b>`;
  }

  function snapshotParamChips(item) {
    const appKey = item.app || "";
    const found = taskByKey(appKey + "|" + item.task);
    const specs = found ? (found.task.params || []) : [];
    const params = item.params || {};
    const P = window.CoinpilotPlan;
    const chips = Object.keys(params).map((name) => {
      const spec = specs.find((s) => s.name === name) || null;
      const value = params[name];
      if (spec && !P.isModified(spec, value)) return "";
      const expr = P.isExpression(value);
      const unit = spec && spec.unit ? " " + spec.unit : "";
      const label = spec ? spec.label : name;
      const defaultText = spec
        ? `（默认 ${typeof spec.default === "boolean" ? (spec.default ? "开启" : "关闭") : spec.default + (spec.unit ? " " + spec.unit : "")}）`
        : "（任务目录中未找到该参数）";
      const title = `${label}${spec ? "：" + spec.description : ""}${defaultText}`;
      const shown = expr ? String(value) : String(value) + unit;
      return `<span class="pchip${expr ? " expr" : ""}" title="${esc(title)}"><span class="pk">${esc(label)}</span><b>${expr ? '<span class="expr-chip">ƒ</span> ' : ""}${esc(shown)}</b></span>`;
    }).filter(Boolean);
    if (!chips.length) return `<span class="snap-default">全部使用默认值</span>`;
    return chips.join("");
  }

  function renderSnapshotCard(job) {
    const snapshot = job.plan_snapshot;
    const head = `<div class="snapshot-head">
      <h3>执行计划</h3>
      <span class="sub muted">提交时的实际参数</span>
      <span class="spacer"></span>
      <div class="seg" role="tablist">
        <button type="button" data-action="snapshot-mode" data-mode="visual" class="${state.snapshotMode === "visual" ? "active" : ""}">可视化</button>
        <button type="button" data-action="snapshot-mode" data-mode="json" class="${state.snapshotMode === "json" ? "active" : ""}">JSON</button>
      </div>
      ${state.snapshotMode === "json" ? '<button type="button" class="small" data-action="copy-snapshot-json">复制 JSON</button>' : ""}
    </div>`;
    if (state.snapshotMode === "json") {
      return head + `<pre class="snapshot-json">${esc(JSON.stringify(snapshot == null ? {} : snapshot, null, 2))}</pre>`;
    }
    const plan = planOfSnapshot(snapshot);
    if (!plan) {
      return head + `<div class="muted">没有可展示的计划参数，可切换到 JSON 查看原始快照。</div>`;
    }
    const tasks = Array.isArray(plan.tasks) ? plan.tasks
      : (snapshot && Array.isArray(snapshot.tasks) ? snapshot.tasks : []);
    if (!tasks.length) {
      return head + `<div class="muted">没有可展示的计划参数，可切换到 JSON 查看原始快照。</div>`;
    }
    const facts = [];
    const addFact = (label, html) => facts.push(`<div class="cfg-item"><span class="cfg-label">${esc(label)}</span><span class="cfg-value">${html}</span></div>`);
    if (plan.rounds != null) addFact("轮数", snapshotValueText(plan.rounds, " 轮"));
    if (plan.task_interval != null) addFact("任务间隔", snapshotValueText(plan.task_interval, " 秒"));
    if (plan.round_interval != null) addFact("轮间隔", snapshotValueText(plan.round_interval, " 秒"));
    if (plan.app_switch_interval != null) addFact("应用切换间隔", snapshotValueText(plan.app_switch_interval, " 秒"));
    if (plan.resume && typeof plan.resume === "object") {
      let text = plan.resume.enabled ? "<b>开启</b>" : "<b>关闭</b>";
      if (plan.resume.enabled && plan.resume.max_attempts != null) {
        text += ` · 最多 ${esc(plan.resume.max_attempts)} 次`;
      }
      addFact("断点续跑", text);
    }
    const rows = tasks.map((item, index) => {
      if (!item || typeof item !== "object") return "";
      const appKey = item.app || plan.default_app || "";
      const found = taskByKey(appKey + "|" + item.task);
      const label = found ? found.task.label : (item.label || item.task || "任务");
      const enabled = item.enabled !== false;
      return `<div class="snap-row">
        <span class="snap-no">${index + 1}</span>
        <span class="snap-task"><b title="${esc(appKey + " · " + item.task)}">${esc(label)}</b>${enabled ? "" : '<span class="off">已停用</span>'}</span>
        <span class="snap-params">${snapshotParamChips(item)}</span>
      </div>`;
    }).join("");
    return head +
      (facts.length ? `<div class="snap-config">${facts.join("")}</div>` : "") +
      `<div class="snap-hint">只显示与默认值不同的参数，其余均为默认值；完整参数说明可在「任务中心」查看。<button type="button" class="link" data-action="goto-task-center">去任务中心 →</button></div>` +
      `<div class="snap-table"><div class="snap-row head"><span></span><span>任务</span><span class="snap-params">非默认参数</span></div>${rows}</div>`;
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

  function snapshotSummaryText(job) {
    const plan = planOfSnapshot(job && job.plan_snapshot);
    if (!plan) return "提交时的实际参数";
    const tasks = Array.isArray(plan.tasks) ? plan.tasks.length : 0;
    const rounds = plan.rounds != null ? plan.rounds : 1;
    return `${tasks} 个步骤 · ${rounds} 轮`;
  }

  function renderJobDetail(job) {
    const main = $("main");
    const attempts = job.attempts || [];
    const latest = attempts.length ? attempts[attempts.length - 1] : null;
    if (!state.logAttemptId && latest) state.logAttemptId = latest.id;
    state.logChromeSig = "";
    const isMobile = window.matchMedia && window.matchMedia("(max-width: 720px)").matches;
    const foldOpen = (id) => {
      const explicit = state.jobFolds[id];
      if (typeof explicit === "boolean") return explicit;
      return !isMobile;
    };
    const foldChev = `<svg class="fold-chev" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6.2 3.5 10.7 8l-4.5 4.5"/></svg>`;
    const fold = (id, title, sub, bodyHtml, opts) => {
      const o = opts || {};
      return `<details class="card job-fold${o.cls ? " " + o.cls : ""}"${o.id ? ` id="${o.id}"` : ""} data-job-fold="${esc(id)}"${foldOpen(id) ? " open" : ""}>
        <summary><h3>${title}</h3><span class="sub">${sub}</span>${foldChev}</summary>
        <div class="fold-body"${o.bodyId ? ` id="${o.bodyId}"` : ""}>${bodyHtml}</div>
      </details>`;
    };
    const actionsKey = JSON.stringify([job.status, job.cancel_requested_at,
      job.updated_at, attempts.length]);
    const previousNoteFocused = document.activeElement &&
      document.activeElement.id === "resolve-note";
    const existingNote = $("resolve-note") ? $("resolve-note").value : null;
    const infoBody = `
        <dl class="kv">
          <dt>作业编号</dt><dd>${esc(job.id)}</dd>
          <dt>设备</dt><dd title="${esc(deviceLabel(job.device_id, job.device_name))}">${esc(jobDeviceName(job))}</dd>
          <dt>来源</dt><dd>${esc(job.source_label || job.source || "手动")}</dd>
          <dt>提交人</dt><dd>${esc(job.created_by || "-")}</dd>
          <dt>创建时间</dt><dd>${esc(fmtTime(job.created_at))}</dd>
          <dt>开始时间</dt><dd>${esc(fmtTime(job.started_at))}</dd>
          <dt>结束时间</dt><dd>${esc(fmtTime(job.finished_at))}</dd>
          ${job.error ? `<dt>错误</dt><dd class="error">${esc(job.error)}</dd>` : ""}
        </dl>`;
    const eventsBody = `
          <div class="event-tools job-fold-tools"><label><input type="checkbox" data-role="events-raw" ${state.eventsShowRaw ? "checked" : ""}>显示原始字段</label></div>
          <div id="job-events">${renderEventsHtml(job)}</div>`;
    const logSub = latest ? `第 ${esc(latest.number)} 次尝试 · ${esc(STATUS_LABELS[latest.status] || latest.status)}` : "暂无尝试";
    const actionsHtml = jobActionsHtml(job);
    const hasActions = Boolean(String(actionsHtml).trim());
    main.innerHTML = `
      <div class="page-head">
        <button type="button" class="small page-back" data-action="back-runs" title="${esc(jobBackLabel())}" aria-label="${esc(jobBackLabel())}">${esc(jobBackShort())}</button>
        <span class="spacer"></span>
      </div>
      <div id="job-actions" class="actions-row${hasActions && job.status !== "unknown" ? " job-actions-sticky" : ""}${hasActions ? "" : " hidden"}">${actionsHtml}</div>
      ${fold("info", "作业信息", "编号 · 设备 · 来源 · 时间", infoBody)}
      ${fold("snapshot", "执行计划", esc(snapshotSummaryText(job)), renderSnapshotCard(job), { bodyId: "section-snapshot" })}
      <div class="card">
        <div class="card-head"><h3>步骤结果</h3><span class="sub">最近一次尝试${latest ? `（第 ${esc(latest.number)} 次）` : ""} · 每步结束即追加</span></div>
        <div id="job-steps">${renderStepsHtml(job)}</div>
      </div>
      <div class="card"><h3>执行尝试</h3><div id="job-attempts">${renderAttemptsHtml(job)}</div></div>
      ${fold("log", "执行日志", logSub, renderLogCardHtml(job), { id: "section-log" })}
      ${fold("attachments", "现场附件", "按事故现场分组", `<div id="job-attachments">${renderAttachmentsHtml(job)}</div>`, { id: "section-attachments" })}
      ${fold("events", "运行事件", `按时间倒序 · 附件事件已合并 · ${(job.events || []).length} 条`, eventsBody, { id: "section-events", cls: `events${state.eventsShowRaw ? " show-raw" : ""}` })}`;
    main.querySelectorAll("[data-job-fold]").forEach((el) => {
      el.addEventListener("toggle", () => {
        state.jobFolds[el.dataset.jobFold] = el.open;
      });
    });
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
    updateBreadcrumb();
    bindLogScroll();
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
    updateBreadcrumb();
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
      const nextActions = jobActionsHtml(job);
      const hasNext = Boolean(String(nextActions).trim());
      actions.innerHTML = nextActions;
      actions.classList.toggle("hidden", !hasNext);
      actions.classList.toggle("job-actions-sticky", hasNext && job.status !== "unknown");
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
    updateLogChrome(job, currentLogAttempt());
  }

  // ------------------------------------------------------------ 日志
  const LOG_FILTERS = [["all", "全部"], ["warn", "告警及以上"], ["error", "仅错误"]];
  const LOG_TAG_RE = /\[(DEBUG|INFO|WARNING|ERROR|CRITICAL)\]\s*\[([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\]\s?/;
  // 仅应用级（无任务上下文）的前缀，如 [INFO] [hema]。
  const LOG_APP_TAG_RE = /\[(DEBUG|INFO|WARNING|ERROR|CRITICAL)\]\s*\[([A-Za-z0-9_.-]+)\]\s?/;

  function logFilterLabel(key) {
    const found = LOG_FILTERS.find(([value]) => value === key);
    return found ? found[1] : "全部";
  }

  function logLevelOfText(text) {
    const match = /\[(DEBUG|INFO|WARNING|ERROR|CRITICAL)\]/.exec(text || "");
    if (!match) return "info";
    const level = match[1];
    if (level === "ERROR" || level === "CRITICAL") return "error";
    if (level === "WARNING") return "warn";
    return "info";
  }

  function logMatchesFilter(entry, filter) {
    if (filter === "all") return true;
    const level = logLevelOfText(entry.text);
    if (filter === "warn") return level === "warn" || level === "error";
    return level === "error";
  }

  function logLevelCounts() {
    const counts = { all: 0, warn: 0, error: 0 };
    state.logEntries.forEach((entry) => {
      const level = logLevelOfText(entry.text);
      counts.all += 1;
      if (level === "warn" || level === "error") counts.warn += 1;
      if (level === "error") counts.error += 1;
    });
    return counts;
  }

  function currentLogAttempt() {
    const job = state.currentJob;
    if (!job) return null;
    const attempts = job.attempts || [];
    return attempts.find((attempt) => attempt.id === state.logAttemptId) ||
      attempts[attempts.length - 1] || null;
  }

  function logTimeOf(entry) {
    if (entry.ts) {
      const date = new Date(entry.ts);
      if (!Number.isNaN(date.getTime())) {
        return date.toLocaleTimeString("zh-CN", { hour12: false });
      }
    }
    const match = /(\d{1,2}:\d{2}:\d{2})/.exec(entry.text || "");
    return match ? match[1] : "-";
  }

  function parseLogTag(text) {
    const match = LOG_TAG_RE.exec(text || "");
    if (!match) return null;
    return { app: match[2], task: match[3], match: match[0], index: match.index };
  }

  function isAppScopedLog(text) {
    return !parseLogTag(text) && LOG_APP_TAG_RE.test(text || "");
  }

  // 按步骤事件时间轴定位一条日志所属阶段：
  // -1 准备阶段；0..n-1 对应步骤；n 收尾阶段（最后一步结束后）。
  function spanIndexAt(ts, spans) {
    if (Number.isNaN(ts) || !spans.length) return -1;
    const first = spans[0];
    const last = spans[spans.length - 1];
    if (ts < first.start - 500) return -1;
    if (Number.isFinite(last.end) && ts > last.end + 50) return spans.length;
    for (let i = 0; i < spans.length; i += 1) {
      const span = spans[i];
      let end = Number.isFinite(span.end) ? span.end + 50 : Infinity;
      const next = spans[i + 1];
      // 宽限窗不能跨进下一步：下一步已开始后，未打标的日志按时间归下一步。
      if (next && next.start > span.start) end = Math.min(end, next.start - 1);
      if (ts >= span.start - 500 && ts <= end) return i;
    }
    return -1;
  }

  // 应用级日志（[INFO] [hema]）不归属任何步骤：仅最后一步结束后归入收尾阶段。
  function appScopedIndexAt(ts, spans) {
    if (Number.isNaN(ts) || !spans.length) return -1;
    const last = spans[spans.length - 1];
    if (Number.isFinite(last.end) && ts >= last.end) return spans.length;
    return -1;
  }

  // 用步骤事件时间轴给历史日志回填任务归属（新日志已在行内带 [app/task]）。
  function attemptStepSpans(job, attemptId) {
    if (!job || !attemptId) return [];
    const events = [];
    const attempt = (job.attempts || []).find((item) => item.id === attemptId);
    const fromResult = attempt && attempt.result &&
      Array.isArray(attempt.result.events) ? attempt.result.events : [];
    fromResult.forEach((event) => {
      if (event && (event.event === "step_started" ||
          event.event === "step_finished")) {
        events.push(event);
      }
    });
    (job.events || []).forEach((event) => {
      if (!event || (event.kind !== "step_started" &&
          event.kind !== "step_finished")) return;
      const detail = event.detail || {};
      if (detail.attempt_id !== attemptId) return;
      events.push({
        event: event.kind, ts: detail.ts || event.ts,
        app: detail.app, task: detail.task, seq: detail.seq,
        attempt_id: detail.attempt_id,
      });
    });
    const seen = new Set();
    const unique = events.filter((event) => {
      const key = `${event.event}:${event.seq}:${event.ts}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }).sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
    const spans = [];
    let open = null;
    unique.forEach((event) => {
      const ts = Date.parse(event.ts);
      if (Number.isNaN(ts)) return;
      if (event.event === "step_started") {
        open = { start: ts, end: Infinity, app: event.app, task: event.task };
      } else if (event.event === "step_finished" && open) {
        open.end = ts;
        spans.push(open);
        open = null;
      }
    });
    if (open) spans.push(open);
    return spans;
  }

  function logAttribution(entry, spans) {
    const rawText = String(entry.text || "");
    const text = rawText.replace(/^\d{1,2}:\d{2}:\d{2}\s+/, "");
    const tag = parseLogTag(text);
    if (tag) {
      const levelToken = tag.match.slice(0, tag.match.indexOf("]") + 1);
      return {
        app: tag.app, task: tag.task,
        text: text.slice(0, tag.index) + levelToken + " " +
          text.slice(tag.index + tag.match.length),
      };
    }
    if (isAppScopedLog(text)) {
      return { app: "", task: "", text };
    }
    if (entry.ts && spans.length) {
      const ts = Date.parse(entry.ts);
      if (!Number.isNaN(ts)) {
        const index = spanIndexAt(ts, spans);
        const span = index >= 0 && index < spans.length ? spans[index] : null;
        if (span) return { app: span.app || "", task: span.task || "", text };
      }
    }
    return { app: "", task: "", text };
  }

  function renderLogAttemptTabs(job) {
    const attempts = job.attempts || [];
    const latest = attempts[attempts.length - 1];
    return attempts.map((attempt) =>
      `<button type="button" class="log-attempt-tab${attempt.id === state.logAttemptId ? " active" : ""}" data-action="select-log" data-attempt-id="${esc(attempt.id)}">` +
      `<span>第 ${esc(attempt.number)} 次</span>${badge(attempt.status)}` +
      `${latest && attempt.id === latest.id ? '<span class="attempt-latest">最新</span>' : ""}</button>`).join("");
  }

  function renderLogFilterButtons() {
    const counts = logLevelCounts();
    const labels = { all: "全部", warn: "告警", error: "错误" };
    return LOG_FILTERS.map(([key]) =>
      `<button type="button" class="log-chip${state.logLevelFilter === key ? " active" : ""}${key === "warn" ? " warn" : ""}${key === "error" ? " err" : ""}" data-action="log-filter" data-level="${key}">${esc(labels[key] || key)} <b>${esc(counts[key])}</b></button>`).join("") +
      `<button type="button" class="log-chip${state.logStepOnly ? " active" : ""}" data-action="log-step-only" aria-pressed="${state.logStepOnly ? "true" : "false"}">仅当前步骤</button>`;
  }

  function formatLogDuration(seconds) {
    if (seconds == null || !Number.isFinite(seconds)) return "";
    if (seconds < 60) return `${seconds} 秒`;
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
    return `${Math.floor(minutes / 60)} 时 ${minutes % 60} 分`;
  }

  function logStepInfo(job, attempt) {
    if (!job || !attempt) return [];
    return attemptStepSpans(job, attempt.id).map((span, index) => {
      const hasTask = Boolean(span.app && span.task);
      const taskName = hasTask ? (taskLabelFor(span.app, span.task) || span.task) : `步骤 ${index + 1}`;
      return {
        index, start: span.start, end: span.end,
        app: span.app || "", task: span.task || "",
        label: taskName,
        fullLabel: hasTask ? `${appLabel(span.app)} · ${taskName}` : taskName,
        done: Number.isFinite(span.end),
        duration: Number.isFinite(span.end)
          ? Math.max(0, Math.round((span.end - span.start) / 1000)) : null,
      };
    });
  }

  function entryStepIndex(entry, spans) {
    const ts = entry.ts ? Date.parse(entry.ts) : NaN;
    // 行内已有 [app/task] 标签时以标签为准：相邻步骤的 step_finished /
    // step_started 往往落在同一毫秒，单靠时间戳 + 宽限窗会把下一步开头的
    // 日志归到上一步。
    const text = String(entry.text || "").replace(/^\d{1,2}:\d{2}:\d{2}\s+/, "");
    const tag = parseLogTag(text);
    if (tag && tag.app && tag.task) {
      let fallback = -1;
      for (let i = 0; i < spans.length; i += 1) {
        if (spans[i].app !== tag.app || spans[i].task !== tag.task) continue;
        if (fallback < 0) fallback = i;
        if (!Number.isNaN(ts)) {
          const end = Number.isFinite(spans[i].end) ? spans[i].end + 2000 : Infinity;
          if (ts >= spans[i].start - 500 && ts <= end) return i;
        }
      }
      if (fallback >= 0) return fallback;
    }
    if (isAppScopedLog(text)) {
      return appScopedIndexAt(ts, spans);
    }
    if (!Number.isNaN(ts)) {
      const index = spanIndexAt(ts, spans);
      if (index >= 0) return index;
    }
    const info = logAttribution(entry, spans);
    if (info.app && info.task) {
      for (let i = 0; i < spans.length; i += 1) {
        if (spans[i].app === info.app && spans[i].task === info.task) return i;
      }
    }
    return -1;
  }

  function logStatusHtml(job, attempt) {
    if (!attempt) {
      return `<div class="log-status"><span class="muted">还没有可查看的日志</span></div>`;
    }
    const running = ["offered", "accepted", "running", "leased"].includes(attempt.status);
    const steps = displaySteps(job);
    let stepText = "—";
    if (steps.length) {
      const last = steps[steps.length - 1];
      const app = appLabel(last.app);
      const name = last.name || taskLabelFor(last.app, last.task) || last.item_id || "步骤";
      stepText = `${steps.length}/${steps.length} ${app ? app + " · " : ""}${name}`;
    }
    const entries = state.logEntries || [];
    const lastEntry = entries.length ? entries[entries.length - 1] : null;
    const duration = attemptDuration(attempt);
    return `<div class="log-status">
      <div class="log-status-top">${badge(attempt.status)}
        <span class="log-status-line">${running ? "已运行" : "耗时"} <b>${esc(duration)}</b></span>
        ${running ? '<span class="log-status-live">实时更新</span>' : ""}
      </div>
      <div class="log-status-line">当前步骤 <b>${esc(stepText)}</b> · 最后日志 <b>${esc(lastEntry ? logTimeOf(lastEntry) : "—")}</b> · 共 <b>${entries.length}</b> 行</div>
      <div class="log-chips" id="log-level-filter" role="group" aria-label="按日志级别筛选">${renderLogFilterButtons()}</div>
    </div>`;
  }

  function updateLogChrome(job, attempt) {
    const attempts = (job && job.attempts) || [];
    const counts = logLevelCounts();
    const entries = state.logEntries || [];
    const lastSeq = entries.length ? entries[entries.length - 1].seq : 0;
    const stepsSig = JSON.stringify(displaySteps(job || {}));
    const sig = JSON.stringify([
      state.logAttemptId,
      attempts.map((a) => [a.id, a.number, a.status, a.started_at, a.finished_at]),
      state.logLevelFilter, state.logStepOnly, counts, entries.length, lastSeq, stepsSig,
    ]);
    if (sig === state.logChromeSig) return;
    state.logChromeSig = sig;
    const tabsEl = $("log-attempt-tabs");
    if (tabsEl && job) tabsEl.innerHTML = renderLogAttemptTabs(job);
    const statusEl = $("log-status");
    if (statusEl) statusEl.innerHTML = logStatusHtml(job, attempt);
  }

  function renderLogCardHtml(job) {
    const attempts = job.attempts || [];
    const latest = attempts.length ? attempts[attempts.length - 1] : null;
    if (!state.logAttemptId && latest) state.logAttemptId = latest.id;
    return `<div class="card-head log-card-head">
        <h3>执行日志</h3>
        <span class="spacer"></span>
        <button type="button" class="small" data-action="copy-log">复制日志</button>
        <button type="button" class="small" data-action="download-log">下载日志</button>
      </div>
      <div class="log-toolbar">
        <div class="log-attempt-tabs" id="log-attempt-tabs" role="tablist">${renderLogAttemptTabs(job)}</div>
      </div>
      <div id="log-status"></div>
      <div class="log-search-row">
        <input id="log-query" type="search" placeholder="搜索日志关键字" value="${esc(state.logQuery || "")}" autocomplete="off" aria-label="搜索日志关键字">
        <span class="muted small">任务名 / 报错</span>
      </div>
      <div class="log-follow-row">
        <span>日志实时追加，滚动到底部时自动跟随</span>
        <span class="log-follow-pill" id="log-follow-pill">跟随最新</span>
      </div>
      <div id="job-log-gaps" class="log-gap"></div>
      <div id="job-logs" class="log-box"></div>
      <button type="button" class="log-float-latest hidden" id="log-float-latest" data-action="log-jump-latest">回到底部</button>`;
  }

  function renderLogRow(entry, spans, stepKey) {
    const info = logAttribution(entry, spans);
    let taskHtml = `<span class="task-chip cn rt" title="未绑定任务">准备</span>`;
    if (info.app && info.task) {
      const label = appLabel(info.app);
      const taskName = taskLabelFor(info.app, info.task) || info.task;
      const appCls = appColorClass(info.app);
      taskHtml = `<span class="task-chip cn${appCls ? " " + appCls : ""}" title="${esc(label + " · " + taskName + " (" + info.app + "/" + info.task + ")")}">${esc(taskName)}</span>`;
    } else if (stepKey >= 0 && stepKey === spans.length) {
      taskHtml = `<span class="task-chip cn rt" title="未绑定任务">收尾</span>`;
    }
    const msg = esc(info.text)
      .replace(/\[WARNING\]/g, '<span class="lvl-warn">[WARNING]</span>')
      .replace(/\[(ERROR|CRITICAL)\]/g, '<span class="lvl-err">[$1]</span>');
    const level = logLevelOfText(entry.text);
    const rowCls = level === "error" ? " err" : (level === "warn" ? " warn" : "");
    return `<div class="log-row${rowCls}"><span class="log-seq">#${esc(entry.seq)}</span><span class="log-time">${esc(logTimeOf(entry))}</span><span class="log-task">${taskHtml}</span><span class="log-msg">${msg}</span></div>`;
  }

  function bindLogScroll() {
    const box = $("job-logs");
    if (!box || box.dataset.scrollBound === "1") return;
    box.dataset.scrollBound = "1";
    box.addEventListener("scroll", () => {
      const near = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      if (near !== state.logFollow) {
        state.logFollow = near;
        if (near) state.logUnseen = 0;
        updateLogFollowUi();
      }
    });
  }

  function updateLogFollowUi() {
    const pill = $("log-follow-pill");
    if (pill) {
      pill.textContent = state.logFollow ? "跟随最新" : "已暂停跟随";
      pill.classList.toggle("paused", !state.logFollow);
    }
    const button = $("log-float-latest");
    if (button) {
      const show = !state.logFollow;
      button.classList.toggle("hidden", !show);
      if (show) {
        button.textContent = state.logUnseen
          ? `回到底部 · 新 ${state.logUnseen} 条` : "回到底部";
      }
    }
  }

  function renderLogs(force) {
    const box = $("job-logs");
    if (!box) return;
    bindLogScroll();
    const job = state.currentJob;
    const attempt = currentLogAttempt();
    updateLogChrome(job, attempt);
    const gapEl = $("job-log-gaps");
    if (gapEl) {
      gapEl.textContent = state.logGaps.length
        ? "日志缺口：" + state.logGaps.map((g) => `${g.from}~${g.to}`).join("，")
        : "";
    }
    if (!state.logEntries.length) {
      box.innerHTML = `<div class="log-empty">暂无日志</div>`;
      state.logRenderedCount = 0;
      updateLogFollowUi();
      return;
    }
    const filter = state.logLevelFilter || "all";
    const query = String(state.logQuery || "").trim().toLowerCase();
    const spans = job && attempt ? attemptStepSpans(job, attempt.id) : [];
    const stepInfos = logStepInfo(job, attempt);
    const lastStepIndex = stepInfos.length - 1;
    const filtering = filter !== "all" || Boolean(query) || Boolean(state.logStepOnly);
    const filtered = state.logEntries.filter((entry) => {
      if (!logMatchesFilter(entry, filter)) return false;
      if (query && String(entry.text || "").toLowerCase().indexOf(query) < 0) return false;
      if (state.logStepOnly) {
        if (lastStepIndex < 0) return false;
        if (entryStepIndex(entry, spans) !== lastStepIndex) return false;
      }
      return true;
    });
    if (!filtered.length) {
      box.innerHTML = `<div class="log-empty">当前筛选下没有日志</div>`;
      state.logRenderedCount = 0;
      updateLogFollowUi();
      return;
    }
    const groups = new Map();
    filtered.forEach((entry) => {
      const key = entryStepIndex(entry, spans);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push({ entry, rowHtml: renderLogRow(entry, spans, key) });
    });
    const orderedKeys = Array.from(groups.keys()).sort((a, b) => a - b);
    const attemptId = attempt ? attempt.id : "";
    let html = "";
    orderedKeys.forEach((key) => {
      const items = groups.get(key);
      if (key < 0) {
        // 准备阶段（步骤 1 开始前未归属任务的日志）：仅在下方已有具体步骤分组时
        // 才默认折叠；若整个尝试还没有步骤分组（尚未派发或事件缺失），直接展示全部日志。
        const hasStepGroups = orderedKeys.some((k) => k >= 0);
        if (!hasStepGroups || filtering) {
          html += items.map((item) => item.rowHtml).join("");
          return;
        }
        const openKey = `${attemptId}:prep`;
        const open = state.logStepOpen[openKey] === true;
        html += `<button type="button" class="log-step-fold log-prep-fold" data-action="log-step-toggle" data-step-key="${esc(openKey)}" aria-expanded="${open ? "true" : "false"}">` +
          `<span class="st prep-st">准备</span><b>准备阶段</b>` +
          `<span>${items.length} 行${open ? "" : " · 已折叠"}</span>` +
          `<span class="expand-hint">${open ? "收起" : "展开"}</span></button>`;
        if (open) html += items.map((item) => item.rowHtml).join("");
        return;
      }
      if (stepInfos.length && key === stepInfos.length) {
        // 收尾阶段（最后一步结束后的应用级/整体日志），不归并到最后一个任务。
        const openKey = `${attemptId}:tail`;
        const open = filtering || (typeof state.logStepOpen[openKey] === "boolean"
          ? state.logStepOpen[openKey] : true);
        html += `<button type="button" class="log-step-fold log-prep-fold log-tail-fold" data-action="log-step-toggle" data-step-key="${esc(openKey)}" aria-expanded="${open ? "true" : "false"}">` +
          `<span class="st prep-st">收尾</span><b>收尾阶段</b>` +
          `<span>${items.length} 行${open ? "" : " · 已折叠"}</span>` +
          `<span class="expand-hint">${open ? "收起" : "展开"}</span></button>`;
        if (open) html += items.map((item) => item.rowHtml).join("");
        return;
      }
      const info = stepInfos[key];
      const isLast = key === lastStepIndex;
      const openKey = `${attemptId}:${key}`;
      // 最后一步（当前步骤）默认展开，其余已完成步骤默认折叠；所有步骤都可点击折叠。
      const open = filtering || (typeof state.logStepOpen[openKey] === "boolean"
        ? state.logStepOpen[openKey] : isLast);
      const durText = info.duration != null ? formatLogDuration(info.duration) : "";
      let stClass = "done";
      let stLabel = "完成";
      if (!info.done) {
        stClass = "unknown";
        stLabel = "未知";
        if (attempt && ["offered", "accepted", "running", "leased"].includes(attempt.status)) {
          stClass = "run"; stLabel = "运行中";
        } else if (attempt && attempt.status === "succeeded") {
          stClass = "done"; stLabel = "完成";
        } else if (attempt && attempt.status === "failed") {
          stClass = "failed"; stLabel = "失败";
        }
      }
      const stExtra = stClass === "done" ? "" : " " + stClass;
      const appCls = appColorClass(info.app);
      const appTag = info.app
        ? `<span class="task-chip cn${appCls ? " " + appCls : ""}">${esc(appLabel(info.app))}</span>` : "";
      html += `<button type="button" class="log-step-fold${isLast ? " log-step-last" : ""}" data-action="log-step-toggle" data-step-key="${esc(openKey)}" aria-expanded="${open ? "true" : "false"}">` +
        `<span class="st${stExtra}">${stLabel}</span>${appTag}<b>步骤 ${key + 1} · ${esc(info.label)}</b>` +
        `<span>${durText ? esc(durText) + " · " : ""}${items.length} 行${open ? "" : " · 已折叠"}</span>` +
        `<span class="expand-hint">${open ? "收起" : "展开"}</span></button>`;
      if (open) html += items.map((item) => item.rowHtml).join("");
    });
    const prevCount = state.logRenderedCount || 0;
    if (!force && !state.logFollow && filtered.length > prevCount) {
      state.logUnseen = (state.logUnseen || 0) + (filtered.length - prevCount);
    }
    state.logRenderedCount = filtered.length;
    const prevScroll = box.scrollTop;
    box.innerHTML = html;
    if (force || state.logFollow) {
      box.scrollTop = box.scrollHeight;
      state.logUnseen = 0;
    } else {
      box.scrollTop = prevScroll;
    }
    updateLogFollowUi();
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
        <h2>计划调度</h2>
        <span class="muted">模板、设备组和定时规则</span>
        <span class="spacer"></span>
      </div>
      <div class="plans-tabs-sticky"><div class="tabs">
        <button type="button" class="small ${state.plansTab === "templates" ? "active" : ""}" data-action="plans-tab" data-tab="templates">模板</button>
        <button type="button" class="small ${state.plansTab === "groups" ? "active" : ""}" data-action="plans-tab" data-tab="groups">设备组</button>
        <button type="button" class="small ${state.plansTab === "schedules" ? "active" : ""}" data-action="plans-tab" data-tab="schedules">定时</button>
      </div></div>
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
    } else if (state.scheduleEditor) {
      box.innerHTML = renderScheduleEditor();
      refreshSchedulePreview();
    } else {
      box.innerHTML = renderScheduleList();
    }
    if (state.view === "plans") updateBreadcrumb();
  }

  function taskByKey(key) {
    const list = catalogTasks();
    const direct = list.find((item) => item.key === key);
    if (direct) return direct;
    const text = String(key || "");
    const sep = text.indexOf("|");
    if (sep < 0) return null;
    const appKey = text.slice(0, sep);
    const name = text.slice(sep + 1).trim().toLowerCase();
    if (!name) return null;
    return list.find((item) => item.app.key === appKey && (
      item.task.key.toLowerCase() === name ||
      item.task.label.toLowerCase() === name ||
      (item.task.aliases || []).some((alias) => String(alias).toLowerCase() === name)
    )) || null;
  }

  function nextUid() {
    uidSeq += 1;
    return "u" + uidSeq;
  }

  function nextStepId() {
    return window.CoinpilotPlan.nextId("s");
  }

  function defaultParamView(step) {
    if (!step) return "all";
    const found = taskByKey(step.taskKey);
    if (!found) return "all";
    const P = window.CoinpilotPlan;
    const modified = (found.task.params || []).some((spec) =>
      P.isModified(spec, step.params[spec.name]));
    return modified ? "modified" : "all";
  }

  function planTaskSummary(plan) {
    const items = Array.isArray(plan.tasks) ? plan.tasks : [];
    const labels = items.map((item) => {
      const appKey = item.app || plan.default_app || "";
      const found = taskByKey(appKey + "|" + item.task);
      return found ? found.task.label : String(item.task || "");
    }).filter(Boolean);
    if (!labels.length) return "";
    if (labels.length <= 3) return labels.join(" → ");
    return labels.slice(0, 3).join(" → ") + " 等 " + labels.length + " 步";
  }

  function editorFromTemplate(template) {
    const P = window.CoinpilotPlan;
    const plan = template.definition && template.definition.plan
      ? template.definition.plan : {};
    const steps = [];
    (plan.tasks || []).forEach((item, index) => {
      const appKey = item.app || plan.default_app || "";
      const found = taskByKey(appKey + "|" + item.task);
      if (!found) return;
      const rawId = typeof item.id === "string" ? item.id.trim() : "";
      steps.push({
        uid: nextUid(),
        id: rawId || (found.app.key + ":" + found.task.key + ":" + (index + 1)),
        taskKey: found.key,
        enabled: item.enabled !== false,
        params: P.normalizeParams(found.task, item.params || {}),
      });
    });
    if (!steps.length && catalogTasks().length) {
      const first = catalogTasks()[0];
      steps.push({
        uid: nextUid(), id: nextStepId(), taskKey: first.key,
        enabled: true, params: {},
      });
    }
    const resume = Object.assign(
      { enabled: true, verify_done: true, max_attempts: 2 },
      (plan.resume && typeof plan.resume === "object") ? plan.resume : {});
    const managed = new Set(["version", "name", "default_app", "rounds",
      "task_interval", "round_interval", "app_grouping",
      "app_switch_interval", "state_key", "day_reset_hour", "resume",
      "tasks"]);
    const preservedKeys = Object.keys(plan).filter((key) => !managed.has(key));
    return {
      id: template.id,
      revision: template.revision,
      name: template.name,
      rounds: plan.rounds === undefined ? "1" : String(plan.rounds),
      taskInterval: plan.task_interval === undefined ? "0" : String(plan.task_interval),
      roundInterval: plan.round_interval === undefined ? "0" : String(plan.round_interval),
      appGrouping: plan.app_grouping || "consecutive",
      appSwitchInterval: plan.app_switch_interval === undefined
        ? "0" : String(plan.app_switch_interval),
      stateKey: typeof plan.state_key === "string" ? plan.state_key : "",
      dayResetHour: plan.day_reset_hour === undefined
        ? "0" : String(plan.day_reset_hour),
      resume,
      steps,
      selectedUid: steps[0] ? steps[0].uid : "",
      paramView: defaultParamView(steps[0]),
      advOpen: true,
      preservedKeys,
      error: "",
    };
  }

  function newTemplateEditor() {
    const first = catalogTasks()[0] || null;
    const steps = first ? [{
      uid: nextUid(), id: nextStepId(), taskKey: first.key,
      enabled: true, params: {},
    }] : [];
    return {
      id: null, revision: null, name: "", rounds: "1", taskInterval: "0",
      roundInterval: "0", appGrouping: "consecutive",
      appSwitchInterval: "0", stateKey: "", dayResetHour: "0",
      resume: { enabled: true, verify_done: true, max_attempts: 2 },
      steps, selectedUid: steps[0] ? steps[0].uid : "",
      paramView: "all", advOpen: true, preservedKeys: [], error: "",
    };
  }

  function selectedEditorStep(editor) {
    return editor.steps.find((step) => step.uid === editor.selectedUid) || null;
  }

  function showParamErrors(panel, errors) {
    if (!panel) return;
    panel.querySelectorAll("[data-param-row]").forEach((row) => {
      const name = row.dataset.paramRow;
      const errEl = row.querySelector("[data-param-error]");
      if (errEl) errEl.textContent = errors[name] || "";
    });
  }

  // 把编辑器 DOM 读回草稿；参数有误时返回 ok=false 并显示错误，调用方应中止重绘。
  function collectTemplateEditorFromDom() {
    const editor = state.templateEditor;
    if (!editor) return { ok: true, errors: {} };
    const P = window.CoinpilotPlan;
    const read = (id, fallback) => $(id) ? $(id).value : fallback;
    editor.name = read("template-name", editor.name);
    editor.rounds = read("plan-rounds", editor.rounds);
    editor.taskInterval = read("plan-task-interval", editor.taskInterval);
    editor.roundInterval = read("plan-round-interval", editor.roundInterval);
    editor.appGrouping = read("plan-app-grouping", editor.appGrouping);
    editor.appSwitchInterval = read("plan-switch-interval", editor.appSwitchInterval);
    editor.stateKey = read("plan-state-key", editor.stateKey);
    editor.dayResetHour = read("plan-day-reset-hour", editor.dayResetHour);
    const resumeEl = $("plan-resume-enabled");
    if (resumeEl) {
      editor.resume = Object.assign({}, editor.resume, {
        enabled: resumeEl.value === "1",
      });
    }
    const panel = document.querySelector("#template-form [data-param-panel]");
    const selected = selectedEditorStep(editor);
    if (!panel || !selected) return { ok: true, errors: {} };
    const found = taskByKey(selected.taskKey);
    if (!found) return { ok: true, errors: {} };
    const collected = P.collectParams(panel, found.task);
    if (collected.firstError) {
      showParamErrors(panel, collected.errors);
      return { ok: false, errors: collected.errors };
    }
    selected.params = collected.params;
    return { ok: true, errors: {} };
  }

  function renderTemplateEditor() {
    const P = window.CoinpilotPlan;
    const editor = state.templateEditor;
    const lookup = (key) => taskByKey(key);
    const selected = selectedEditorStep(editor);
    const enabledCount = editor.steps.filter((step) => step.enabled !== false).length;
    const roundsNum = Number(editor.rounds);
    const estimate = P.planEstimate(editor.steps, lookup,
      Number.isFinite(roundsNum) && roundsNum > 0 ? roundsNum : 1);
    const estimateText = estimate ? P.formatRange(estimate) : "预计耗时未知";
    const stepsHtml = P.renderStepList({
      steps: editor.steps, selectedUid: editor.selectedUid, lookup,
    });
    let paramsHtml = `<div class="plan-empty-more">从左侧选择步骤查看和修改参数。</div>`;
    if (selected) {
      const found = lookup(selected.taskKey);
      if (found) {
        const est = P.estimateOf(found.task);
        const options = catalogTasks().map((item) =>
          `<option value="${esc(item.key)}" ${item.key === selected.taskKey ? "selected" : ""}>${esc(item.app.label)} · ${esc(item.task.label)}</option>`).join("");
        const estText = est
          ? "预计 " + P.formatMinutes(est[0]) + "~" + P.formatMinutes(est[1])
          : "预计耗时未知";
        paramsHtml = `
          <div class="plan-params-head">
            <div class="plan-params-title">
              <h3>步骤 ${editor.steps.indexOf(selected) + 1} · ${esc(found.task.label)}</h3>
              <span class="plan-app-badge ${appColorClass(found.app.key)}">${esc(found.app.label)}</span>
              <span class="badge">${esc(estText)}</span>
              <span class="badge">断点 ${esc(found.task.resume_policy || "auto")}</span>
              <button type="button" class="small plan-sheet-close" data-action="plan-sheet-close">收起</button>
            </div>
            <div class="muted small">${esc(found.task.description || "")}</div>
          </div>
          <label class="field plan-step-task-field">任务
            <select id="template-step-task">${options}</select>
          </label>
          ${P.renderParamPanel({
            task: found.task, taskKey: found.key, params: selected.params,
            view: editor.paramView, prefix: "tpl-" + selected.uid,
            advOpen: editor.advOpen,
          })}`;
      } else {
        paramsHtml = `<div class="plan-empty-more">任务 ${esc(selected.taskKey)} 不在当前任务目录中，无法编辑参数。</div>`;
      }
    }
    const preservedNote = editor.preservedKeys && editor.preservedKeys.length
      ? `<div class="plan-field-note">导入配置保留字段：${esc(editor.preservedKeys.join("、"))}（保存时原样保留）</div>`
      : "";
    const grouping = editor.appGrouping || "consecutive";
    return `
      <form id="template-form" novalidate>
        <div class="page-head">
          <button type="button" class="small page-back" data-action="template-back" aria-label="返回模板列表">← 模板列表</button>
          <h2>${editor.id ? "编辑模板" : "新建模板"}</h2>
          <input id="template-name" class="plan-name-input" type="text" value="${esc(editor.name)}" placeholder="模板名称" required aria-label="模板名称">
          ${editor.id ? `<span class="badge">修订 ${esc(editor.revision)}</span>` : ""}
          <span class="muted small only-desktop">${editor.steps.length} 个步骤 · ${esc(estimateText)}</span>
          <span class="spacer"></span>
          <button type="button" class="small only-desktop" data-action="import-open">导入</button>
          <button type="button" class="small only-desktop" data-action="export-open" data-template-id="${esc(editor.id || "")}">导出</button>
          <button type="button" class="small danger only-desktop" data-action="template-reset-all" title="清空所有步骤的参数覆盖">恢复全部默认</button>
          <button type="button" class="small only-desktop" data-action="template-cancel">取消</button>
          <button type="submit" class="primary">保存模板</button>
        </div>
        <div class="plan-editor-grid">
          <div class="card">
            <div class="card-head">
              <h3>执行步骤</h3>
              <span class="muted small">${editor.steps.length} 步 · 启用 ${enabledCount}</span>
              <span class="spacer"></span>
              <button type="button" class="small" data-action="step-picker-open">+ 添加步骤</button>
            </div>
            <p class="plan-hint">拖动 ⠿ 或使用 ↑↓ 调整顺序；执行时从上到下依次运行，停用的步骤会跳过。</p>
            ${stepsHtml}
            <div class="plan-steps-foot">
              <span>启用 ${enabledCount} 步 · 轮数 ${esc(editor.rounds)} · 任务间隔 ${esc(editor.taskInterval)} 秒</span>
              <span class="spacer"></span>
              <span>${esc(estimateText)}</span>
            </div>
          </div>
          <div class="card plan-params-card${state.planSheetOpen ? " sheet-open" : ""}">
            ${paramsHtml}
          </div>
        </div>
        <div class="plan-sheet-backdrop${state.planSheetOpen ? " open" : ""}" data-action="plan-sheet-close"></div>
        <div class="card">
          <div class="card-head"><h3>计划设置</h3><span class="muted small">与命令行配置的顶层键对应；导出时原样写入</span></div>
          <div class="plan-settings-grid">
            <label class="field">轮数<input id="plan-rounds" type="text" inputmode="numeric" value="${esc(editor.rounds)}"></label>
            <label class="field">任务间隔（秒）<input id="plan-task-interval" type="text" value="${esc(editor.taskInterval)}"></label>
            <label class="field">应用分组
              <select id="plan-app-grouping">
                <option value="consecutive" ${grouping === "consecutive" ? "selected" : ""}>相邻同应用合并</option>
                <option value="by_app" ${grouping === "by_app" ? "selected" : ""}>同应用聚在一起</option>
                <option value="none" ${grouping === "none" ? "selected" : ""}>不合并</option>
              </select>
            </label>
            <label class="field">断点续跑
              <select id="plan-resume-enabled">
                <option value="1" ${editor.resume && editor.resume.enabled !== false ? "selected" : ""}>开启</option>
                <option value="0" ${editor.resume && editor.resume.enabled === false ? "selected" : ""}>关闭</option>
              </select>
            </label>
            <label class="field">状态键 state_key<input id="plan-state-key" type="text" class="mono" value="${esc(editor.stateKey)}" placeholder="留空使用模板名称"></label>
            <label class="field">日切小时<input id="plan-day-reset-hour" type="text" inputmode="numeric" value="${esc(editor.dayResetHour)}"></label>
            <label class="field">应用切换间隔（秒）<input id="plan-switch-interval" type="text" value="${esc(editor.appSwitchInterval)}"></label>
            <label class="field">轮次间隔（秒）<input id="plan-round-interval" type="text" value="${esc(editor.roundInterval)}"></label>
            ${preservedNote}
          </div>
        </div>
        <p id="template-form-error" class="error plan-error-line" role="alert">${esc(editor.error || "")}</p>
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
        <form id="template-submit-form" class="card panel-warning" novalidate>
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
      const steps = planTaskSummary(plan);
      return `
        <div class="row row-clickable" role="button" tabindex="0" title="点击编辑模板" data-action="template-edit" data-template-id="${esc(template.id)}">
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
            <button type="button" class="small only-desktop" data-action="template-edit" data-template-id="${esc(template.id)}">编辑</button>
            <button type="button" class="small only-desktop" data-action="template-copy" data-template-id="${esc(template.id)}">复制</button>
            <details class="menu">
              <summary aria-label="更多操作" title="更多操作">⋯</summary>
              <div class="menu-pop">
                <button type="button" class="menu-mobile" data-action="template-edit" data-template-id="${esc(template.id)}">编辑</button>
                <button type="button" class="menu-mobile" data-action="template-copy" data-template-id="${esc(template.id)}">复制</button>
                <div class="sep menu-mobile"></div>
                <button type="button" data-action="export-open" data-template-id="${esc(template.id)}" data-format="toml">导出 TOML</button>
                <button type="button" data-action="export-open" data-template-id="${esc(template.id)}" data-format="json">导出 JSON</button>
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
        <button type="button" class="small" data-action="import-open">导入模板</button>
        <button type="button" class="primary small" data-action="template-new">新建模板</button>
      </div>
      ${rows ? `<div class="list">${rows}</div>` : `<div class="card empty-state"><b>还没有模板</b>模板是可复用的多步骤计划，可手动提交或交给定时规则执行。</div>`}`;
  }

  async function submitTemplateForm() {
    const P = window.CoinpilotPlan;
    const editor = state.templateEditor;
    const errorEl = $("template-form-error");
    if (errorEl) errorEl.textContent = "";
    const collected = collectTemplateEditorFromDom();
    if (!collected.ok) {
      if (errorEl) errorEl.textContent = "有参数填写不正确，请先修正标红的字段";
      return;
    }
    const fail = (message) => { if (errorEl) errorEl.textContent = message; };
    const name = String(editor.name || "").trim();
    if (!name) { fail("请填写模板名称"); return; }
    if (!editor.steps.length) { fail("至少需要一个步骤"); return; }
    const rounds = P.parsePlanNumber(editor.rounds, { integer: true, min: 1, max: 100 });
    if (rounds.error) { fail("轮数：" + rounds.error); return; }
    const interval = P.parsePlanNumber(editor.taskInterval, { min: 0 });
    if (interval.error) { fail("任务间隔：" + interval.error); return; }
    const roundInterval = P.parsePlanNumber(editor.roundInterval, { min: 0 });
    if (roundInterval.error) { fail("轮次间隔：" + roundInterval.error); return; }
    const switchInterval = P.parsePlanNumber(editor.appSwitchInterval, { min: 0 });
    if (switchInterval.error) { fail("应用切换间隔：" + switchInterval.error); return; }
    const dayReset = P.parsePlanNumber(editor.dayResetHour, { integer: true, min: 0, max: 23 });
    if (dayReset.error) { fail("日切小时：" + dayReset.error); return; }
    const tasks = editor.steps.map((step) => {
      const found = taskByKey(step.taskKey);
      const item = {
        id: step.id, app: found.app.key, task: found.task.key,
        params: step.params || {},
      };
      if (step.enabled === false) item.enabled = false;
      return item;
    });
    const body = {
      name,
      rounds: rounds.value,
      task_interval: interval.value,
      round_interval: roundInterval.value,
      app_grouping: editor.appGrouping || "consecutive",
      app_switch_interval: switchInterval.value,
      state_key: String(editor.stateKey || "").trim(),
      day_reset_hour: dayReset.value,
      resume: editor.resume || { enabled: true, verify_done: true, max_attempts: 2 },
      tasks,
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
      state.planSheetOpen = false;
      await loadPlanData();
      renderPlansContent();
      updateBreadcrumb();
      pushRoute({ replace: true });
    } catch (e) {
      fail(e.message);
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
      <div class="row row-clickable" role="button" tabindex="0" title="点击编辑设备组" data-action="group-edit" data-group-id="${esc(group.id)}">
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
          <button type="button" class="small" data-action="group-edit" data-group-id="${esc(group.id)}">编辑</button>
          <details class="menu">
            <summary aria-label="更多操作" title="更多操作">⋯</summary>
            <div class="menu-pop">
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
      <form id="group-form" class="card" novalidate>
        <div class="page-head">
          <button type="button" class="small page-back" data-action="group-cancel" aria-label="返回设备组列表">← 设备组列表</button>
          <h3>${editor.id ? "编辑设备组" : "新建设备组"}</h3>
        </div>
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
      updateBreadcrumb();
      pushRoute({ replace: true });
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
      return found ? found.name : (id || "执行计划");
    };
    let occurrencesHtml = "";
    if (state.occurrencesScheduleId && state.scheduleOccurrences) {
      const occRows = state.scheduleOccurrences.map((item) => {
        const jobAttr = item.job_id
          ? ` row-clickable" role="button" tabindex="0" title="查看作业详情" data-action="open-job" data-job-id="${esc(item.job_id)}`
          : "";
        return `
        <div class="row${jobAttr}">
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
          ${item.job_id ? `<div class="row-side"><span class="muted small">作业 ${esc(item.job_id.slice(0, 8))} ›</span></div>` : ""}
        </div>`;
      }).join("");
      occurrencesHtml = `
        <div class="page-head">
          <h3 class="section-title">触发记录</h3>
          <span class="spacer"></span>
          <button type="button" class="small" data-action="schedule-occurrences-close">关闭</button>
        </div>
        ${occRows ? `<div class="list">${occRows}</div>` : `<div class="card empty">暂无触发记录</div>`}`;
    }
    const P = window.CoinpilotPlan;
    const now = Date.now();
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
      const entries = P.scheduleEntries(schedule.cron);
      const active = entries.filter((item) => item.enabled);
      const offCount = entries.length - active.length;
      const chips = entries.slice(0, 3).map((item) =>
        `<code class="cron-chip${item.enabled ? "" : " off"}"${item.enabled ? "" : ' title="这个时间点已停用"'}>${esc(item.cron)}</code>`).join("");
      const moreChip = entries.length > 3
        ? `<span class="badge">+${entries.length - 3}</span>` : "";
      const pointBadge = `${entries.length} 个时间点${offCount ? `（${offCount} 停用）` : ""}`;
      // 下次触发直接用服务端算好的 next_fire_at，避免前端另算一套。
      let nextText = "";
      if (schedule.enabled) {
        if (!active.length) {
          nextText = "全部时间点已停用";
        } else if (schedule.next_fire_at) {
          const nextMs = Date.parse(schedule.next_fire_at);
          if (Number.isFinite(nextMs)) {
            nextText = "下次 " + P.formatLocal(nextMs, schedule.timezone) +
              "（" + P.relativeLabel(nextMs, now) + "）";
          }
        }
      }
      return `
      <div class="row row-clickable" role="button" tabindex="0" title="点击编辑定时规则" data-action="schedule-edit" data-schedule-id="${esc(schedule.id)}">
        <div class="row-main">
          <div class="row-title">
            <span class="row-name">${esc(schedule.name)}</span>
            <span class="badge ${schedule.enabled ? "status-online" : "status-offline"}">${schedule.enabled ? "已启用" : "已停用"}</span>
            <span class="badge">${esc(pointBadge)}</span>
            ${schedule.id === SYSTEM_BALANCE_SCHEDULE_ID ? `<span class="badge status-online">内置</span>` : ""}
          </div>
          <div class="row-sub">
            <span class="row-crons">${chips || `<span class="muted">未设置时间点</span>`}${moreChip}</span>
            <span>·</span>
            <span>${esc(schedule.enabled ? (nextText || "下次触发未知") : "停用中")}</span>
          </div>
          <div class="row-sub">
            <span>${esc(templateName(schedule.template_id))}</span>
            <span>·</span>
            <span>${esc(target)}</span>
            <span>·</span>
            <span>${esc(policies)}</span>
          </div>
        </div>
        <div class="row-side">
          <button type="button" class="small only-desktop" data-action="schedule-edit" data-schedule-id="${esc(schedule.id)}">编辑</button>
          <button type="button" class="small" data-action="schedule-toggle" data-schedule-id="${esc(schedule.id)}">${schedule.enabled ? "停用" : "启用"}</button>
          <button type="button" class="small only-desktop" data-action="schedule-occurrences" data-schedule-id="${esc(schedule.id)}">触发记录</button>
          <details class="menu">
            <summary aria-label="更多操作" title="更多操作">⋯</summary>
            <div class="menu-pop">
              <button type="button" class="menu-mobile" data-action="schedule-edit" data-schedule-id="${esc(schedule.id)}">编辑</button>
              <button type="button" class="menu-mobile" data-action="schedule-occurrences" data-schedule-id="${esc(schedule.id)}">触发记录</button>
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

  function scheduleEntryControls(entry) {
    const P = window.CoinpilotPlan;
    const uid = entry.uid;
    if (entry.mode === "preset") {
      const preset = entry.preset;
      const kinds = P.cronPresets().map((pair) =>
        `<option value="${pair[0]}"${preset.kind === pair[0] ? " selected" : ""}>${esc(pair[1])}</option>`).join("");
      const showTime = ["daily", "weekdays", "weekly", "monthly"].includes(preset.kind);
      const dayChips = [[1, "一"], [2, "二"], [3, "三"], [4, "四"], [5, "五"], [6, "六"], [0, "日"]]
        .map((pair) => {
          const on = preset.days.includes(pair[0]);
          return `<button type="button" class="day-chip${on ? " on" : ""}" data-action="schedule-entry-day" data-uid="${esc(uid)}" data-day="${pair[0]}" aria-pressed="${on}">${pair[1]}</button>`;
        }).join("");
      const domOptions = Array.from({ length: 31 }, (_, index) => index + 1).map((day) =>
        `<option value="${day}"${preset.dom === day ? " selected" : ""}>${day} 日</option>`).join("");
      return `<div class="preset-grid">
        <label class="field">频率<select data-sched-uid="${esc(uid)}" data-sched-field="kind">${kinds}</select></label>
        <label class="field" data-sched-part="time"${showTime ? "" : " hidden"}>时间<input type="time" data-sched-uid="${esc(uid)}" data-sched-field="time" value="${esc(preset.time)}"></label>
        <label class="field" data-sched-part="dom"${preset.kind === "monthly" ? "" : " hidden"}>每月第几天<select data-sched-uid="${esc(uid)}" data-sched-field="dom">${domOptions}</select></label>
        <div class="field" data-sched-part="week"${preset.kind === "weekly" ? "" : " hidden"}>星期<div class="day-chips">${dayChips}</div></div>
        <label class="field" data-sched-part="interval"${preset.kind === "interval" ? "" : " hidden"}>间隔（分钟）<input type="number" min="1" max="59" step="1" data-sched-uid="${esc(uid)}" data-sched-field="interval" value="${esc(preset.interval)}"></label>
        <label class="field" data-sched-part="minute"${preset.kind === "hourly" ? "" : " hidden"}>每小时第几分钟<input type="number" min="0" max="59" step="1" data-sched-uid="${esc(uid)}" data-sched-field="minute" value="${esc(preset.minute)}"></label>
      </div>`;
    }
    if (entry.mode === "custom") {
      const fields = [["minute", "分", "0–59"], ["hour", "时", "0–23"],
        ["dom", "日", "1–31"], ["month", "月", "1–12"], ["dow", "周", "0–7"]];
      return `<div class="cron-fields">${fields.map((item) =>
        `<label class="field"><span>${item[1]}</span><input class="mono" data-sched-uid="${esc(uid)}" data-sched-field="custom-${item[0]}" value="${esc(entry.custom[item[0]])}" autocomplete="off"><small>${item[2]}</small></label>`).join("")}</div>
        <p class="cron-hint">每格支持 <code>*</code>、列表 <code>1,3</code>、范围 <code>1-5</code>、步长 <code>*/10</code>。</p>`;
    }
    return `<label class="field">表达式
      <input class="mono" data-sched-uid="${esc(uid)}" data-sched-field="text" value="${esc(entry.text)}" placeholder="分 时 日 月 周，例如 0 8 * * *" autocomplete="off" spellcheck="false">
      <small>五个字段：分 时 日 月 周。</small></label>`;
  }

  function scheduleEntryHtml(entry, index, total) {
    const P = window.CoinpilotPlan;
    const uid = entry.uid;
    const on = entry.enabled !== false;
    const desc = P.describeCron(entry.text) || "自定义表达式";
    const modes = P.cronModes().map((pair) => {
      const active = entry.mode === pair[0];
      return `<button type="button" role="tab" aria-selected="${active}" class="${active ? "active" : ""}" data-action="schedule-entry-mode" data-uid="${esc(uid)}" data-mode="${pair[0]}">${esc(pair[1])}</button>`;
    }).join("");
    return `<div class="cron-entry${on ? "" : " off"}" data-entry="${esc(uid)}">
      <div class="entry-head">
        <span class="entry-no">时间点 ${index + 1}</span>
        <code class="cron-chip big" data-role="chip">${esc(entry.text || "（空）")}</code>
        <span class="cron-human" data-role="desc">${esc(desc)}</span>
        <label class="entry-switch" title="单独控制这个时间点是否触发">
          <input type="checkbox" data-sched-uid="${esc(uid)}" data-sched-field="enabled"${on ? " checked" : ""}>
          <span data-role="en-label">${on ? "启用" : "已停用"}</span>
        </label>
        <div class="seg" role="tablist" aria-label="时间点填写方式">${modes}</div>
        <button type="button" class="small icon-button danger" data-action="schedule-entry-remove" data-uid="${esc(uid)}"${total <= 1 ? " disabled" : ""} title="删除这个时间点" aria-label="删除时间点 ${index + 1}">✕</button>
      </div>
      <div class="entry-body">
        <div data-sched-controls="${esc(uid)}">${scheduleEntryControls(entry)}</div>
        <p class="entry-error error" data-role="error" role="alert"></p>
      </div>
    </div>`;
  }

  function renderScheduleEditor() {
    const editor = state.scheduleEditor;
    const templateOptions = [`<option value="">保留当前执行计划</option>`].concat(
      state.templates.map((template) =>
        `<option value="${esc(template.id)}" ${template.id === editor.templateId ? "selected" : ""}>${esc(template.name)} · r${esc(template.revision)}</option>`)
    ).join("");
    const deviceOptions = scheduleTargetOptions(editor.targetType, editor.targetId);
    const entries = editor.entries || [];
    const entriesHtml = entries.map((entry, index) =>
      scheduleEntryHtml(entry, index, entries.length)).join("");
    return `
      <form id="schedule-form" class="card" novalidate>
        <div class="page-head">
          <button type="button" class="small page-back" data-action="schedule-cancel" aria-label="返回定时规则列表">← 定时列表</button>
          <h3>${editor.id ? "编辑定时规则" : "新建定时规则"}</h3>
        </div>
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
          <label class="field">时区
            <input id="schedule-timezone" type="text" value="${esc(editor.timezone)}" required>
            <small>所有时间点共用这个时区</small>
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
        <div class="section-block">
          <div class="section-head">
            <h4>触发时间</h4>
            <span class="muted" id="schedule-entry-summary"></span>
            <span class="spacer"></span>
            <button type="button" class="small ghost-line" data-action="schedule-entry-add">＋ 添加时间点</button>
          </div>
          <div class="shared-hint">上面的模板、目标、时区和各项策略由下面所有时间点共用；每条时间点只决定什么时候触发，可单独停用。</div>
          <div id="schedule-entries">${entriesHtml}</div>
          <div class="cron-next">
            <div class="cron-next-title">全部启用的时间点合并后，接下来 5 次触发 · <span id="schedule-preview-tz">${esc(editor.timezone)}</span></div>
            <ol id="schedule-preview-list"></ol>
          </div>
        </div>
        <div class="form-actions">
          <button type="submit" class="primary">保存规则</button>
          <button type="button" data-action="schedule-cancel">取消</button>
        </div>
        <p id="schedule-form-error" class="error"></p>
      </form>`;
  }

  function scheduleEntryByUid(uid) {
    const editor = state.scheduleEditor;
    if (!editor) return null;
    return (editor.entries || []).find((entry) => entry.uid === uid) || null;
  }

  function refreshScheduleEntryDom(entry) {
    const root = document.querySelector(`.cron-entry[data-entry="${entry.uid}"]`);
    if (!root) return;
    const on = entry.enabled !== false;
    root.classList.toggle("off", !on);
    const chip = root.querySelector('[data-role="chip"]');
    if (chip) chip.textContent = entry.text || "（空）";
    const desc = root.querySelector('[data-role="desc"]');
    if (desc) {
      desc.textContent = window.CoinpilotPlan.describeCron(entry.text) || "自定义表达式";
    }
    const enLabel = root.querySelector('[data-role="en-label"]');
    if (enLabel) enLabel.textContent = on ? "启用" : "已停用";
    const errorEl = root.querySelector('[data-role="error"]');
    if (errorEl) errorEl.textContent = window.CoinpilotPlan.scheduleEntryError(entry);
  }

  function refreshSchedulePreview() {
    const editor = state.scheduleEditor;
    if (!editor) return;
    const listEl = $("schedule-preview-list");
    const tzEl = $("schedule-preview-tz");
    const summaryEl = $("schedule-entry-summary");
    if (tzEl) tzEl.textContent = editor.timezone;
    const entries = editor.entries || [];
    const active = entries.filter((entry) => entry.enabled !== false);
    if (summaryEl) {
      summaryEl.textContent = `共 ${entries.length} 个时间点（${active.length} 个启用）· 最多 ${window.CoinpilotPlan.cronMaxEntries} 个`;
    }
    if (!listEl) return;
    const seen = {};
    let dupHtml = "";
    active.forEach((entry) => {
      const text = String(entry.text || "").trim();
      if (!text) return;
      if (seen[text] !== undefined) {
        dupHtml += `<li class="dup-hint">时间点 ${entries.indexOf(entry) + 1} 与时间点 ${seen[text] + 1} 表达式相同，请修改或删除其中一个</li>`;
      } else {
        seen[text] = entries.indexOf(entry);
      }
    });
    const crons = active.map((entry) => entry.text).filter((text) => String(text || "").trim());
    if (!crons.length) {
      listEl.innerHTML = dupHtml + `<li class="empty">${active.length ? "先添加一个有效的时间点" : "所有时间点都已停用，不会触发"}</li>`;
      return;
    }
    const now = Date.now();
    const items = window.CoinpilotPlan.schedulePreview(crons, editor.timezone, 5, now);
    if (!items.length) {
      listEl.innerHTML = dupHtml + `<li class="empty">这些时间点在可预见范围内都不会触发</li>`;
      return;
    }
    const offset = new Date(now).getUTCFullYear();
    listEl.innerHTML = dupHtml + items.map((item, index) => {
      const when = window.CoinpilotPlan.formatLocal(item.ms, editor.timezone, {
        year: new Date(item.ms).getUTCFullYear() !== offset,
      });
      return `<li>
        <span class="idx">${index + 1}</span>
        <span class="when">${esc(when)}</span>
        <span class="rel">${esc(window.CoinpilotPlan.relativeLabel(item.ms, now))}</span>
        <span class="from">· 时间点 ${item.idx + 1}</span>
      </li>`;
    }).join("");
  }

  function applyScheduleEntryInput(target) {
    const uid = target.dataset.schedUid;
    const field = target.dataset.schedField;
    const entry = scheduleEntryByUid(uid);
    if (!entry || !field) return;
    if (field === "enabled") {
      entry.enabled = target.checked;
      refreshScheduleEntryDom(entry);
      refreshSchedulePreview();
      return;
    }
    if (field === "text") {
      entry.text = target.value;
      entry.buildError = "";
    } else if (field === "kind") {
      entry.preset.kind = target.value;
      window.CoinpilotPlan.computeScheduleEntry(entry);
      const box = document.querySelector(`[data-sched-controls="${uid}"]`);
      if (box) box.innerHTML = scheduleEntryControls(entry);
      refreshScheduleEntryDom(entry);
      refreshSchedulePreview();
      return;
    } else if (field === "time") {
      entry.preset.time = target.value || "08:00";
      window.CoinpilotPlan.computeScheduleEntry(entry);
    } else if (field === "dom") {
      entry.preset.dom = Number(target.value) || 1;
      window.CoinpilotPlan.computeScheduleEntry(entry);
    } else if (field === "interval") {
      entry.preset.interval = Number(target.value) || 1;
      window.CoinpilotPlan.computeScheduleEntry(entry);
    } else if (field === "minute") {
      entry.preset.minute = Number(target.value) || 0;
      window.CoinpilotPlan.computeScheduleEntry(entry);
    } else if (field.indexOf("custom-") === 0) {
      entry.custom[field.slice(7)] = target.value;
      window.CoinpilotPlan.computeScheduleEntry(entry);
    } else {
      return;
    }
    refreshScheduleEntryDom(entry);
    refreshSchedulePreview();
  }

  function collectScheduleEditor() {
    const editor = state.scheduleEditor;
    if (!editor) return;
    const read = (id, fallback) => $(id) ? $(id).value : fallback;
    editor.name = read("schedule-name", editor.name);
    editor.templateId = read("schedule-template", editor.templateId);
    editor.targetType = read("schedule-target-type", editor.targetType);
    editor.targetId = read("schedule-target", editor.targetId);
    editor.timezone = read("schedule-timezone", editor.timezone);
    editor.resume = read("schedule-resume", editor.resume);
    editor.busyPolicy = read("schedule-busy", editor.busyPolicy);
    editor.misfirePolicy = read("schedule-misfire", editor.misfirePolicy);
    editor.graceSeconds = Number(read("schedule-grace", editor.graceSeconds));
    editor.priority = Number(read("schedule-priority", editor.priority));
    editor.enabled = $("schedule-enabled") ? $("schedule-enabled").checked : editor.enabled;
  }

  /* 收集并校验时间点，返回 {crons, problems}；停用且空白的行直接忽略。 */
  function collectScheduleEntries() {
    const editor = state.scheduleEditor;
    const P = window.CoinpilotPlan;
    const crons = [];
    const problems = [];
    const seen = {};
    (editor.entries || []).forEach((entry, index) => {
      P.computeScheduleEntry(entry);
      refreshScheduleEntryDom(entry);
      const text = String(entry.text || "").trim();
      const off = entry.enabled === false;
      if (!text) {
        if (!off) problems.push(`第 ${index + 1} 个时间点还没有填写`);
        return;
      }
      const error = P.scheduleEntryError(entry);
      if (error) {
        problems.push(`第 ${index + 1} 个时间点：${error}`);
        return;
      }
      if (seen[text] !== undefined) {
        const prev = seen[text];
        if (!off && !prev.off) {
          problems.push(`第 ${index + 1} 个时间点与时间点 ${prev.index + 1} 重复`);
        } else if (!off && prev.off) {
          prev.record.enabled = true;
        }
        return;
      }
      const record = { cron: text, enabled: !off };
      seen[text] = { index, off, record };
      crons.push(record);
    });
    if (!crons.some((item) => item.enabled)) {
      problems.push("至少启用一个时间点");
    }
    return { crons, problems };
  }

  async function submitScheduleForm() {
    collectScheduleEditor();
    const editor = state.scheduleEditor;
    const errorEl = $("schedule-form-error");
    errorEl.textContent = "";
    if (!editor.name.trim()) {
      errorEl.textContent = "请填写规则名称";
      return;
    }
    if (!editor.templateId && !editor.id) {
      errorEl.textContent = "请选择模板";
      return;
    }
    if (!editor.targetId) {
      errorEl.textContent = "请选择目标设备或设备组";
      return;
    }
    const { crons, problems } = collectScheduleEntries();
    if (problems.length) {
      errorEl.textContent = problems.join("；");
      return;
    }
    const body = {
      name: editor.name.trim(),
      crons,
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
      await loadPlanData();
      renderPlansContent();
      updateBreadcrumb();
      pushRoute({ replace: true });
    } catch (e) {
      errorEl.textContent = e.message;
    }
  }

  // ------------------------------------------------------------ 事件
  async function handleMainClick(event) {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    // 列表整行可点时，行内按钮、⋯ 菜单、链接等内部控件优先处理自身逻辑，不冒泡成点行。
    if (target.classList.contains("row") &&
        event.target.closest("button, a, summary, details, input, select, textarea, label")) {
      return;
    }
    const action = target.dataset.action;
    if (action === "device-target-add") {
      window.CoinpilotPlan.addDeviceTargetRow(target);
      return;
    }
    if (action === "device-target-remove") {
      window.CoinpilotPlan.removeDeviceTargetRow(target);
      return;
    }
    if (action === "view-screen") {
      const deviceId = target.dataset.deviceId;
      if (state.screenDeviceId === deviceId) {
        clearScreen();
        renderDevices();
        return;
      }
      openScreen(deviceId);
      requestAnimationFrame(scrollPanelIntoView);
      return;
    }
    if (action === "close-screen") {
      clearScreen();
      renderDevices();
      return;
    }
    if (action === "toggle-preview") {
      state.screenPreviewOpen = !state.screenPreviewOpen;
      renderDevices();
      return;
    }
    if (action === "device-status") {
      await refreshDeviceStatus(target.dataset.deviceId, true);
      return;
    }
    if (action === "device-apps") {
      await refreshDeviceApps(target.dataset.deviceId, true);
      return;
    }
    if (action === "device-control") {
      await runDeviceControl(target.dataset.deviceId, target.dataset.control);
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
    if (action === "disable-device") {
      const deviceId = target.dataset.deviceId;
      const name = target.dataset.name || deviceId;
      const confirmed = await confirmDialog({
        title: "下线设备",
        message: `确认下线「${name}」？下线后代理停止重连，也不再派发定时任务；已排队的作业保留，恢复上线后继续。`,
        confirmLabel: "下线设备",
      });
      if (!confirmed) return;
      target.disabled = true;
      try {
        await api("/api/devices/" + encodeURIComponent(deviceId) + "/disable", {
          method: "POST", body: { reason: "人工下线（设备带离）" },
        });
        toast("设备已下线，代理已停止重连");
        if (state.screenDeviceId === deviceId) clearScreen();
        await refreshDevices();
      } catch (e) {
        toast(e.message);
        target.disabled = false;
      }
      return;
    }
    if (action === "enable-device") {
      const deviceId = target.dataset.deviceId;
      target.disabled = true;
      try {
        await api("/api/devices/" + encodeURIComponent(deviceId) + "/enable", {
          method: "POST", body: {},
        });
        toast("设备已恢复上线，正在重新连接");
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
      const confirmed = await confirmDialog({
        title: "删除设备",
        message: `确认删除设备「${label}」？删除后将从列表隐藏并停止派发，历史作业保留。`,
        confirmLabel: "删除设备",
        danger: true,
      });
      if (!confirmed) return;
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
    if (action === "system-backup") {
      const confirmed = await confirmDialog({
        title: "数据库备份",
        message: "立即生成一份数据库在线备份？",
        confirmLabel: "立即备份",
      });
      if (!confirmed) return;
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
    if (action === "plans-tab") {
      state.plansTab = target.dataset.tab;
      saveUiState();
      state.templateEditor = null;
      state.groupEditor = null;
      state.scheduleEditor = null;
      state.occurrencesScheduleId = null;
      state.scheduleOccurrences = null;
      state.templateSubmitId = null;
      renderPlansContent();
      updateBreadcrumb();
      pushRoute();
      const tabs = document.querySelectorAll("[data-action=plans-tab]");
      tabs.forEach((button) => button.classList.toggle(
        "active", button.dataset.tab === state.plansTab));
      return;
    }
    if (action === "template-new") {
      state.templateEditor = newTemplateEditor();
      state.templateSubmitId = null;
      state.planSheetOpen = false;
      renderPlansContent();
      updateBreadcrumb();
      pushRoute();
      return;
    }
    if (action === "template-edit") {
      const template = state.templates.find(
        (item) => item.id === target.dataset.templateId);
      if (template) {
        state.templateEditor = editorFromTemplate(template);
        state.templateSubmitId = null;
        state.planSheetOpen = false;
        renderPlansContent();
        updateBreadcrumb();
        pushRoute();
      }
      return;
    }
    if (action === "template-back" || action === "template-cancel") {
      closePlanSubpage(() => {
        state.templateEditor = null;
        state.planSheetOpen = false;
      });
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
      const confirmed = await confirmDialog({
        title: "删除模板",
        message: `确认删除模板「${name}」？历史作业会保留执行计划。`,
        confirmLabel: "删除模板",
        danger: true,
      });
      if (!confirmed) return;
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
    if (action === "template-submit-open") {
      state.templateSubmitId = target.dataset.templateId;
      state.templateSubmitKey = newKey();
      state.templateEditor = null;
      state.planSheetOpen = false;
      renderPlansContent();
      return;
    }
    if (action === "template-submit-cancel") {
      state.templateSubmitId = null;
      state.templateSubmitKey = null;
      renderPlansContent();
      return;
    }
    if (action === "template-reset-all") {
      const editor = state.templateEditor;
      if (!editor) return;
      const collected = collectTemplateEditorFromDom();
      if (!collected.ok) return;
      if (!editor.steps.some((step) => Object.keys(step.params || {}).length)) {
        toast("没有需要恢复的参数");
        return;
      }
      const confirmed = await confirmDialog({
        title: "恢复全部默认参数",
        message: "清空所有步骤的参数设置，全部恢复为任务默认值？步骤顺序与启用状态保留。",
        confirmLabel: "恢复默认",
        danger: true,
      });
      if (!confirmed) return;
      editor.steps.forEach((step) => { step.params = {}; });
      editor.paramView = "all";
      renderPlansContent();
      return;
    }
    if (action === "step-picker-open") {
      if (state.templateEditor) {
        const collected = collectTemplateEditorFromDom();
        if (!collected.ok) return;
      }
      state.stepPicker = { query: "" };
      renderDialog();
      return;
    }
    if (action === "import-open") {
      if (state.templateEditor) {
        const collected = collectTemplateEditorFromDom();
        if (!collected.ok) return;
      }
      state.importDialog = {
        content: "", filename: "", format: "auto", name: "",
        preview: null, error: "", overwrite: false, templateId: "",
        conflictName: "", copyName: "", busy: false, parsedContent: "",
      };
      renderDialog();
      return;
    }
    if (action === "export-open") {
      const templateId = target.dataset.templateId || "";
      if (!templateId) { toast("请先保存模板再导出"); return; }
      const format = target.dataset.format === "json" ? "json" : "toml";
      const template = state.templates.find((item) => item.id === templateId);
      state.exportDialog = {
        templateId, name: template ? template.name : "", format,
        content: "", loading: true, error: "",
      };
      renderDialog();
      loadExportContent(templateId, format);
      return;
    }
    if (action === "param-mode") {
      window.CoinpilotPlan.setStructuredMode(target);
      return;
    }
    if (action === "plan-step-select" || action === "plan-step-move" ||
        action === "plan-step-toggle" || action === "plan-step-duplicate" ||
        action === "plan-step-remove" || action === "param-view" ||
        action === "param-reset" || action === "param-reset-step") {
      await handlePlanStepAction(action, target);
      return;
    }
    if (action === "plan-sheet-close") {
      closePlanSheet();
      return;
    }
    if (action === "task-group-toggle") {
      const appKey = target.dataset.appKey;
      if (!appKey) return;
      const group = target.closest(".task-group");
      const open = !(group && group.classList.contains("open"));
      state.taskGroupOpen[appKey] = open;
      // 只切换这一组的展开状态，不整页重绘，避免参数面板丢失输入焦点。
      if (group) {
        group.classList.toggle("open", open);
        target.setAttribute("aria-expanded", open ? "true" : "false");
      }
      return;
    }
    if (action === "task-center-pick") {
      const key = target.dataset.taskKey;
      if (!key) return;
      const collected = collectTaskCenterPanel();
      if (!collected.ok) return;
      state.taskCenterSelected = key;
      state.taskCenterParams = {};
      state.taskCenterView = "all";
      state.taskBasket.editingUid = "";
      state.taskBasket.selectedUid = "";
      if (!updateTaskCenterPick()) renderTasks();
      return;
    }
    if (action === "task-cancel-edit") {
      state.taskBasket.editingUid = "";
      state.taskBasket.selectedUid = "";
      state.taskCenterParams = {};
      state.taskCenterView = "all";
      renderTasks();
      return;
    }
    if (action === "task-add-to-basket") {
      const found = taskByKey(state.taskCenterSelected);
      if (!found) return;
      const collected = collectTaskCenterPanel();
      if (!collected.ok) return;
      const basket = state.taskBasket;
      if (basket.editingUid) {
        const step = basket.steps.find((item) => item.uid === basket.editingUid);
        if (step) {
          step.taskKey = found.key;
          step.params = collected.params;
          toast("已更新步骤");
        }
        basket.editingUid = "";
        basket.selectedUid = "";
      } else {
        basket.steps.push({
          uid: nextUid(), id: nextStepId(), taskKey: found.key,
          enabled: true, params: collected.params,
        });
        toast("已加入计划");
      }
      state.taskCenterParams = {};
      state.taskCenterView = "all";
      renderTasks();
      return;
    }
    if (action === "task-direct-submit") {
      const found = taskByKey(state.taskCenterSelected);
      if (!found) return;
      const collected = collectTaskCenterPanel();
      if (!collected.ok) return;
      const targetValue = readBasketTarget();
      if (!targetValue) { toast("请选择目标设备"); return; }
      state.directSubmit = {
        taskKey: found.key,
        params: collected.params,
        target: targetValue,
        priority: "0",
        plan: {
          version: 2,
          name: ("手动 · " + found.task.label).slice(0, 40),
          default_app: found.app.key,
          state_key: manualStateKey(),
          rounds: 1,
          task_interval: 0,
          tasks: [{
            id: nextStepId(), app: found.app.key, task: found.task.key,
            params: collected.params,
          }],
        },
        busy: false,
        error: "",
        key: newKey(),
      };
      renderDialog();
      return;
    }
    if (action === "basket-load-template") {
      const select = $("basket-template");
      const templateId = select ? select.value : "";
      if (!templateId) { toast("请选择模板"); return; }
      const template = state.templates.find((item) => item.id === templateId);
      if (!template) return;
      const P = window.CoinpilotPlan;
      const plan = template.definition && template.definition.plan
        ? template.definition.plan : {};
      const steps = [];
      (plan.tasks || []).forEach((item, index) => {
        const found = taskByKey((item.app || plan.default_app || "") + "|" + item.task);
        if (!found) return;
        const rawId = typeof item.id === "string" ? item.id.trim() : "";
        steps.push({
          uid: nextUid(),
          id: rawId || (found.app.key + ":" + found.task.key + ":" + (index + 1)),
          taskKey: found.key,
          enabled: item.enabled !== false,
          params: P.normalizeParams(found.task, item.params || {}),
        });
      });
      if (!steps.length) { toast("模板没有可用步骤"); return; }
      const basket = state.taskBasket;
      basket.steps = steps;
      basket.selectedUid = "";
      basket.editingUid = "";
      basket.name = template.name;
      basket.rounds = plan.rounds === undefined ? "1" : String(plan.rounds);
      basket.taskInterval = plan.task_interval === undefined
        ? "0" : String(plan.task_interval);
      state.taskCenterParams = {};
      state.taskCenterView = "all";
      toast(`已载入模板「${template.name}」`);
      renderTasks();
      return;
    }
    if (action === "basket-clear") {
      const basket = state.taskBasket;
      if (basket.steps.length) {
        const confirmed = await confirmDialog({
          title: "清空计划篮",
          message: "确认清空计划篮里的全部步骤？",
          confirmLabel: "清空",
          danger: true,
        });
        if (!confirmed) return;
      }
      basket.steps = [];
      basket.selectedUid = "";
      basket.editingUid = "";
      renderTasks();
      return;
    }
    if (action === "basket-save-template") {
      const errorEl = $("basket-error");
      if (errorEl) errorEl.textContent = "";
      const settings = collectBasketFromDom();
      if (!settings.ok) { if (errorEl) errorEl.textContent = settings.error; return; }
      const basket = state.taskBasket;
      if (!basket.steps.length) { if (errorEl) errorEl.textContent = "计划篮为空"; return; }
      const body = {
        name: settings.name,
        rounds: settings.rounds,
        task_interval: settings.taskInterval,
        tasks: basket.steps.map((step) => {
          const found = taskByKey(step.taskKey);
          const item = {
            id: step.id, app: found.app.key, task: found.task.key,
            params: step.params || {},
          };
          if (step.enabled === false) item.enabled = false;
          return item;
        }),
      };
      target.disabled = true;
      try {
        const data = await api("/api/templates", { method: "POST", body });
        toast(`已保存为模板「${data.template.name}」`);
        await loadPlanData();
        renderTasks();
      } catch (e) {
        if (errorEl) errorEl.textContent = e.message;
        target.disabled = false;
      }
      return;
    }
    if (action === "basket-submit") {
      const errorEl = $("basket-error");
      if (errorEl) errorEl.textContent = "";
      const settings = collectBasketFromDom();
      if (!settings.ok) { if (errorEl) errorEl.textContent = settings.error; return; }
      const basket = state.taskBasket;
      const enabledSteps = basket.steps.filter((step) => step.enabled !== false);
      if (!enabledSteps.length) { if (errorEl) errorEl.textContent = "计划篮没有启用的步骤"; return; }
      const targetValue = readBasketTarget();
      if (!targetValue) { if (errorEl) errorEl.textContent = "请选择目标设备"; return; }
      const tasks = basket.steps.map((step) => {
        const found = taskByKey(step.taskKey);
        const item = {
          id: step.id, app: found.app.key, task: found.task.key,
          params: step.params || {},
        };
        if (step.enabled === false) item.enabled = false;
        return item;
      });
      const plan = {
        version: 2,
        name: settings.name,
        default_app: tasks[0].app,
        state_key: manualStateKey(),
        rounds: settings.rounds,
        task_interval: settings.taskInterval,
        tasks,
      };
      target.disabled = true;
      try {
        const data = await api("/api/jobs", {
          method: "POST",
          idempotencyKey: newKey(),
          body: Object.assign(targetBodyFromValue(targetValue), { plan }),
        });
        if (data.job) {
          toast("已提交到队列");
          openJob(data.job.id);
        } else {
          toast(`已生成 ${(data.jobs || []).length} 个作业`);
          state.view = "runs";
          state.selectedJobId = null;
          updateNav();
          await refreshJobs();
          renderRuns();
          pushRoute();
        }
      } catch (e) {
        if (errorEl) errorEl.textContent = e.message;
        target.disabled = false;
      }
      return;
    }
    if (action === "group-new") {
      state.groupEditor = { id: null, name: "", deviceIds: [] };
      renderPlansContent();
      updateBreadcrumb();
      pushRoute();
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
        updateBreadcrumb();
        pushRoute();
      }
      return;
    }
    if (action === "group-cancel") {
      closePlanSubpage(() => { state.groupEditor = null; });
      return;
    }
    if (action === "group-delete") {
      const groupId = target.dataset.groupId;
      const name = target.dataset.name || groupId;
      const confirmed = await confirmDialog({
        title: "删除设备组",
        message: `确认删除设备组「${name}」？成员设备本身不会被删除。`,
        confirmLabel: "删除设备组",
        danger: true,
      });
      if (!confirmed) return;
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
      state.scheduleEditor = newScheduleEditor();
      renderPlansContent();
      updateBreadcrumb();
      pushRoute();
      return;
    }
    if (action === "schedule-edit") {
      const schedule = state.schedules.find(
        (item) => item.id === target.dataset.scheduleId);
      if (schedule) {
        state.scheduleEditor = scheduleEditorFrom(schedule);
        renderPlansContent();
        updateBreadcrumb();
        pushRoute();
      }
      return;
    }
    if (action === "schedule-cancel") {
      closePlanSubpage(() => {
        state.scheduleEditor = null;
      });
      return;
    }
    if (action === "schedule-entry-add") {
      const editor = state.scheduleEditor;
      if (!editor) return;
      collectScheduleEditor();
      const P = window.CoinpilotPlan;
      if (editor.entries.length >= P.cronMaxEntries) {
        toast(`一条规则最多 ${P.cronMaxEntries} 个时间点`);
        return;
      }
      const entry = P.newScheduleEntry("0 20 * * *", true);
      editor.entries.push(entry);
      renderPlansContent();
      requestAnimationFrame(() => {
        const root = document.querySelector(`.cron-entry[data-entry="${entry.uid}"]`);
        if (root) root.scrollIntoView({ block: "center", behavior: "smooth" });
      });
      return;
    }
    if (action === "schedule-entry-remove") {
      const editor = state.scheduleEditor;
      if (!editor) return;
      collectScheduleEditor();
      const index = editor.entries.findIndex(
        (entry) => entry.uid === target.dataset.uid);
      if (index < 0) return;
      if (editor.entries.length <= 1) {
        toast("至少要保留一个时间点");
        return;
      }
      editor.entries.splice(index, 1);
      renderPlansContent();
      toast(`已删除时间点 ${index + 1}`);
      return;
    }
    if (action === "schedule-entry-mode") {
      const entry = scheduleEntryByUid(target.dataset.uid);
      if (!entry) return;
      const P = window.CoinpilotPlan;
      const mode = target.dataset.mode;
      if (mode === "custom") {
        try {
          const spec = P.parseCron(entry.text);
          entry.custom = {
            minute: spec.fields[0], hour: spec.fields[1], dom: spec.fields[2],
            month: spec.fields[3], dow: spec.fields[4],
          };
        } catch (e) { /* 保留上次的结构化值 */ }
      } else if (mode === "preset") {
        const preset = P.detectCronPreset(entry.text);
        if (preset) entry.preset = preset;
      }
      entry.mode = mode;
      P.computeScheduleEntry(entry);
      const box = document.querySelector(`[data-sched-controls="${entry.uid}"]`);
      if (box) box.innerHTML = scheduleEntryControls(entry);
      const root = document.querySelector(`.cron-entry[data-entry="${entry.uid}"]`);
      if (root) {
        root.querySelectorAll(".entry-head .seg button").forEach((button) => {
          const active = button.dataset.mode === entry.mode;
          button.classList.toggle("active", active);
          button.setAttribute("aria-selected", active ? "true" : "false");
        });
      }
      refreshScheduleEntryDom(entry);
      refreshSchedulePreview();
      return;
    }
    if (action === "schedule-entry-day") {
      const entry = scheduleEntryByUid(target.dataset.uid);
      if (!entry) return;
      const day = Number(target.dataset.day);
      const days = entry.preset.days;
      const index = days.indexOf(day);
      if (index >= 0) days.splice(index, 1);
      else days.push(day);
      window.CoinpilotPlan.computeScheduleEntry(entry);
      const on = index < 0;
      target.classList.toggle("on", on);
      target.setAttribute("aria-pressed", on ? "true" : "false");
      refreshScheduleEntryDom(entry);
      refreshSchedulePreview();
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
      const confirmed = await confirmDialog({
        title: "删除定时规则",
        message: `确认删除定时规则「${name}」？历史触发记录会保留。`,
        confirmLabel: "删除规则",
        danger: true,
      });
      if (!confirmed) return;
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
        updateBreadcrumb();
        pushRoute();
      } catch (e) { toast(e.message); }
      return;
    }
    if (action === "schedule-occurrences-close") {
      closePlanSubpage(() => {
        state.occurrencesScheduleId = null;
        state.scheduleOccurrences = null;
      });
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
      const confirmed = await confirmDialog({
        title: "踢下线",
        message: `确认让用户「${username}」的所有登录会话失效？`,
        confirmLabel: "踢下线",
        danger: true,
      });
      if (!confirmed) return;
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
      pushRoute({ replace: true });
      return;
    }
    if (action === "device-filter") {
      state.deviceFilter = target.dataset.filter || "all";
      renderDevices();
      return;
    }
    if (action === "stats-prev-day" || action === "stats-next-day") {
      const current = state.statsDay ||
        (state.statsData && state.statsData.day);
      if (!current) return;
      state.statsDay = statsShiftDay(
        current, action === "stats-prev-day" ? -1 : 1);
      state.statsLastFetch = 0;
      pushRoute({ replace: true });
      try { await refreshStats(); } catch (e) { toast(e.message); }
      return;
    }
    if (action === "stats-today") {
      state.statsDay = null;
      state.statsLastFetch = 0;
      pushRoute({ replace: true });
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
            ? `没有可采集的设备（${skipped} 台跳过：设备忙、已下线或已有待执行快照）`
            : "没有可采集的设备");
        }
      } catch (e) { toast(e.message); }
      finally {
        state.incomeCollecting = false;
        if (state.view === "stats") renderStats();
      }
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
      if (window.matchMedia && window.matchMedia("(max-width: 720px)").matches) {
        if (!state.statsSheetOpen) {
          state.statsSheetOpen = true;
          renderStatsSheet();
          overlayPush("statsSheet");
        } else {
          renderStatsSheet();
        }
      }
      return;
    }
    if (action === "stats-sheet-close") {
      closeStatsSheet();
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
      if (device.blocked) { toast("设备被结果未知作业封锁，请先处理"); return; }
      const found = taskByKey(sel.app + "|" + sel.task);
      if (!found) { toast("当前任务目录中找不到该任务"); return; }
      const P = window.CoinpilotPlan;
      const latest = (state.statsRecords || [])[0] || null;
      const params = P.normalizeParams(
        found.task, latest && latest.params && typeof latest.params === "object"
          ? latest.params : {});
      state.resubmit = {
        deviceId: sel.deviceId,
        app: sel.app,
        task: sel.task,
        record: latest,
        params,
        view: Object.keys(params).length ? "modified" : "all",
        priority: "0",
        error: "",
        busy: false,
        key: newKey(),
      };
      renderDialog();
      return;
    }
    if (action === "submit-device") {
      state.prefDevice = target.dataset.deviceId || "";
      if (state.prefDevice) {
        state.taskBasket.target = "device:" + state.prefDevice;
      }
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
      goBackToJobOrigin();
      return;
    }
    if (action === "toggle-incident") {
      const key = target.dataset.incidentKey;
      if (!key) return;
      const next = !state.attachmentOpen[key];
      state.attachmentOpen[key] = next;
      state.attachmentSeen[key] = true;
      const block = target.closest(".incident-block");
      if (block) {
        block.classList.toggle("open", next);
        target.setAttribute("aria-expanded", next ? "true" : "false");
        const body = block.querySelector(".incident-body");
        if (body) body.classList.toggle("hidden", !next);
      }
      return;
    }
    if (action === "jump-incident") {
      const ids = String(target.dataset.incidentIds || "")
        .split(",").filter(Boolean);
      if (!ids.length) return;
      let firstBlock = null;
      document.querySelectorAll(".incident-block").forEach((block) => {
        const incidentId = block.dataset.incidentId || "";
        if (!ids.includes(incidentId)) return;
        const key = block.dataset.incidentKey;
        if (key) {
          state.attachmentOpen[key] = true;
          state.attachmentSeen[key] = true;
        }
        block.classList.add("open");
        const head = block.querySelector(".incident-head");
        if (head) head.setAttribute("aria-expanded", "true");
        const body = block.querySelector(".incident-body");
        if (body) body.classList.remove("hidden");
        if (!firstBlock) firstBlock = block;
      });
      if (firstBlock && typeof firstBlock.scrollIntoView === "function") {
        firstBlock.scrollIntoView({ block: "center", behavior: "smooth" });
      }
      return;
    }
    if (action === "preview-attachment") {
      openAttachmentPreview(target.dataset.attachmentId || "");
      return;
    }
    if (action === "select-log") {
      const attemptId = target.dataset.attemptId;
      if (attemptId && attemptId !== state.logAttemptId) {
        state.logAttemptId = attemptId;
        state.logCursor = 0;
        state.logEntries = [];
        state.logGaps = [];
        state.logChromeSig = "";
        renderLogs(true);
        try { await refreshLogs(); } catch (e) { toast(e.message); }
      }
      if (target.closest(".attempt-block")) {
        const card = $("section-log");
        if (card && typeof card.scrollIntoView === "function") {
          card.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
      return;
    }
    if (action === "log-filter") {
      state.logLevelFilter = target.dataset.level || "all";
      state.logChromeSig = "";
      renderLogs(false);
      return;
    }
    if (action === "log-step-only") {
      state.logStepOnly = !state.logStepOnly;
      state.logChromeSig = "";
      renderLogs(false);
      return;
    }
    if (action === "log-step-toggle") {
      const key = target.dataset.stepKey || "";
      if (!key) return;
      const current = state.logStepOpen[key];
      const stepInfos = logStepInfo(state.currentJob, currentLogAttempt());
      const parts = key.split(":");
      const index = Number(parts[parts.length - 1]);
      const defaultOpen = index === stepInfos.length - 1;
      state.logStepOpen[key] = typeof current === "boolean" ? !current : !defaultOpen;
      renderLogs(false);
      return;
    }
    if (action === "log-jump-latest") {
      state.logFollow = true;
      state.logUnseen = 0;
      const box = $("job-logs");
      if (box) box.scrollTop = box.scrollHeight;
      updateLogFollowUi();
      return;
    }
    if (action === "snapshot-mode") {
      const mode = target.dataset.mode === "json" ? "json" : "visual";
      state.snapshotMode = mode;
      try { localStorage.setItem("coinpilot.snapshotMode", mode); } catch (e) {}
      const card = $("section-snapshot");
      if (card && state.currentJob) card.innerHTML = renderSnapshotCard(state.currentJob);
      return;
    }
    if (action === "copy-snapshot-json") {
      const job = state.currentJob;
      if (!job) return;
      const ok = await copyToClipboard(JSON.stringify(
        job.plan_snapshot == null ? {} : job.plan_snapshot, null, 2));
      toast(ok ? "已复制执行计划 JSON" : "复制失败，请手动选择复制");
      return;
    }
    if (action === "goto-task-center") {
      setView("tasks");
      return;
    }
    if (action === "copy-log") {
      const attempt = currentLogAttempt();
      if (!attempt) return;
      const filter = state.logLevelFilter || "all";
      const text = logExportLines(filter, false);
      const count = state.logEntries.filter((entry) => logMatchesFilter(entry, filter)).length;
      const ok = await copyToClipboard(text);
      toast(ok ? `已复制第 ${attempt.number} 次尝试日志（${count} 行）` : "复制失败，请使用下载日志");
      return;
    }
    if (action === "download-log") {
      const job = state.currentJob;
      const attempt = currentLogAttempt();
      if (!job || !attempt) return;
      const filter = state.logLevelFilter || "all";
      const filterLabel = logFilterLabel(filter);
      const text = logExportLines(filter, true) + "\n";
      const started = attempt.started_at || attempt.accepted_at || "";
      const dateText = started.slice(0, 10) || "未知日期";
      const timeText = started.slice(11, 16).replace(":", "") || "0000";
      const filename = `coinpilot_日志_${dateText}_${timeText}_${safeFilePart(jobTitle(job))}_第${attempt.number}次尝试${filter === "all" ? "" : "_" + filterLabel}.log`;
      downloadTextFile(filename, text);
      toast("已生成 " + filename);
      return;
    }
    if (action === "toggle-all-incidents") {
      const job = state.currentJob;
      if (!job) return;
      const groups = buildAttachmentGroups(job);
      const anyOpen = groups.some((group) => state.attachmentOpen[group.key]);
      groups.forEach((group) => { state.attachmentOpen[group.key] = !anyOpen; });
      const el = $("job-attachments");
      if (el) el.innerHTML = renderAttachmentsHtml(job);
      return;
    }
    if (action === "download-attachments-zip") {
      const jobId = state.selectedJobId;
      if (!jobId) return;
      const link = document.createElement("a");
      link.href = "/api/jobs/" + encodeURIComponent(jobId) + "/attachments/zip";
      link.download = "";
      document.body.appendChild(link);
      link.click();
      link.remove();
      return;
    }
    if (action === "toggle-events-all") {
      state.eventsShowAll = !state.eventsShowAll;
      const el = $("job-events");
      if (el && state.currentJob) {
        el.innerHTML = renderEventsHtml(state.currentJob);
      }
      return;
    }
    if (action === "cancel-job") {
      const confirmed = await confirmDialog({
        title: "取消作业",
        message: "确认取消这个作业？已经发生的操作不会回滚。",
        confirmLabel: "取消作业",
        danger: true,
      });
      if (!confirmed) return;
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
        complete: { title: "标记完成", message: "确认标记为完成？", confirmLabel: "标记完成" },
        requeue: { title: "重新排队", message: "确认手机上未执行，并重新排队？", confirmLabel: "重新排队" },
        abandon: { title: "放弃作业", message: "确认放弃这个作业？", confirmLabel: "放弃作业", danger: true },
      };
      const noteEl = $("resolve-note");
      const note = noteEl ? noteEl.value : "";
      const options = labels[decision] ||
        { title: "处理作业", message: "确认处理？", confirmLabel: "确认" };
      const confirmed = await confirmDialog(options);
      if (!confirmed) return;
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
    if (target.dataset && target.dataset.role === "events-raw") {
      state.eventsShowRaw = target.checked;
      const card = $("section-events");
      if (card) card.classList.toggle("show-raw", state.eventsShowRaw);
      return;
    }
    if (target.id === "template-step-task") {
      const editor = state.templateEditor;
      if (!editor) return;
      const collected = collectTemplateEditorFromDom();
      if (!collected.ok) { renderPlansContent(); return; }
      const step = selectedEditorStep(editor);
      if (!step) return;
      const found = taskByKey(target.value);
      if (!found) return;
      step.taskKey = found.key;
      step.params = {};
      editor.paramView = "all";
      editor.error = "";
      renderPlansContent();
      return;
    } else if (target.id === "basket-name" || target.id === "basket-rounds" ||
               target.id === "basket-interval" || target.id === "basket-target") {
      const basket = state.taskBasket;
      if (target.id === "basket-name") basket.name = target.value;
      else if (target.id === "basket-rounds") basket.rounds = target.value;
      else if (target.id === "basket-interval") basket.taskInterval = target.value;
      else basket.target = target.value;
    } else if (target.id === "show-archived-devices") {
      state.showArchivedDevices = target.checked;
      target.blur();
      refreshDevices().catch((e) => toast(e.message));
    } else if (target.id === "resolve-note") {
      state.resolveNote = target.value;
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
    const form = event.target;
    event.preventDefault();
    if (!validateForm(form)) return;
    if (form.id === "template-form") {
      await submitTemplateForm();
    } else if (form.id === "template-submit-form") {
      await submitTemplateTargets();
    } else if (form.id === "group-form") {
      await submitGroupForm();
    } else if (form.id === "schedule-form") {
      await submitScheduleForm();
    } else if (form.id === "device-wizard-form") {
      await submitDeviceWizard(form);
    } else if (form.id === "device-pair-form") {
      await submitDevicePair(form);
    } else if (form.id === "device-address-form") {
      await submitDeviceAddress(form);
    } else if (form.id === "device-name-form") {
      await submitDeviceName(form);
    } else if (form.id === "user-create-form") {
      await submitUserCreate(form);
    } else if (form.id === "user-password-form") {
      await submitUserPassword(form);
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
    const confirmed = await confirmDialog({
      title: "重置密码",
      message: `确认重置用户「${username}」的密码？该用户所有登录会失效。`,
      confirmLabel: "重置密码",
      danger: true,
    });
    if (!confirmed) return;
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
  const STATS_INFO_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M8 7.2v3.4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/><circle cx="8" cy="5.2" r=".8" fill="currentColor"/></svg>';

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

  // 长 ID（32 位十六进制）只显示前 8 位，完整值放在 title 里。
  function statsShortId(value) {
    const text = String(value || "");
    if (!text) return "";
    return text.length > 10 ? text.slice(0, 8) + "…" : text;
  }

  function statsEvidenceHtml(evidence) {
    if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) {
      return "";
    }
    const entries = Object.entries(evidence);
    if (!entries.length) return "";
    const full = JSON.stringify(evidence);
    const chips = entries.slice(0, 3).map(([key, value]) => {
      let text;
      if (value === null || value === undefined) text = "—";
      else if (typeof value === "object") text = JSON.stringify(value);
      else text = String(value);
      if (text.length > 24) text = text.slice(0, 23) + "…";
      return `<span class="stats-evidence" title="${esc(full)}"><span class="stats-evidence-k">${esc(key)}</span>${esc(text)}</span>`;
    });
    if (entries.length > 3) {
      chips.push(`<span class="stats-evidence" title="${esc(full)}">+${entries.length - 3}</span>`);
    }
    return chips.join("");
  }

  function statsOutcomeCategory(outcome) {
    if (outcome === "done") return "done";
    if (STATS_FAILED_OUTCOMES.includes(outcome)) return "failed";
    return "other";
  }

  function statsSourceLabel(source) {
    return { manual: "手动", schedule: "定时", retry: "重试" }[source] || source || "";
  }

  // 应用配色修饰类（ks / hm / dy）：与收益统计、计划篮共用 plan.js 的唯一映射。
  function appColorClass(key) {
    const P = window.CoinpilotPlan;
    return P && P.appColorClass ? P.appColorClass(key) : "";
  }

  function statsTasks(data) {
    const list = [];
    if (!data) return list;
    (data.apps || []).forEach((app) => {
      (app.tasks || []).forEach((task) => list.push({ app, task }));
    });
    return list;
  }

  function statsIsToday(data) {
    if (!state.statsDay) return true;
    return state.statsDay === ((data && (data.today || data.day)) || "");
  }

  function statsRunningStep(device, appKey, taskKey, data) {
    if (!statsIsToday(data)) return null;
    const job = device && device.active_job;
    if (!job || job.status !== "running") return null;
    const current = job.current;
    if (!current || current.app !== appKey || current.task !== taskKey) {
      return null;
    }
    return { job, current, progress: job.progress || {} };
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
    const running = statsRunningStep(device, appKey, taskKey, data);
    const stateKey = running ? "running" : cell.state;
    const stateLabel = running ? "执行中" : (STATS_STATE_LABELS[cell.state] || cell.state);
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

    let liveHtml = "";
    if (running) {
      const job = running.job;
      const progress = running.progress;
      const stepText = progress.total
        ? `第 ${progress.index || 0}/${progress.total} 步` : "";
      const currentLabel = running.current.label || task.label;
      liveHtml = `
        <article class="stats-record stats-record-live">
          <div class="stats-record-top">
            <span class="stats-live-spinner" aria-hidden="true"></span>
            <span class="stats-record-outcome">执行中</span>
            <span class="stats-record-time">${esc(statsClock(job.started_at))}</span>
            ${stepText ? `<span class="stats-record-dur">${esc(stepText)}</span>` : ""}
            ${job.id ? `<button type="button" class="stats-link-btn stats-record-job" data-action="stats-open-job" data-job-id="${esc(job.id)}" title="作业 ${esc(job.id)} · 点击打开作业详情">作业详情</button>` : ""}
          </div>
          <div class="stats-record-reason">${esc(currentLabel)} · 完成后自动写入记录</div>
          <div class="stats-record-foot">
            <span>${esc(job.title || "批次任务")}</span>
            <span>当前步骤已上报</span>
          </div>
        </article>`;
    }

    let recordsHtml = "";
    if (!records.length && !running) {
      recordsHtml = `<div class="stats-empty">${STATS_PHONE_ICON}<span>${esc(state.statsDay || data.day)} 无记录</span></div>`;
    } else {
      recordsHtml = liveHtml + records.map((record) => {
        const cat = statsOutcomeCategory(record.outcome);
        const duration = statsDuration(record.started_at, record.finished_at);
        const evidence = statsEvidenceHtml(record.evidence);
        const reason = record.reason || "";
        const error = record.error && record.error !== reason ? record.error : "";
        const jobId = record.job_id || "";
        const attemptId = record.attempt_id || "";
        return `
          <article class="stats-record">
            <div class="stats-record-top">
              <span class="stats-outcome-dot ${cat}"></span>
              <span class="stats-record-outcome">${esc(STATS_OUTCOME_LABELS[record.outcome] || record.outcome)}</span>
              <span class="stats-record-time">${esc(statsClock(record.started_at))}</span>
              <span class="stats-record-dur">${esc(duration)}</span>
              ${jobId ? `<button type="button" class="stats-link-btn stats-record-job" data-action="stats-open-job" data-job-id="${esc(jobId)}" title="作业 ${esc(jobId)} · 点击打开作业详情">作业详情</button>` : ""}
            </div>
            ${reason ? `<div class="stats-record-reason">${esc(reason)}</div>` : ""}
            ${error ? `<div class="stats-record-error">${esc(error)}</div>` : ""}
            <div class="stats-record-foot">
              <span>${esc(statsSourceLabel(record.source))}</span>
              ${attemptId ? `<span class="stats-record-attempt" title="尝试 ${esc(attemptId)}"><span class="stats-id-label">尝试</span><span class="stats-id-code">${esc(statsShortId(attemptId))}</span></span>` : ""}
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
            <span class="stats-state-badge"><span class="stats-state-dot ${esc(stateKey)}"></span>${esc(stateLabel)}</span>
            <span>·</span>
            <span>${esc(app.label)}</span>
            <span class="row-sub-inline">${esc(appKey)}/${esc(taskKey)}</span>
          </span>
        </div>
        <button type="button" class="small" data-action="stats-resubmit" title="${device.blocked ? "设备被结果未知作业封锁，请先处理" : "重新提交任务"}"${device.blocked ? " disabled" : ""}>重新提交</button>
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
    const html = statsDetailHtml();
    const el = $("stats-detail");
    if (el) {
      el.__statsHtml = html;
      el.innerHTML = html;
    }
    const sheetBody = document.querySelector("#stats-detail-sheet .stats-sheet-body");
    if (sheetBody) {
      sheetBody.innerHTML = html;
      sheetBody.__statsHtml = html;
    }
  }

  function renderStatsSheet() {
    let backdrop = $("stats-sheet-backdrop");
    let sheet = $("stats-detail-sheet");
    if (!state.statsSheetOpen) {
      if (backdrop) backdrop.remove();
      if (sheet) sheet.remove();
      return;
    }
    if (!backdrop) {
      backdrop = document.createElement("div");
      backdrop.id = "stats-sheet-backdrop";
      backdrop.className = "stats-sheet-backdrop";
      backdrop.addEventListener("click", closeStatsSheet);
      document.body.appendChild(backdrop);
    }
    if (!sheet) {
      sheet = document.createElement("section");
      sheet.id = "stats-detail-sheet";
      sheet.className = "stats-card stats-detail-sheet";
      sheet.setAttribute("aria-label", "任务详情");
      const bar = document.createElement("div");
      bar.className = "stats-sheet-bar";
      bar.innerHTML = '<span class="stats-sheet-handle" aria-hidden="true"></span><button type="button" class="small">关闭</button>';
      bar.querySelector("button").addEventListener("click", closeStatsSheet);
      const body = document.createElement("div");
      body.className = "stats-sheet-body";
      sheet.addEventListener("click", handleMainClick);
      sheet.appendChild(bar);
      sheet.appendChild(body);
      document.body.appendChild(sheet);
    }
    const body = sheet.querySelector(".stats-sheet-body");
    const html = statsDetailHtml();
    if (body) {
      body.innerHTML = html;
      body.__statsHtml = html;
    }
  }

  function closeStatsSheetDirect() {
    state.statsSheetOpen = false;
    const backdrop = $("stats-sheet-backdrop");
    if (backdrop) backdrop.remove();
    const sheet = $("stats-detail-sheet");
    if (sheet) sheet.remove();
  }

  function closeStatsSheet() {
    if (!state.statsSheetOpen) return;
    closeStatsSheetDirect();
    overlayClosed("statsSheet");
  }

  function updateStatsMatrixSelection() {
    const sel = state.statsSelected;
    document.querySelectorAll(".stats-cell-btn").forEach((button) => {
      const active = Boolean(sel) && button.dataset.device === sel.deviceId &&
        button.dataset.app === sel.app && button.dataset.task === sel.task;
      button.classList.toggle("selected", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    // 同步缓存，避免下一次定时刷新把仅切换了选中态的矩阵当成变更重写。
    const matrixEl = $("stats-matrix");
    if (matrixEl && state.statsData) {
      matrixEl.__statsHtml = statsMatrixHtml(state.statsData, state.statsIncome || {});
    }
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
    const viewingToday = statsIsToday(data);
    devices.forEach((device) => {
      const dot = deviceDot(device);
      const job = device.active_job;
      const progress = job && job.progress ? job.progress : {};
      const showProgress = Boolean(
        viewingToday && job && job.status === "running" && progress.total);
      const progressText = showProgress
        ? `${progress.index || 0}/${progress.total}` : "";
      const title = deviceStatusTitle(device);
      html += `<th class="stats-device-th" scope="col" title="${esc(title)}"><span class="stats-dev-head"><span class="stats-dev-who"><span class="dot ${esc(dot)}" aria-hidden="true"></span><span class="stats-dev-name">${esc(device.name)}</span></span>${showProgress ? `<span class="stats-dev-progress" title="当前批次进度">${esc(progressText)}</span>` : ""}</span></th>`;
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
          const running = statsRunningStep(device, app.key, task.key, data);
          let title = `${device.name} · ${app.label} / ${task.label}：${STATS_STATE_LABELS[cell.state] || cell.state}`;
          if (running) {
            const p = running.progress;
            title += ` · 执行中${p.total ? `（第 ${p.index || 0}/${p.total} 步）` : ""}`;
          }
          const cls = `stats-cell-btn state-${esc(cell.state)}${running ? " running" : ""}${selected ? " selected" : ""}`;
          html += `<td><button type="button" class="${cls}" data-action="stats-cell" data-device="${esc(device.id)}" data-app="${esc(app.key)}" data-task="${esc(task.key)}" title="${esc(title)}" aria-label="${esc(title)}" aria-pressed="${selected ? "true" : "false"}"><span class="stats-cell-box"></span></button></td>`;
        });
        html += "</tr>";
      });
    });
    html += "</tbody>";
    return html;
  }

  function statsOverviewHtml(data, income) {
    const summary = income.summary || {};
    const incomeApps = income.apps || data.apps || [];
    return `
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
              <span class="app-dot ${appColorClass(app.key)}"></span>${esc(app.label)}
              <b>¥${statsYuan((summary.by_app || {})[app.key])}</b>
            </span>`).join("")}
        </div>
        <button type="button" class="small" data-action="stats-collect" title="${state.incomeCollecting ? "正在采集余额…" : "采集余额（读取各设备当前金币余额）"}"${state.incomeCollecting ? " disabled" : ""}>${state.incomeCollecting ? "采集中…" : "采集余额"}</button>
      </div>`;
  }

  // 内容没变就不写 DOM，避免定时刷新打断文字选中与悬停。
  function setStatsHtml(el, html) {
    if (!el || el.__statsHtml === html) return false;
    el.__statsHtml = html;
    el.innerHTML = html;
    return true;
  }

  // 局部刷新：只替换有变化的区域，并保留矩阵与记录列表的滚动位置。
  function updateStatsView() {
    const data = state.statsData;
    if (!data) return;
    const income = state.statsIncome || {};
    const overviewEl = $("stats-overview");
    const matrixEl = $("stats-matrix");
    const detailEl = $("stats-detail");
    if (!overviewEl || !matrixEl || !detailEl) return;
    setStatsHtml(overviewEl, statsOverviewHtml(data, income));

    const matrixHtml = statsMatrixHtml(data, income);
    if (matrixEl.__statsHtml !== matrixHtml) {
      const scroller = matrixEl.closest(".stats-matrix-scroll");
      const top = scroller ? scroller.scrollTop : 0;
      const left = scroller ? scroller.scrollLeft : 0;
      setStatsHtml(matrixEl, matrixHtml);
      if (scroller) {
        scroller.scrollTop = top;
        scroller.scrollLeft = left;
      }
    }

    const detailHtml = statsDetailHtml();
    if (detailEl.__statsHtml !== detailHtml) {
      const records = detailEl.querySelector(".stats-records");
      const top = records ? records.scrollTop : 0;
      setStatsHtml(detailEl, detailHtml);
      const nextRecords = detailEl.querySelector(".stats-records");
      if (nextRecords) nextRecords.scrollTop = top;
    }
    const sheetBody = document.querySelector("#stats-detail-sheet .stats-sheet-body");
    if (sheetBody && sheetBody.__statsHtml !== detailHtml) {
      const records = sheetBody.querySelector(".stats-records");
      const top = records ? records.scrollTop : 0;
      sheetBody.innerHTML = detailHtml;
      sheetBody.__statsHtml = detailHtml;
      const nextRecords = sheetBody.querySelector(".stats-records");
      if (nextRecords) nextRecords.scrollTop = top;
    }
  }

  function renderStats() {
    if (state.view !== "stats") return;
    const main = $("main");
    const data = state.statsData;
    if (!data) {
      main.innerHTML = `
        <div class="page-head">
          <h2>收益统计</h2>
          <span class="spacer"></span>
        </div>
        <div class="card empty">加载中…</div>`;
      return;
    }
    const income = state.statsIncome || {};
    const day = state.statsDay || data.day;
    // 同一页面骨架（日期未变）走局部刷新，不重建整页。
    const dateLabel = main.querySelector(".stats-date-label");
    if (dateLabel && dateLabel.textContent === day &&
        $("stats-overview") && $("stats-matrix") && $("stats-detail")) {
      updateStatsView();
      return;
    }
    const overview = statsOverviewHtml(data, income);
    const matrixHtml = statsMatrixHtml(data, income);
    const detailHtml = statsDetailHtml();

    main.innerHTML = `
      <div class="page-head">
        <h2>收益统计</h2>
        <span class="spacer"></span>
        <div class="stats-date-picker" role="group" aria-label="选择日期" title="自然日 00:00–24:00 · ${esc(data.timezone || "")}">
          <button type="button" data-action="stats-prev-day" aria-label="前一天" title="前一天">‹</button>
          <span class="stats-date-label">${esc(day)}</span>
          <button type="button" data-action="stats-next-day" aria-label="后一天" title="后一天">›</button>
        </div>
        <button type="button" class="small" data-action="stats-today">今天</button>
      </div>
      <section class="stats-overview" id="stats-overview" aria-label="整体收益">${overview}</section>
      <div class="stats-layout">
        <section class="stats-card" aria-label="任务矩阵">
          <div class="stats-card-head">
            <h3>
              <svg viewBox="0 0 16 16" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.25"><rect x="2" y="2.4" width="12" height="11.2" rx="2"/><path d="M2 6h12M6.2 6v7.6M10.2 6v7.6"/></g></svg>
              任务矩阵
              <span class="stats-info" title="任务矩阵：每行为一个任务（按 APP 分组），每列为一台设备，单元格显示当天该设备执行该任务的结果——完成、失败、无效或未执行，点击单元格可在右侧查看当天记录；成功/有效/执行 = 成功任务数 / 有效任务数（完成 + 失败）/ 执行任务数（当天有记录的任务数）；成功率 = 成功 / 有效，100% 绿色，其余红色" aria-label="统计口径说明">${STATS_INFO_ICON}</span>
            </h3>
            <div class="stats-legend" aria-label="状态图例">
              <span class="stats-legend-item"><span class="stats-legend-box done"></span>完成</span>
              <span class="stats-legend-item"><span class="stats-legend-box failed"></span>失败</span>
              <span class="stats-legend-item"><span class="stats-legend-box invalid"></span>无效</span>
              <span class="stats-legend-item"><span class="stats-legend-box notrun"></span>未执行</span>
              <span class="stats-legend-item"><span class="stats-legend-run" aria-hidden="true"></span>执行中</span>
            </div>
          </div>
          <div class="stats-matrix-scroll" tabindex="0" aria-label="任务状态矩阵，可横向与纵向滚动">
            <table class="stats-matrix" id="stats-matrix">${matrixHtml}</table>
          </div>
        </section>
        <aside class="stats-card stats-detail" id="stats-detail" aria-label="任务详情">${detailHtml}</aside>
      </div>`;
    $("stats-overview").__statsHtml = overview;
    $("stats-matrix").__statsHtml = matrixHtml;
    $("stats-detail").__statsHtml = detailHtml;
    if (state.statsSheetOpen) renderStatsSheet();
  }

  const VIEW_META = {
    devices: { group: "工作", label: "设备管理" },
    tasks: { group: "工作", label: "任务中心" },
    runs: { group: "工作", label: "运行记录" },
    pending: { group: "工作", label: "异常处理" },
    stats: { group: "工作", label: "收益统计" },
    plans: { group: "管理", label: "计划调度" },
    users: { group: "管理", label: "用户管理" },
    system: { group: "管理", label: "系统管理" },
    about: { group: "管理", label: "关于本站" },
  };

  function activeNavView() {
    if (state.view === "runs" && state.selectedJobId && state.jobOrigin) {
      return state.jobOrigin;
    }
    return state.view;
  }

  function plansSubpageLabel() {
    if (state.view !== "plans") return "";
    if (state.templateEditor) return state.templateEditor.id ? "编辑模板" : "新建模板";
    if (state.groupEditor) return state.groupEditor.id ? "编辑设备组" : "新建设备组";
    if (state.scheduleEditor) return state.scheduleEditor.id ? "编辑定时规则" : "新建定时规则";
    if (state.occurrencesScheduleId) return "触发记录";
    return "";
  }

  function topbarTitle() {
    if (state.view === "runs" && state.selectedJobId) {
      const job = state.currentJob && state.currentJob.id === state.selectedJobId
        ? state.currentJob : null;
      return job ? jobTitle(job) : "作业详情";
    }
    if (state.view === "plans") {
      const sub = plansSubpageLabel();
      if (sub) return sub;
    }
    const meta = VIEW_META[state.view] || VIEW_META.stats;
    return meta.label;
  }

  function breadcrumbTrail() {
    const meta = VIEW_META[state.view] || VIEW_META.stats;
    if (state.view === "plans") {
      const sub = plansSubpageLabel();
      const trail = [
        { label: meta.group, group: true },
        { label: meta.label, current: !sub, action: sub ? "plans-root" : "", title: "返回计划调度" },
      ];
      if (sub) trail.push({ label: sub, current: true });
      return trail;
    }
    return [
      { label: meta.group, group: true },
      { label: meta.label, current: true },
    ];
  }

  // 作业详情：标题、状态、设备与短编号都收进顶部路径，页头不再重复一份。
  function breadcrumbJobHtml() {
    const origin = state.jobOrigin || "runs";
    const originMeta = VIEW_META[origin] || VIEW_META.runs;
    const sep = `<i class="crumb-sep" aria-hidden="true">/</i>`;
    const group = `<span class="crumb-group">${esc(originMeta.group)}</span>` +
      `<i class="crumb-sep crumb-sep-group" aria-hidden="true">/</i>`;
    const back = `<button type="button" class="crumb-link" ` +
      `data-action="crumb-job-back" title="${esc(jobBackLabel())}">` +
      `${esc(originMeta.label)}</button>`;
    const job = state.currentJob && state.currentJob.id === state.selectedJobId
      ? state.currentJob : null;
    if (!job) {
      return `${group}${back}${sep}` +
        `<b class="crumb-current" aria-current="page">` +
        `<span class="crumb-leaf">作业详情</span></b>`;
    }
    const title = jobTitle(job);
    const deviceText = jobDeviceName(job);
    const deviceFull = deviceLabel(job.device_id, job.device_name);
    const meta = [];
    if (deviceText) {
      meta.push(`<span class="crumb-job-meta crumb-job-device" ` +
        `title="${esc(deviceFull)}">${esc(deviceText)}</span>`);
    }
    if (job.task_count > 1) {
      meta.push(`<span class="crumb-job-meta">${esc(job.task_count)} 个步骤</span>`);
    }
    if (job.id) {
      meta.push(`<span class="crumb-job-meta crumb-job-id" ` +
        `title="作业编号 ${esc(job.id)}">${esc(job.id.slice(0, 12))}</span>`);
    }
    const metaSep = `<i class="crumb-sep crumb-meta-sep" aria-hidden="true">·</i>`;
    const metaHtml = meta.length ? metaSep + meta.join(metaSep) : "";
    return `${group}${back}${sep}` +
      `<span class="crumb-job" title="${esc(title)}" aria-current="page">` +
      `<b class="crumb-job-title">${esc(title)}</b>` +
      `${metaHtml}${badge(job.status)}</span>`;
  }

  function updateBreadcrumb() {
    const crumb = $("crumb");
    const title = topbarTitle();
    const titleEl = $("topbar-title");
    if (titleEl && titleEl.textContent !== title) titleEl.textContent = title;
    if (document.title !== title + " · coinpilot") document.title = title + " · coinpilot";
    if (!crumb) return;
    const jobDetail = state.view === "runs" && Boolean(state.selectedJobId);
    let key;
    let html;
    if (jobDetail) {
      html = breadcrumbJobHtml();
      key = "job:" + html;
    } else {
      const trail = breadcrumbTrail();
      key = JSON.stringify(trail) + "|" + title;
      html = trail.map((item, index) => {
        const sep = index
          ? `<i class="crumb-sep" aria-hidden="true">/</i>` : "";
        if (item.current) {
          return `${sep}<b class="crumb-current" aria-current="page">` +
            `<span class="crumb-leaf">${esc(item.label)}</span></b>`;
        }
        if (item.action) {
          return `${sep}<button type="button" class="crumb-link" ` +
            `data-action="${esc(item.action)}" ` +
            `title="${esc(item.title || item.label)}">${esc(item.label)}</button>`;
        }
        return `${sep}<span class="crumb-group">${esc(item.label)}</span>`;
      }).join("");
    }
    crumb.classList.toggle("crumb-job-detail", jobDetail);
    if (key === breadcrumbKey) return;
    breadcrumbKey = key;
    crumb.innerHTML = html;
  }

  function updateNav() {
    const active = activeNavView();
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.classList.toggle("active", button.dataset.view === active);
    });
    const moreBtn = $("nav-more-button");
    if (moreBtn) {
      const inside = ["tasks", "pending", "users", "system", "about"].includes(active);
      moreBtn.classList.toggle("active", inside);
    }
    updateBreadcrumb();
  }

  function setView(view, options) {
    const opts = options || {};
    resetOverlays();
    state.view = view;
    state.selectedJobId = null;
    state.jobOrigin = null;
    state.planSheetOpen = false;
    if (view === "plans") {
      state.templateEditor = null;
      state.groupEditor = null;
      state.scheduleEditor = null;
      state.occurrencesScheduleId = null;
      state.scheduleOccurrences = null;
    }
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
      // 进入统计页默认展示当天数据；从历史恢复时保留所选日期。
      if (!opts.keepStatsDay) state.statsDay = null;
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
    } else if (view === "about") {
      renderAbout();
      loadAbout();
    }
    if (!opts.skipHistory) pushRoute({ replace: Boolean(opts.replace) });
  }

  async function poll() {
    if (!state.user || document.hidden || state.polling) return;
    state.polling = true;
    try {
      await refreshJobs();
      if (state.view === "devices") {
        await refreshDevices(
          !state.screenLive && !state.fullscreenPending &&
          !document.fullscreenElement);
      }
      if (state.view === "devices" && state.screenDeviceId &&
          !state.screenLive && !state.screenLoading &&
          Date.now() - state.screenLastFetch >= 2000) {
        await fetchScreenshot(state.screenDeviceId);
      }
      if (state.view === "devices" && state.screenDeviceId &&
          Date.now() - state.deviceStatusAt >= 10000) {
        await refreshDeviceStatus(state.screenDeviceId, false).catch(() => {});
      }
      if (state.view === "runs" && state.selectedJobId) {
        await refreshJobDetail();
        await refreshLogs();
      }
      if (state.view === "users") {
        await refreshUsers();
      }
      if (state.view === "stats") {
        const anyRunning = ((state.statsData && state.statsData.devices) || [])
          .some((device) => device.active_job &&
            device.active_job.status === "running");
        const statsInterval = anyRunning ? 3000 : 10000;
        if (Date.now() - state.statsLastFetch >= statsInterval) {
          await refreshStats();
        }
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

  // ------------------------------------------------------------ 计划步骤与弹窗
  function activeStepContainer() {
    if (state.view === "tasks") {
      return { kind: "basket", basket: state.taskBasket, steps: state.taskBasket.steps };
    }
    if (state.templateEditor) {
      return { kind: "editor", editor: state.templateEditor, steps: state.templateEditor.steps };
    }
    return null;
  }

  function rerenderActivePlan() {
    if (state.view === "tasks") renderTasks();
    else renderPlansContent();
  }

  async function handlePlanStepAction(action, target) {
    const container = activeStepContainer();
    if (!container) return;
    const steps = container.steps;
    const row = target.closest("[data-step-uid]");
    const uid = row ? row.dataset.stepUid : "";
    const index = steps.findIndex((step) => step.uid === uid);
    const collected = container.kind === "editor"
      ? collectTemplateEditorFromDom() : collectTaskCenterPanel();
    if (!collected.ok) return;
    if (action === "plan-step-select") {
      if (index < 0) return;
      if (container.kind === "editor") {
        container.editor.selectedUid = uid;
        container.editor.paramView = defaultParamView(steps[index]);
        container.editor.error = "";
        if (window.matchMedia && window.matchMedia("(max-width: 720px)").matches) {
          const wasOpen = state.planSheetOpen;
          state.planSheetOpen = true;
          if (!wasOpen) overlayPush("planSheet");
        }
        renderPlansContent();
      } else {
        const basket = container.basket;
        const step = steps[index];
        basket.selectedUid = uid;
        basket.editingUid = uid;
        state.taskCenterSelected = step.taskKey;
        state.taskCenterParams = JSON.parse(JSON.stringify(step.params || {}));
        state.taskCenterView = defaultParamView(step);
        // 从计划篮回填的参数在右侧面板编辑，左侧对应的 APP 组要展开，
        // 否则用户看不到当前选中的是哪一项。
        const found = taskByKey(step.taskKey);
        if (found) state.taskGroupOpen[found.app.key] = true;
        renderTasks().then(() => {
          const panel = $("task-center-params");
          if (panel && typeof panel.scrollIntoView === "function" &&
              window.matchMedia &&
              window.matchMedia("(max-width: 1100px)").matches) {
            const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            panel.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
          }
        });
      }
      return;
    }
    if (action === "plan-step-move") {
      const dir = Number(target.dataset.dir);
      const next = index + dir;
      if (index < 0 || next < 0 || next >= steps.length) return;
      const moved = steps.splice(index, 1)[0];
      steps.splice(next, 0, moved);
      rerenderActivePlan();
      return;
    }
    if (action === "plan-step-toggle") {
      if (index < 0) return;
      steps[index].enabled = steps[index].enabled === false;
      rerenderActivePlan();
      return;
    }
    if (action === "plan-step-duplicate") {
      if (index < 0) return;
      const source = steps[index];
      const copy = {
        uid: nextUid(), id: nextStepId(), taskKey: source.taskKey,
        enabled: source.enabled !== false,
        params: JSON.parse(JSON.stringify(source.params || {})),
      };
      steps.splice(index + 1, 0, copy);
      if (container.kind === "editor") {
        container.editor.selectedUid = copy.uid;
        container.editor.paramView = defaultParamView(copy);
      } else {
        container.basket.selectedUid = copy.uid;
      }
      rerenderActivePlan();
      return;
    }
    if (action === "plan-step-remove") {
      if (index < 0) return;
      if (container.kind === "editor" && steps.length <= 1) {
        toast("至少保留一个步骤");
        return;
      }
      steps.splice(index, 1);
      if (container.kind === "editor") {
        const editor = container.editor;
        if (!steps.some((step) => step.uid === editor.selectedUid)) {
          const fallback = steps[Math.min(index, steps.length - 1)];
          editor.selectedUid = fallback ? fallback.uid : "";
          editor.paramView = defaultParamView(fallback);
        }
      } else {
        const basket = container.basket;
        if (basket.editingUid === uid) {
          basket.editingUid = "";
          basket.selectedUid = "";
        } else if (!steps.some((step) => step.uid === basket.selectedUid)) {
          basket.selectedUid = "";
        }
      }
      rerenderActivePlan();
      return;
    }
    if (action === "param-view") {
      const view = target.dataset.view === "all" ? "all" : "modified";
      if (container.kind === "editor") container.editor.paramView = view;
      else state.taskCenterView = view;
      rerenderActivePlan();
      return;
    }
    if (action === "param-reset") {
      const paramName = target.dataset.param;
      if (container.kind === "editor") {
        const step = selectedEditorStep(container.editor);
        if (step) delete step.params[paramName];
      } else {
        delete state.taskCenterParams[paramName];
      }
      rerenderActivePlan();
      return;
    }
    if (action === "param-reset-step") {
      if (container.kind === "editor") {
        const step = selectedEditorStep(container.editor);
        if (!step) return;
        if (!Object.keys(step.params || {}).length) {
          toast("该步骤参数已是默认值");
          return;
        }
        const confirmed = await confirmDialog({
          title: "恢复本步骤默认",
          message: "清空该步骤的全部参数设置，恢复为任务默认值？",
          confirmLabel: "恢复默认",
        });
        if (!confirmed) return;
        step.params = {};
        container.editor.paramView = "all";
      } else {
        if (!Object.keys(state.taskCenterParams || {}).length) {
          toast("参数已是默认值");
          return;
        }
        state.taskCenterParams = {};
        state.taskCenterView = "all";
      }
      rerenderActivePlan();
      return;
    }
  }

  function reorderStepsByDrag(fromUid, toUid, after) {
    if (!fromUid || !toUid || fromUid === toUid) {
      rerenderActivePlan();
      return;
    }
    const container = activeStepContainer();
    if (!container) return;
    const collected = container.kind === "editor"
      ? collectTemplateEditorFromDom() : collectTaskCenterPanel();
    if (!collected.ok) return;
    const steps = container.steps;
    const fromIndex = steps.findIndex((step) => step.uid === fromUid);
    const toIndex = steps.findIndex((step) => step.uid === toUid);
    if (fromIndex < 0 || toIndex < 0) { rerenderActivePlan(); return; }
    const moved = steps.splice(fromIndex, 1)[0];
    let insertIndex = steps.findIndex((step) => step.uid === toUid);
    if (insertIndex < 0) insertIndex = steps.length;
    else if (after) insertIndex += 1;
    steps.splice(insertIndex, 0, moved);
    rerenderActivePlan();
  }

  async function apiText(path) {
    let response;
    try {
      response = await fetch(path, { credentials: "same-origin" });
    } catch (e) {
      setOnline(false);
      const err = new Error("无法连接服务器");
      err.network = true;
      throw err;
    }
    setOnline(true);
    if (!response.ok) {
      let data = null;
      try { data = await response.json(); } catch (e) { data = null; }
      const message = data && data.error && data.error.message
        ? data.error.message : ("请求失败 (" + response.status + ")");
      const err = new Error(message);
      err.status = response.status;
      err.code = data && data.error ? data.error.code : "";
      if (response.status === 401) showLogin();
      throw err;
    }
    return response.text();
  }

  function stepPickerHtml() {
    const picker = state.stepPicker;
    const P = window.CoinpilotPlan;
    let rows = "";
    catalogTasks().forEach((item) => {
      const est = P.estimateOf(item.task);
      const meta = (item.task.description || "").slice(0, 48);
      const search = (item.app.label + " " + item.task.label + " " +
        item.task.key).toLowerCase();
      rows += `<button type="button" class="plan-picker-item" data-action="step-pick" data-task-key="${esc(item.key)}" data-picker-text="${esc(search)}">
        <span class="picker-main"><b>${esc(item.task.label)}</b><span class="picker-meta">${esc(item.app.label)} · ${esc(meta)}</span></span>
        <span class="picker-side">${esc(est ? P.formatMinutes(est[0]) + "~" + P.formatMinutes(est[1]) : "耗时未知")}</span>
      </button>`;
    });
    return `
      <div class="modal-backdrop open" data-dialog="step-picker">
        <div class="modal-card plan-dialog" role="dialog" aria-label="添加步骤">
          <div class="plan-dialog-head">
            <div class="modal-title">添加步骤</div>
            <button type="button" class="icon-button" data-action="step-picker-close" aria-label="关闭">✕</button>
          </div>
          <input id="step-picker-search" class="plan-picker-search" type="search" placeholder="搜索任务名称" value="${esc(picker.query || "")}" autocomplete="off">
          <div class="plan-picker-list">${rows}</div>
        </div>
      </div>`;
  }

  function importConflictHtml(dlg) {
    const wanted = String(dlg.name || (dlg.preview && dlg.preview.name) || "").trim();
    if (!wanted) return "";
    const existing = state.templates.find((item) => item.name === wanted);
    if (!existing) return "";
    const copyName = nextCopyName(wanted);
    return `<div class="plan-notice">已存在同名模板「${esc(existing.name)}」。请选择处理方式：</div>
      <label class="plan-radio"><input type="radio" name="import-conflict" value="copy" ${dlg.overwrite ? "" : "checked"}> 另存为副本「${esc(copyName)}」</label>
      <label class="plan-radio"><input type="radio" name="import-conflict" value="overwrite" ${dlg.overwrite ? "checked" : ""}> 覆盖现有模板「${esc(existing.name)}」（修订 ${esc(existing.revision)} → ${esc(Number(existing.revision) + 1)}）</label>`;
  }

  function importDialogHtml() {
    const dlg = state.importDialog;
    const preview = dlg.preview;
    let previewHtml = "";
    if (preview) {
      previewHtml = `<div class="plan-preview-box">
        <div class="plan-kv"><span class="k">名称</span><input id="import-name" type="text" value="${esc(dlg.name || preview.name)}" maxlength="100" aria-label="导入后的模板名称"></div>
        <div class="plan-kv"><span class="k">内容</span><span>${esc(preview.stepCount)} 个步骤 · ${esc(preview.rounds)} 轮${preview.summary ? " · " + esc(preview.summary) : ""}</span></div>
        ${preview.steps ? `<div class="plan-kv"><span class="k">步骤</span><span>${esc(preview.steps)}</span></div>` : ""}
        <div id="import-conflict">${importConflictHtml(dlg)}</div>
      </div>`;
    }
    return `
      <div class="modal-backdrop open" data-dialog="import">
        <form class="modal-card plan-dialog-wide" id="import-form" novalidate>
          <div class="plan-dialog-head">
            <div><div class="modal-title">导入模板</div><div class="plan-dialog-sub">支持 .toml / .json，格式与命令行配置一致</div></div>
            <button type="button" class="icon-button" data-action="dialog-close" aria-label="关闭">✕</button>
          </div>
          <div class="plan-dropzone">
            <label for="import-file"><b>选择 .toml / .json 文件</b>或把配置文件内容粘贴到下面</label>
            <input id="import-file" type="file" accept=".toml,.json,text/plain,application/json">
          </div>
          <textarea id="import-content" class="plan-textarea" rows="6" spellcheck="false" placeholder="粘贴命令行配置内容，例如 configs/daily.toml">${esc(dlg.content)}</textarea>
          <p class="error" id="import-error" role="alert">${esc(dlg.error || "")}</p>
          ${previewHtml}
          <div class="modal-actions">
            <span class="muted small">校验通过后才写入</span>
            <span class="spacer"></span>
            <button type="button" class="small" data-action="dialog-close">取消</button>
            ${preview
              ? `<button type="submit" class="primary small" ${dlg.busy ? "disabled" : ""}>导入模板</button>`
              : `<button type="button" class="small" data-action="import-parse" ${dlg.busy ? "disabled" : ""}>解析并预览</button>`}
          </div>
        </form>
      </div>`;
  }

  function exportDialogHtml() {
    const dlg = state.exportDialog;
    let body = "";
    if (dlg.loading) body = '<div class="plan-empty-more">正在生成配置…</div>';
    else if (dlg.error) body = `<p class="error">${esc(dlg.error)}</p>`;
    else body = `<pre class="plan-code">${esc(dlg.content)}</pre>`;
    const filename = (dlg.name || "template") + "." + dlg.format;
    return `
      <div class="modal-backdrop open" data-dialog="export">
        <div class="modal-card plan-dialog-wide" role="dialog" aria-label="导出模板">
          <div class="plan-dialog-head">
            <div><div class="modal-title">导出模板「${esc(dlg.name)}」</div><div class="plan-dialog-sub">与命令行配置文件格式一致，可直接 python main.py --config 执行</div></div>
            <button type="button" class="icon-button" data-action="dialog-close" aria-label="关闭">✕</button>
          </div>
          <div class="plan-seg plan-seg-left">
            <button type="button" class="${dlg.format === "toml" ? "active" : ""}" data-action="export-format" data-format="toml">TOML（命令行兼容）</button>
            <button type="button" class="${dlg.format === "json" ? "active" : ""}" data-action="export-format" data-format="json">JSON</button>
          </div>
          ${body}
          <div class="modal-actions">
            <button type="button" class="small" data-action="export-copy" ${dlg.content ? "" : "disabled"}>复制内容</button>
            <span class="spacer"></span>
            <button type="button" class="small" data-action="dialog-close">关闭</button>
            <a class="small button-link" href="/api/templates/${encodeURIComponent(dlg.templateId)}/export?format=${dlg.format}" download="${esc(filename)}">下载 ${esc(filename)}</a>
          </div>
        </div>
      </div>`;
  }

  function resubmitDialogHtml() {
    const r = state.resubmit;
    const P = window.CoinpilotPlan;
    const found = taskByKey(r.app + "|" + r.task);
    if (!found) return "";
    const device = state.devices.find((item) => item.id === r.deviceId);
    const deviceName = device ? (device.name || device.id) : r.deviceId;
    const outcome = r.record
      ? (STATS_OUTCOME_LABELS[r.record.outcome] || r.record.outcome) : "";
    const recordLine = r.record
      ? ` · 上次 ${esc(statsClock(r.record.started_at))} ${esc(outcome)}` : "";
    const reason = r.record && (r.record.reason || r.record.error)
      ? `<div class="muted small">${esc(r.record.reason || r.record.error)}</div>` : "";
    const deviceOptions = state.devices.map((item) =>
      `<option value="${esc(item.id)}" ${item.id === r.deviceId ? "selected" : ""}>${esc(item.name || item.id)}${item.connection_status === "online" ? "" : "（离线）"}</option>`).join("");
    return `
      <div class="modal-backdrop open" data-dialog="resubmit">
        <form class="modal-card plan-dialog" id="resubmit-form" novalidate>
          <div class="plan-dialog-head">
            <div>
              <div class="modal-title">重新提交 · ${esc(found.task.label)}</div>
              <div class="plan-dialog-sub">${esc(deviceName)} · ${esc(found.app.label)}${recordLine}</div>
            </div>
            <button type="button" class="icon-button" data-action="dialog-close" aria-label="关闭">✕</button>
          </div>
          ${reason}
          <div class="plan-notice blue">参数来自上次运行的作业快照；随机表达式会在提交时抽样一次，并写入本次作业。</div>
          ${P.renderParamPanel({
            task: found.task, taskKey: found.key, params: r.params,
            view: r.view, prefix: "resubmit", advOpen: false,
          })}
          <div class="plan-extra-grid">
            <label class="field">目标设备<select id="resubmit-device">${deviceOptions}</select></label>
            <label class="field">优先级<input id="resubmit-priority" type="text" inputmode="numeric" value="${esc(r.priority)}"></label>
          </div>
          <p class="error" id="resubmit-error" role="alert">${esc(r.error || "")}</p>
          <div class="modal-actions">
            <button type="button" class="small" data-action="resubmit-defaults">使用默认参数</button>
            <span class="spacer"></span>
            <button type="button" class="small" data-action="dialog-close">取消</button>
            <button type="submit" class="primary small" ${r.busy ? "disabled" : ""}>提交到队列</button>
          </div>
        </form>
      </div>`;
  }

  function directSubmitDialogHtml() {
    const d = state.directSubmit;
    const P = window.CoinpilotPlan;
    const found = taskByKey(d.taskKey);
    if (!found) return "";
    const est = P.estimateOf(found.task);
    const estText = est
      ? "预计 " + P.formatMinutes(est[0]) + "~" + P.formatMinutes(est[1])
      : "预计耗时未知";
    const specs = found.task.params || [];
    const modified = specs.filter(
      (spec) => Object.prototype.hasOwnProperty.call(d.params || {}, spec.name));
    const paramsHtml = modified.map((spec) => `
          <div class="plan-kv"><span class="k">${esc(P.paramLabel(spec))}</span><span>${esc(P.displayValue(d.params[spec.name]))}</span></div>`).join("");
    const targetOptions = taskTargetOptions(d.target);
    return `
      <div class="modal-backdrop open" data-dialog="direct-submit">
        <form class="modal-card plan-dialog" id="direct-submit-form" novalidate>
          <div class="plan-dialog-head">
            <div>
              <div class="modal-title">直接提交 · ${esc(found.task.label)}</div>
              <div class="plan-dialog-sub">${esc(found.app.label)} · ${esc(found.task.key)} · ${esc(estText)}</div>
            </div>
            <button type="button" class="icon-button" data-action="dialog-close" aria-label="关闭">✕</button>
          </div>
          ${found.task.description ? `<div class="muted small">${esc(found.task.description)}</div>` : ""}
          <div class="plan-preview-box">
            <div class="plan-kv"><span class="k">任务</span><span>${esc(found.app.label)} · ${esc(found.task.label)}（${esc(found.task.key)}）</span></div>
            <div class="plan-kv"><span class="k">参数</span><span>${modified.length ? "已修改 " + modified.length + " 项" : "全部使用默认参数"}</span></div>
            ${paramsHtml}
          </div>
          <div class="plan-notice blue">将创建一个单步手动作业（1 轮、无间隔），提交后立即进入队列。</div>
          <div class="plan-extra-grid">
            <label class="field">目标设备<select id="direct-submit-target">${targetOptions || '<option value="">暂无设备</option>'}</select></label>
            <label class="field">优先级<input id="direct-submit-priority" type="text" inputmode="numeric" value="${esc(d.priority)}"></label>
          </div>
          <p class="error" id="direct-submit-error" role="alert">${esc(d.error || "")}</p>
          <div class="modal-actions">
            <span class="spacer"></span>
            <button type="button" class="small" data-action="dialog-close">取消</button>
            <button type="submit" class="primary small" ${d.busy ? "disabled" : ""}>提交到队列</button>
          </div>
        </form>
      </div>`;
  }

  function renderDialog() {
    const root = $("dialog-root");
    if (!root) return;
    let html = "";
    if (state.stepPicker) html += stepPickerHtml();
    if (state.importDialog) html += importDialogHtml();
    if (state.exportDialog) html += exportDialogHtml();
    if (state.resubmit) html += resubmitDialogHtml();
    if (state.directSubmit) html += directSubmitDialogHtml();
    const wasOpen = root.dataset.open === "1";
    const isOpen = Boolean(html);
    root.innerHTML = html;
    root.dataset.open = isOpen ? "1" : "0";
    if (isOpen && !wasOpen) overlayPush("dialog");
    else if (!isOpen && wasOpen) overlayClosed("dialog");
  }

  function closeDialogs() {
    state.stepPicker = null;
    state.importDialog = null;
    state.exportDialog = null;
    state.resubmit = null;
    state.directSubmit = null;
    renderDialog();
  }

  function nextCopyName(name) {
    const base = name + " 副本";
    const names = new Set(state.templates.map((item) => item.name));
    if (!names.has(base)) return base;
    let index = 2;
    while (names.has(base + " " + index)) index += 1;
    return base + " " + index;
  }

  async function loadExportContent(templateId, format) {
    try {
      const content = await apiText("/api/templates/" +
        encodeURIComponent(templateId) + "/export?format=" + format);
      if (state.exportDialog && state.exportDialog.templateId === templateId &&
          state.exportDialog.format === format) {
        state.exportDialog.content = content;
        state.exportDialog.loading = false;
        renderDialog();
      }
    } catch (e) {
      if (state.exportDialog && state.exportDialog.templateId === templateId) {
        state.exportDialog.loading = false;
        state.exportDialog.error = e.message;
        renderDialog();
      }
    }
  }

  async function parseImportDialog() {
    const dlg = state.importDialog;
    if (!dlg) return;
    const contentEl = $("import-content");
    if (contentEl) dlg.content = contentEl.value;
    dlg.error = "";
    if (!dlg.content || !dlg.content.trim()) {
      dlg.error = "请粘贴或选择配置文件内容";
      renderDialog();
      return;
    }
    dlg.busy = true;
    renderDialog();
    try {
      const data = await api("/api/templates/import", {
        method: "POST",
        body: { content: dlg.content, format: dlg.format || "auto", dry_run: true },
      });
      const preview = data.preview || {};
      const plan = preview.plan || {};
      const tasks = Array.isArray(plan.tasks) ? plan.tasks : [];
      const labels = tasks.map((item) => {
        const found = taskByKey((item.app || plan.default_app || "") + "|" + item.task);
        return found ? found.task.label : String(item.task || "");
      }).filter(Boolean);
      const name = preview.name || plan.name || "导入模板";
      const existing = state.templates.find((item) => item.name === name);
      dlg.preview = {
        name,
        stepCount: tasks.length,
        rounds: plan.rounds === undefined ? 1 : plan.rounds,
        summary: plan.state_key ? "state_key " + plan.state_key : "",
        steps: labels.length <= 4 ? labels.join(" → ")
          : labels.slice(0, 4).join(" → ") + " 等 " + labels.length + " 步",
      };
      dlg.parsedContent = dlg.content;
      dlg.name = name;
      dlg.conflictName = existing ? existing.name : "";
      dlg.overwrite = false;
      dlg.copyName = existing ? nextCopyName(name) : name;
      dlg.busy = false;
      renderDialog();
    } catch (e) {
      dlg.busy = false;
      dlg.preview = null;
      dlg.conflictName = "";
      dlg.error = e.message;
      renderDialog();
    }
  }

  async function commitImportDialog() {
    const dlg = state.importDialog;
    if (!dlg) return;
    const contentEl = $("import-content");
    if (contentEl) dlg.content = contentEl.value;
    if (!dlg.preview || dlg.parsedContent !== dlg.content) {
      await parseImportDialog();
      return;
    }
    dlg.error = "";
    const nameEl = $("import-name");
    if (nameEl) dlg.name = nameEl.value;
    const wanted = String(dlg.name || dlg.preview.name || "").trim();
    if (!wanted) {
      dlg.error = "模板名称不能为空";
      renderDialog();
      return;
    }
    dlg.busy = true;
    renderDialog();
    const body = { content: dlg.content, format: dlg.format || "auto" };
    const existing = state.templates.find((item) => item.name === wanted);
    if (existing) {
      if (dlg.overwrite) {
        body.overwrite = true;
        body.template_id = existing.id;
        body.name = wanted;
      } else {
        body.name = nextCopyName(wanted);
      }
    } else {
      body.name = wanted;
    }
    try {
      const data = await api("/api/templates/import", { method: "POST", body });
      dlg.busy = false;
      toast(`已导入模板「${data.template.name}」`);
      state.importDialog = null;
      renderDialog();
      state.templateEditor = null;
      state.planSheetOpen = false;
      await loadPlanData();
      if (state.view === "plans") renderPlansContent();
      else if (state.view === "tasks") renderTasks();
    } catch (e) {
      dlg.busy = false;
      dlg.error = e.message;
      renderDialog();
    }
  }

  function resubmitCollect() {
    const r = state.resubmit;
    const P = window.CoinpilotPlan;
    const found = taskByKey(r.app + "|" + r.task);
    const panel = document.querySelector("#resubmit-form [data-param-panel]");
    const collected = P.collectParams(panel, found.task);
    if (collected.firstError) {
      showParamErrors(panel, collected.errors);
      return { ok: false, errors: collected.errors };
    }
    r.params = collected.params;
    const deviceEl = $("resubmit-device");
    if (deviceEl) r.deviceId = deviceEl.value;
    const priorityEl = $("resubmit-priority");
    if (priorityEl) r.priority = priorityEl.value;
    return { ok: true, params: collected.params };
  }

  function setResubmitError(message) {
    if (!state.resubmit) return;
    state.resubmit.error = message;
    const el = $("resubmit-error");
    if (el) el.textContent = message;
  }

  async function submitResubmit() {
    const r = state.resubmit;
    if (!r) return;
    const collected = resubmitCollect();
    if (!collected.ok) {
      setResubmitError("有参数填写不正确，请先修正标红的字段");
      return;
    }
    const priorityText = String(r.priority || "0").trim();
    const priority = priorityText === "" ? 0 : Number(priorityText);
    if (!Number.isInteger(priority)) {
      setResubmitError("优先级必须是整数");
      return;
    }
    if (!r.deviceId) {
      setResubmitError("请选择目标设备");
      return;
    }
    if (!r.key) r.key = newKey();
    r.busy = true;
    r.error = "";
    renderDialog();
    try {
      await api("/api/jobs", {
        method: "POST",
        idempotencyKey: r.key,
        body: {
          device_id: r.deviceId,
          priority,
          tasks: [{ app: r.app, task: r.task, params: collected.params }],
        },
      });
      toast("已提交到队列");
      state.resubmit = null;
      renderDialog();
      refreshJobs().catch(() => {});
    } catch (e) {
      r.busy = false;
      r.error = e.message;
      if (e.status) r.key = newKey();
      renderDialog();
    }
  }

  function setDirectSubmitError(message) {
    if (!state.directSubmit) return;
    state.directSubmit.error = message;
    const el = $("direct-submit-error");
    if (el) el.textContent = message;
  }

  async function submitDirectSubmit() {
    const d = state.directSubmit;
    if (!d) return;
    const targetEl = $("direct-submit-target");
    if (targetEl) d.target = targetEl.value;
    const priorityEl = $("direct-submit-priority");
    if (priorityEl) d.priority = priorityEl.value;
    const priorityText = String(d.priority || "0").trim();
    const priority = priorityText === "" ? 0 : Number(priorityText);
    if (!Number.isInteger(priority)) {
      setDirectSubmitError("优先级必须是整数");
      return;
    }
    if (!d.target) {
      setDirectSubmitError("请选择目标设备");
      return;
    }
    if (!d.key) d.key = newKey();
    d.busy = true;
    d.error = "";
    renderDialog();
    try {
      const data = await api("/api/jobs", {
        method: "POST",
        idempotencyKey: d.key,
        body: Object.assign(targetBodyFromValue(d.target),
          { plan: d.plan, priority }),
      });
      // 直接提交的目标同步回计划篮，下次打开页面目标保持一致。
      state.taskBasket.target = d.target;
      state.directSubmit = null;
      renderDialog();
      if (data.job) {
        toast("已提交到队列");
        openJob(data.job.id);
      } else {
        toast(`已生成 ${(data.jobs || []).length} 个作业`);
        state.view = "runs";
        state.selectedJobId = null;
        updateNav();
        await refreshJobs();
        renderRuns();
      }
    } catch (e) {
      d.busy = false;
      d.error = e.message;
      if (e.status) d.key = newKey();
      renderDialog();
    }
  }

  async function handleDialogClick(event) {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "dialog-close" || action === "step-picker-close") {
      closeDialogs();
      return;
    }
    if (action === "param-mode") {
      window.CoinpilotPlan.setStructuredMode(target);
      return;
    }
    if (action === "step-pick") {
      const editor = state.templateEditor;
      if (!editor) return;
      const found = taskByKey(target.dataset.taskKey);
      if (!found) return;
      const step = {
        uid: nextUid(), id: nextStepId(), taskKey: found.key,
        enabled: true, params: {},
      };
      const selectedIndex = editor.steps.findIndex(
        (item) => item.uid === editor.selectedUid);
      if (selectedIndex >= 0) editor.steps.splice(selectedIndex + 1, 0, step);
      else editor.steps.push(step);
      editor.selectedUid = step.uid;
      editor.paramView = "all";
      state.stepPicker = null;
      renderDialog();
      renderPlansContent();
      return;
    }
    if (action === "param-view" && state.resubmit) {
      const collected = resubmitCollect();
      if (!collected.ok) { setResubmitError("有参数填写不正确，请先修正标红的字段"); return; }
      state.resubmit.view = target.dataset.view === "all" ? "all" : "modified";
      state.resubmit.error = "";
      renderDialog();
      return;
    }
    if (action === "param-reset" && state.resubmit) {
      const collected = resubmitCollect();
      if (!collected.ok) { setResubmitError("有参数填写不正确，请先修正标红的字段"); return; }
      delete state.resubmit.params[target.dataset.param];
      state.resubmit.error = "";
      renderDialog();
      return;
    }
    if (action === "param-reset-step" && state.resubmit) {
      const collected = resubmitCollect();
      if (!collected.ok) { setResubmitError("有参数填写不正确，请先修正标红的字段"); return; }
      if (!Object.keys(state.resubmit.params || {}).length) {
        toast("参数已是默认值");
        return;
      }
      state.resubmit.params = {};
      state.resubmit.view = "all";
      state.resubmit.error = "";
      renderDialog();
      return;
    }
    if (action === "resubmit-defaults" && state.resubmit) {
      state.resubmit.params = {};
      state.resubmit.view = "all";
      state.resubmit.error = "";
      renderDialog();
      return;
    }
    if (action === "import-parse") {
      await parseImportDialog();
      return;
    }
    if (action === "export-format") {
      const dlg = state.exportDialog;
      if (!dlg) return;
      const format = target.dataset.format === "json" ? "json" : "toml";
      if (dlg.format === format) return;
      dlg.format = format;
      dlg.content = "";
      dlg.loading = true;
      dlg.error = "";
      renderDialog();
      await loadExportContent(dlg.templateId, format);
      return;
    }
    if (action === "export-copy") {
      const dlg = state.exportDialog;
      if (!dlg || !dlg.content) return;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(dlg.content);
          toast("已复制到剪贴板");
        } else {
          toast("当前浏览器不支持剪贴板");
        }
      } catch (e) {
        toast("复制失败：" + e.message);
      }
      return;
    }
  }

  function handleDialogInput(event) {
    const target = event.target;
    if (target.closest && target.closest("[data-value-editor]")) {
      window.CoinpilotPlan.syncStructured(target);
      return;
    }
    if (target.dataset && target.dataset.planParam) {
      window.CoinpilotPlan.refreshField(target);
      return;
    }
    if (target.id === "step-picker-search") {
      const query = target.value.trim().toLowerCase();
      const root = target.closest("[data-dialog]");
      if (!root) return;
      root.querySelectorAll(".plan-picker-item").forEach((item) => {
        const text = item.dataset.pickerText || "";
        item.classList.toggle("hidden", Boolean(query) && text.indexOf(query) < 0);
      });
      return;
    }
    if (target.id === "import-content" && state.importDialog) {
      state.importDialog.content = target.value;
    }
    if (target.id === "import-name" && state.importDialog) {
      state.importDialog.name = target.value;
      // 只更新同名冲突提示，不重建表单，避免输入框失焦。
      const box = $("import-conflict");
      if (box) box.innerHTML = importConflictHtml(state.importDialog);
    }
  }

  function handleDialogChange(event) {
    const target = event.target;
    if (target.id === "import-file" && state.importDialog) {
      const file = target.files && target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        if (!state.importDialog) return;
        state.importDialog.content = String(reader.result || "");
        state.importDialog.filename = file.name || "";
        state.importDialog.error = "";
        state.importDialog.preview = null;
        state.importDialog.conflictName = "";
        renderDialog();
        parseImportDialog();
      };
      reader.readAsText(file);
      return;
    }
    if (target.name === "import-conflict" && state.importDialog) {
      state.importDialog.overwrite = target.value === "overwrite";
      renderDialog();
    }
    if (state.directSubmit) {
      if (target.id === "direct-submit-target") {
        state.directSubmit.target = target.value;
      } else if (target.id === "direct-submit-priority") {
        state.directSubmit.priority = target.value;
      }
    }
  }

  async function handleDialogSubmit(event) {
    const form = event.target;
    event.preventDefault();
    if (form.id === "resubmit-form") {
      await submitResubmit();
      return;
    }
    if (form.id === "direct-submit-form") {
      await submitDirectSubmit();
      return;
    }
    if (form.id === "import-form") {
      await commitImportDialog();
    }
  }

  function bindEvents() {
    $("login-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const errorEl = $("login-error");
      errorEl.textContent = "";
      if (!validateForm(event.target)) return;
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
    $("logout-button").addEventListener("click", doLogout);
    const moreLogout = $("more-logout");
    if (moreLogout) moreLogout.addEventListener("click", doLogout);
    const moreButton = $("nav-more-button");
    if (moreButton) {
      moreButton.addEventListener("click", () => {
        if (state.moreSheetOpen) closeMoreSheet();
        else openMoreSheet();
      });
    }
    const moreSheet = $("more-sheet");
    if (moreSheet) {
      moreSheet.addEventListener("mousedown", (event) => {
        if (event.target === moreSheet) closeMoreSheet();
      });
    }
    const topbarRefresh = $("topbar-refresh");
    if (topbarRefresh) topbarRefresh.addEventListener("click", refreshCurrentView);
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        const view = button.dataset.view;
        if (button.closest("#more-sheet")) {
          closeMoreSheetDirect();
          const idx = overlayStack.lastIndexOf("more");
          if (idx >= 0) overlayStack.splice(idx, 1);
          setView(view);
          return;
        }
        if (button.classList.contains("active") && !state.selectedJobId &&
            !state.templateEditor && !state.groupEditor && !state.scheduleEditor) {
          return;
        }
        setView(view);
      });
    });
    const crumb = $("crumb");
    if (crumb) {
      crumb.addEventListener("click", (event) => {
        const button = event.target.closest("[data-action]");
        if (!button) return;
        if (button.dataset.action === "crumb-job-back") goBackToJobOrigin();
        else if (button.dataset.action === "plans-root") goPlansRoot();
      });
    }
    window.addEventListener("popstate", onPopState);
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
    // 附件预览弹窗：图片左右切换，文本按需拉取，Esc 关闭。
    const attachmentModal = $("attachment-modal");
    if (attachmentModal) {
      const closeBtn = $("attachment-modal-close");
      if (closeBtn) closeBtn.addEventListener("click", closeAttachmentPreview);
      attachmentModal.addEventListener("mousedown", (event) => {
        if (event.target === attachmentModal) closeAttachmentPreview();
      });
      const prevBtn = $("attachment-modal-prev");
      const nextBtn = $("attachment-modal-next");
      if (prevBtn) prevBtn.addEventListener("click", () => stepAttachmentPreview(-1));
      if (nextBtn) nextBtn.addEventListener("click", () => stepAttachmentPreview(1));
      document.addEventListener("keydown", (event) => {
        if (!attachmentPreview) return;
        if (event.key === "Escape") {
          event.preventDefault();
          closeAttachmentPreview();
        } else if (event.key === "ArrowLeft") {
          event.preventDefault();
          stepAttachmentPreview(-1);
        } else if (event.key === "ArrowRight") {
          event.preventDefault();
          stepAttachmentPreview(1);
        }
      });
    }
    // 点菜单外部时收起行尾菜单
    document.addEventListener("click", (event) => {
      document.querySelectorAll("details.menu[open]").forEach((menu) => {
        if (!menu.contains(event.target)) menu.open = false;
      });
    });
    document.addEventListener("input", (event) => refreshFieldError(event.target));
    document.addEventListener("change", (event) => refreshFieldError(event.target));
    const main = $("main");
    main.addEventListener("click", handleMainClick);
    main.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const row = event.target.closest(".row.row-clickable[data-action]");
      if (!row || event.target !== row) return;
      event.preventDefault();
      row.click();
    });
    main.addEventListener("change", handleMainChange);
    main.addEventListener("input", (event) => {
      if (event.target.id === "resolve-note") state.resolveNote = event.target.value;
      if (event.target.id === "log-query") {
        state.logQuery = event.target.value;
        renderLogs(false);
        return;
      }
      if (event.target.dataset && event.target.dataset.schedUid) {
        applyScheduleEntryInput(event.target);
        return;
      }
      if (event.target.closest && event.target.closest("[data-device-targets]")) {
        window.CoinpilotPlan.syncDeviceTargets(event.target);
        return;
      }
      if (event.target.closest && event.target.closest("[data-value-editor]")) {
        window.CoinpilotPlan.syncStructured(event.target);
        return;
      }
      if (event.target.dataset && event.target.dataset.planParam) {
        window.CoinpilotPlan.refreshField(event.target);
      }
      syncDeviceEditors(event.target);
    });
    main.addEventListener("change", (event) => {
      if (event.target.dataset && event.target.dataset.schedUid) {
        applyScheduleEntryInput(event.target);
        return;
      }
      syncDeviceEditors(event.target);
    });
    main.addEventListener("submit", handleMainSubmit);
    main.addEventListener("dragstart", (event) => {
      const row = event.target.closest && event.target.closest("[data-step-uid]");
      if (!row) return;
      state.dragStepUid = row.dataset.stepUid;
      row.classList.add("dragging");
      try {
        event.dataTransfer.setData("text/plain", row.dataset.stepUid);
        event.dataTransfer.effectAllowed = "move";
      } catch (e) {}
    });
    main.addEventListener("dragover", (event) => {
      if (!state.dragStepUid) return;
      const row = event.target.closest && event.target.closest("[data-step-uid]");
      if (!row) return;
      event.preventDefault();
      main.querySelectorAll(".drop-before,.drop-after").forEach((el) => {
        el.classList.remove("drop-before", "drop-after");
      });
      const rect = row.getBoundingClientRect();
      row.classList.add(event.clientY > rect.top + rect.height / 2
        ? "drop-after" : "drop-before");
    });
    main.addEventListener("drop", (event) => {
      if (!state.dragStepUid) return;
      const row = event.target.closest && event.target.closest("[data-step-uid]");
      if (!row) return;
      event.preventDefault();
      const fromUid = state.dragStepUid;
      const toUid = row.dataset.stepUid;
      const after = row.classList.contains("drop-after");
      state.dragStepUid = null;
      reorderStepsByDrag(fromUid, toUid, after);
    });
    main.addEventListener("dragend", () => {
      state.dragStepUid = null;
      main.querySelectorAll(".dragging,.drop-before,.drop-after").forEach((el) => {
        el.classList.remove("dragging", "drop-before", "drop-after");
      });
    });
    const dialogRoot = $("dialog-root");
    if (dialogRoot) {
      dialogRoot.addEventListener("click", handleDialogClick);
      dialogRoot.addEventListener("input", handleDialogInput);
      dialogRoot.addEventListener("change", handleDialogChange);
      dialogRoot.addEventListener("submit", handleDialogSubmit);
    }
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      if (state.stepPicker || state.importDialog || state.exportDialog ||
          state.resubmit || state.directSubmit) {
        event.preventDefault();
        closeDialogs();
      }
    });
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
          state.taskCenterSelected = saved.selectedTaskKey;
        }
        if (typeof saved.prefDevice === "string") {
          state.prefDevice = saved.prefDevice;
        }
        if (saved.statsSelected && typeof saved.statsSelected === "object") {
          state.statsSelected = saved.statsSelected;
        }
        if (typeof saved.statsDay === "string") {
          state.statsDay = saved.statsDay;
        }
      }
      const hashRoute = parseHash(location.hash);
      const initial = hashRoute || { view: "stats" };
      // 刷新在作业详情页时，地址栏只保留了作业号；从保存的会话恢复来源页，
      // 让「返回」和面包屑仍指向跳转前所在的页面。
      if (initial.view === "runs" && initial.jobId && !initial.jobOrigin &&
          saved && saved.selectedJobId === initial.jobId &&
          VIEW_META[saved.jobOrigin]) {
        initial.jobOrigin = saved.jobOrigin;
      }
      routeReady = true;
      historySuppress = true;
      await restoreRoute(initial);
      historySuppress = false;
      try {
        history.replaceState(routeState(), "", routeHash(routeState()));
      } catch (e) {}
    } catch (e) {
      historySuppress = false;
      toast(e.message);
    }
  }

  async function init() {
    state.buildId = pageBuildId();
    applySidebarCollapsed(loadSidebarCollapsed());
    if (window.CoinpilotPlan) {
      window.CoinpilotPlan.setTaskLookup((key) => taskByKey(key));
    }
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
