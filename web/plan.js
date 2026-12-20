/* coinpilot 计划与参数编辑共享组件（无构建，挂在 window.CoinpilotPlan）。
   模板编辑、任务中心计划篮、收益统计重新提交共用同一套参数面板与步骤列表。 */
(function () {
  "use strict";

  var EXPR_PREFIXES = ["random(", "randint(", "uniform(", "choice("];
  var taskLookup = null;

  function setTaskLookup(fn) {
    taskLookup = typeof fn === "function" ? fn : null;
  }

  function isExpression(value) {
    if (Array.isArray(value)) return value.some(isExpression);
    if (value && typeof value === "object") return true;
    if (typeof value === "string") {
      var text = value.trim().toLowerCase();
      for (var i = 0; i < EXPR_PREFIXES.length; i += 1) {
        if (text.indexOf(EXPR_PREFIXES[i]) === 0) return true;
      }
    }
    return false;
  }

  function expressionShapeOk(text) {
    var value = String(text || "").trim();
    var lower = value.toLowerCase();
    var matched = false;
    for (var i = 0; i < EXPR_PREFIXES.length; i += 1) {
      if (lower.indexOf(EXPR_PREFIXES[i]) === 0) { matched = true; break; }
    }
    if (!matched || value.charAt(value.length - 1) !== ")") return false;
    var depth = 0;
    var quote = "";
    for (var j = 0; j < value.length; j += 1) {
      var ch = value.charAt(j);
      if (quote) {
        if (ch === quote) quote = "";
        continue;
      }
      if (ch === "\"" || ch === "'") { quote = ch; continue; }
      if (ch === "(") depth += 1;
      else if (ch === ")") {
        depth -= 1;
        if (depth < 0) return false;
      }
    }
    return depth === 0 && !quote;
  }

  function hasOwn(obj, key) {
    return Boolean(obj) && Object.prototype.hasOwnProperty.call(obj, key);
  }

  function valueOf(params, spec) {
    if (hasOwn(params, spec.name)) return params[spec.name];
    return spec.default;
  }

  function isModified(spec, value) {
    if (value === undefined || value === null) return false;
    if (isExpression(value)) return true;
    if (spec.type === "bool") return Boolean(value) !== Boolean(spec.default);
    if (spec.type === "int" || spec.type === "float") {
      return Number(value) !== Number(spec.default);
    }
    return String(value) !== String(spec.default);
  }

  function normalizeParams(task, raw) {
    var out = {};
    if (!raw || typeof raw !== "object" || !task) return out;
    (task.params || []).forEach(function (spec) {
      if (!hasOwn(raw, spec.name)) return;
      if (isModified(spec, raw[spec.name])) out[spec.name] = raw[spec.name];
    });
    return out;
  }

  function displayValue(value) {
    if (value === undefined || value === null) return "";
    if (typeof value === "object") {
      try { return JSON.stringify(value); } catch (e) { return String(value); }
    }
    return String(value);
  }

  function defaultText(spec) {
    var text = displayValue(spec.default);
    if (spec.type === "bool") text = spec.default ? "开启" : "关闭";
    return "默认 " + text + (spec.unit ? " " + spec.unit : "");
  }

  function paramLabel(spec) {
    return spec.label + (spec.unit ? "（" + spec.unit + "）" : "");
  }

  function parseRaw(spec, raw) {
    var text = String(raw == null ? "" : raw).trim();
    if (spec.type === "bool") {
      return { value: Boolean(raw) };
    }
    if (spec.type === "string") {
      if (text === "") return { value: undefined };
      return { value: text };
    }
    if (text === "") return { value: undefined };
    if (text.charAt(0) === "{") {
      try {
        var parsed = JSON.parse(text);
        if (parsed && typeof parsed === "object") return { value: parsed };
      } catch (e) { /* 按普通值处理 */ }
    }
    if (isExpression(text)) {
      if (!expressionShapeOk(text)) {
        return { error: "随机表达式格式不正确（检查括号与函数名）" };
      }
      return { value: text };
    }
    if (spec.type === "int") {
      if (!/^-?\d+$/.test(text)) {
        return { error: "请输入整数或 random(...) 表达式" };
      }
      var intValue = parseInt(text, 10);
      if (spec.minimum != null && intValue < spec.minimum) {
        return { error: "不能小于 " + spec.minimum };
      }
      if (spec.maximum != null && intValue > spec.maximum) {
        return { error: "不能大于 " + spec.maximum };
      }
      return { value: intValue };
    }
    if (spec.type === "float") {
      var floatValue = Number(text);
      if (!Number.isFinite(floatValue)) {
        return { error: "请输入数字或 random(...) 表达式" };
      }
      if (spec.minimum != null && floatValue < spec.minimum) {
        return { error: "不能小于 " + spec.minimum };
      }
      if (spec.maximum != null && floatValue > spec.maximum) {
        return { error: "不能大于 " + spec.maximum };
      }
      return { value: floatValue };
    }
    return { value: text };
  }

  function parseInput(spec, input) {
    if (spec.type === "bool") return { value: Boolean(input.checked) };
    return parseRaw(spec, input.value);
  }

  // 计划级数值/表达式字段（轮数、任务间隔等）。
  function parsePlanNumber(raw, options) {
    options = options || {};
    var text = String(raw == null ? "" : raw).trim();
    if (text === "") return { error: "不能为空" };
    if (isExpression(text)) {
      if (!expressionShapeOk(text)) {
        return { error: "随机表达式格式不正确" };
      }
      return { value: text };
    }
    if (options.integer) {
      if (!/^-?\d+$/.test(text)) return { error: "请输入整数或随机表达式" };
      var intValue = parseInt(text, 10);
      if (options.min != null && intValue < options.min) {
        return { error: "不能小于 " + options.min };
      }
      if (options.max != null && intValue > options.max) {
        return { error: "不能大于 " + options.max };
      }
      return { value: intValue };
    }
    var num = Number(text);
    if (!Number.isFinite(num)) return { error: "请输入数字或随机表达式" };
    if (options.min != null && num < options.min) {
      return { error: "不能小于 " + options.min };
    }
    return { value: num };
  }

  function findSpec(task, name) {
    var list = (task && task.params) || [];
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].name === name) return list[i];
    }
    return null;
  }

  function fieldHtml(spec, params, prefix, inAllView) {
    var id = prefix + "-" + spec.name;
    var value = valueOf(params, spec);
    var modified = isModified(spec, value);
    var expr = isExpression(value);
    var label = paramLabel(spec);
    var tags = "";
    if (expr) tags += '<span class="plan-fx">ƒ 随机表达式</span>';
    if (inAllView && spec.advanced) tags += '<span class="plan-adv-tag">高级</span>';
    var control = "";
    var kind = spec.type;
    var inputValue = displayValue(value);
    if (spec.type === "bool") {
      control = '<label class="plan-check"><input type="checkbox" id="' + id + '"' +
        ' data-plan-param="' + escapeAttr(spec.name) + '" data-plan-kind="bool"' +
        (value ? " checked" : "") + '><span>' + (value ? "开启" : "关闭") + "</span></label>";
    } else if (spec.type === "string" && spec.choices && spec.choices.length &&
               !expr && spec.choices.map(String).indexOf(inputValue) >= 0) {
      var options = spec.choices.map(function (choice) {
        var text = String(choice);
        return '<option value="' + escapeAttr(text) + '"' +
          (text === inputValue ? " selected" : "") + ">" + escapeHtml(text) + "</option>";
      }).join("");
      control = '<select id="' + id + '" data-plan-param="' + escapeAttr(spec.name) +
        '" data-plan-kind="string">' + options + "</select>";
    } else {
      var inputMode = spec.type === "int" ? "numeric" :
        (spec.type === "float" ? "decimal" : "text");
      var cls = modified ? "" : " is-default";
      if (expr) cls += " mono";
      control = '<input type="text" id="' + id + '" class="' + cls.trim() + '"' +
        ' inputmode="' + inputMode + '" autocomplete="off"' +
        ' data-plan-param="' + escapeAttr(spec.name) + '" data-plan-kind="' + kind + '"' +
        ' value="' + escapeAttr(inputValue) + '">';
    }
    return '<div class="plan-pfield' + (modified ? " modified" : "") + '"' +
      ' data-param-row="' + escapeAttr(spec.name) + '">' +
      '<div class="plan-pfield-top"><label for="' + id + '">' + escapeHtml(label) + "</label>" +
      tags +
      '<button type="button" class="plan-reset" data-action="param-reset" data-param="' +
      escapeAttr(spec.name) + '" title="恢复默认">↺ 恢复默认</button></div>' +
      control +
      '<div class="plan-pfield-hint">' + escapeHtml(defaultText(spec)) + " · " +
      escapeHtml(spec.description || "") + "</div>" +
      '<div class="plan-param-error" data-param-error="' + escapeAttr(spec.name) + '"></div>' +
      "</div>";
  }

  function modifiedSpecs(task, params) {
    return ((task && task.params) || []).filter(function (spec) {
      return isModified(spec, valueOf(params, spec));
    });
  }

  /* 参数面板：options = {task, params, view: "modified"|"all", prefix, advOpen} */
  function renderParamPanel(options) {
    var task = options.task;
    var params = options.params || {};
    var prefix = options.prefix || "plan-param";
    if (!task) return "";
    var specs = task.params || [];
    var modified = modifiedSpecs(task, params);
    var view = options.view === "all" ? "all" : "modified";
    if (!specs.length) {
      return '<div class="plan-param-panel" data-param-panel>' +
        '<div class="plan-empty-more">该任务没有可配置参数，直接加入计划即可。</div></div>';
    }
    var body = "";
    if (view === "modified") {
      if (modified.length) {
        body = '<div class="plan-param-grid">' + modified.map(function (spec) {
          return fieldHtml(spec, params, prefix, false);
        }).join("") + "</div>";
      }
      var rest = specs.length - modified.length;
      var restNote = modified.length
        ? "其余 " + rest + " 项使用默认值。"
        : "该步骤全部参数为默认值。";
      body += '<div class="plan-empty-more">' + restNote +
        '<button type="button" class="link" data-action="param-view" data-view="all">' +
        (modified.length ? "查看全部参数 →" : "查看全部参数") + "</button></div>";
    } else {
      var basic = specs.filter(function (spec) { return !spec.advanced; });
      var advanced = specs.filter(function (spec) { return spec.advanced; });
      if (basic.length) {
        body += '<div class="plan-param-grid">' + basic.map(function (spec) {
          return fieldHtml(spec, params, prefix, true);
        }).join("") + "</div>";
      }
      if (advanced.length) {
        var advOpen = options.advOpen !== false ? " open" : "";
        body += '<details class="plan-adv"' + advOpen + '><summary>高级参数（' +
          advanced.length + '）</summary><div class="plan-param-grid">' +
          advanced.map(function (spec) {
            return fieldHtml(spec, params, prefix, true);
          }).join("") + "</div></details>";
      }
    }
    var modifiedCount = modified.length;
    return '<div class="plan-param-panel" data-param-panel data-task-key="' +
      escapeAttr(options.taskKey || task.key || "") + '">' +
      '<div class="plan-param-bar">' +
      '<div class="plan-seg" role="tablist">' +
      '<button type="button" class="' + (view === "modified" ? "active" : "") +
      '" data-action="param-view" data-view="modified">已修改 <i>' + modifiedCount + "</i></button>" +
      '<button type="button" class="' + (view === "all" ? "active" : "") +
      '" data-action="param-view" data-view="all">全部 <i>' + specs.length + "</i></button>" +
      "</div><span class=\"spacer\"></span>" +
      '<button type="button" class="link" data-action="param-reset-step">恢复本步骤默认</button>' +
      "</div>" + body + "</div>";
  }

  /* 从参数面板 DOM 收集覆盖值；与默认值相同的参数不返回。 */
  function collectParams(panel, task) {
    var params = {};
    var errors = {};
    var firstError = "";
    if (!panel || !task) return { params: params, errors: errors, firstError: firstError };
    panel.querySelectorAll("[data-plan-param]").forEach(function (input) {
      var name = input.dataset.planParam;
      var spec = findSpec(task, name);
      if (!spec) return;
      var result = parseInput(spec, input);
      if (result.error) {
        errors[name] = result.error;
        if (!firstError) firstError = result.error;
        return;
      }
      if (result.value === undefined) return;
      if (!isModified(spec, result.value)) return;
      params[name] = result.value;
    });
    return { params: params, errors: errors, firstError: firstError };
  }

  /* 输入时实时更新「已修改」样式（不重绘，保持焦点）。 */
  function refreshField(input) {
    var row = input.closest("[data-param-row]");
    if (!row) return;
    var panel = input.closest("[data-param-panel]");
    var taskKey = panel ? panel.dataset.taskKey : "";
    var name = input.dataset.planParam;
    var foundEntry = taskLookup ? taskLookup(taskKey) : null;
    var spec = (foundEntry && foundEntry.task && foundEntry.task.params) || [];
    var found = null;
    for (var i = 0; i < spec.length; i += 1) {
      if (spec[i].name === name) { found = spec[i]; break; }
    }
    if (!found) return;
    var result = parseInput(found, input);
    var errorEl = row.querySelector("[data-param-error]");
    if (result.error) {
      if (errorEl) errorEl.textContent = result.error;
      row.classList.add("modified");
      return;
    }
    if (errorEl) errorEl.textContent = "";
    var modified = result.value !== undefined && isModified(found, result.value);
    row.classList.toggle("modified", modified);
    if (input.type !== "checkbox") input.classList.toggle("is-default", !modified);
    if (input.type === "checkbox") {
      var span = input.parentElement && input.parentElement.querySelector("span");
      if (span) span.textContent = input.checked ? "开启" : "关闭";
    }
  }

  function summarizeStep(task, params) {
    if (!task) return { chips: [], extra: 0, label: "" };
    var specs = task.params || [];
    if (!specs.length) return { chips: [], extra: 0, label: "无参数" };
    var mods = modifiedSpecs(task, params || {});
    if (!mods.length) return { chips: [], extra: 0, label: "默认参数" };
    var chips = mods.slice(0, 2).map(function (spec) {
      var text = paramLabel(spec) + " " + displayValue(valueOf(params || {}, spec));
      if (text.length > 26) text = text.slice(0, 25) + "…";
      return text;
    });
    return { chips: chips, extra: Math.max(0, mods.length - chips.length), label: "" };
  }

  /* 步骤列表：options = {steps, selectedUid, lookup, prefix, readonly} */
  function renderStepList(options) {
    var steps = options.steps || [];
    var lookup = options.lookup || function () { return null; };
    var selectedUid = options.selectedUid || "";
    return '<div class="plan-steps" data-step-list>' + steps.map(function (step, index) {
      var found = lookup(step.taskKey);
      var task = found ? found.task : null;
      var app = found ? found.app : null;
      var summary = summarizeStep(task, step.params || {});
      var enabled = step.enabled !== false;
      var chips = "";
      if (summary.label) {
        chips += '<span class="plan-chip">' + escapeHtml(summary.label) + "</span>";
      } else {
        summary.chips.forEach(function (text) {
          chips += '<span class="plan-chip mod">' + escapeHtml(text) + "</span>";
        });
        if (summary.extra > 0) {
          chips += '<span class="plan-chip mod">+' + summary.extra + "</span>";
        }
      }
      if (!enabled) chips += '<span class="plan-chip off">已停用</span>';
      var title = task ? escapeHtml(task.label) : escapeHtml(step.taskKey || "未知任务");
      var appBadge = app
        ? '<span class="plan-app-badge' + (app.key === "hema" ? " hema" : "") + '">' +
          escapeHtml(app.label) + "</span>"
        : "";
      return '<div class="plan-step' + (step.uid === selectedUid ? " selected" : "") +
        (enabled ? "" : " disabled") + '" data-step-uid="' + escapeAttr(step.uid) +
        '" data-action="plan-step-select" draggable="true">' +
        '<span class="plan-handle" title="拖动排序">⠿</span>' +
        '<span class="plan-step-num">' + (index + 1) + "</span>" +
        '<div class="plan-step-main">' +
        '<div class="plan-step-title"><b>' + title + "</b>" + appBadge + "</div>" +
        '<div class="plan-step-chips">' + chips + "</div></div>" +
        '<div class="plan-step-acts">' +
        '<button type="button" class="icon-button" data-action="plan-step-move" data-dir="-1" title="上移" aria-label="上移"' +
        (index === 0 ? " disabled" : "") + ">↑</button>" +
        '<button type="button" class="icon-button" data-action="plan-step-move" data-dir="1" title="下移" aria-label="下移"' +
        (index === steps.length - 1 ? " disabled" : "") + ">↓</button>" +
        '<button type="button" class="icon-button" data-action="plan-step-toggle" title="' +
        (enabled ? "停用步骤" : "启用步骤") + '" aria-label="' + (enabled ? "停用步骤" : "启用步骤") + '">' +
        (enabled ? "⏸" : "▷") + "</button>" +
        '<button type="button" class="icon-button" data-action="plan-step-duplicate" title="复制步骤" aria-label="复制步骤">⧉</button>' +
        '<button type="button" class="icon-button danger" data-action="plan-step-remove" title="删除步骤" aria-label="删除步骤">✕</button>' +
        "</div></div>";
    }).join("") + "</div>";
  }

  function estimateOf(task) {
    var est = task && task.estimated_minutes;
    if (!Array.isArray(est) || est.length !== 2) return null;
    var lo = Number(est[0]);
    var hi = Number(est[1]);
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
    return [lo, hi];
  }

  function formatMinutes(total) {
    var minutes = Math.round(Number(total) || 0);
    if (minutes < 60) return minutes + " 分钟";
    var hours = Math.floor(minutes / 60);
    var rest = minutes % 60;
    return rest ? hours + " 小时 " + rest + " 分" : hours + " 小时";
  }

  /* 计划预计耗时：所有步骤估计之和 × 轮数；缺少估计时返回 null。 */
  function planEstimate(steps, lookup, rounds) {
    var lo = 0;
    var hi = 0;
    var known = 0;
    (steps || []).forEach(function (step) {
      if (step.enabled === false) return;
      var found = lookup(step.taskKey);
      var est = found ? estimateOf(found.task) : null;
      if (!est) return;
      lo += est[0];
      hi += est[1];
      known += 1;
    });
    if (!known) return null;
    var times = (typeof rounds === "number" && rounds > 0) ? rounds : 1;
    return [lo * times, hi * times];
  }

  function formatRange(range) {
    if (!range) return "";
    if (range[0] === range[1]) return formatMinutes(range[0]);
    return formatMinutes(range[0]) + " ~ " + formatMinutes(range[1]);
  }

  function nextId(prefix) {
    var random = "";
    if (window.crypto && window.crypto.getRandomValues) {
      var buf = new Uint8Array(4);
      window.crypto.getRandomValues(buf);
      random = Array.prototype.map.call(buf, function (b) {
        return ("0" + b.toString(16)).slice(-2);
      }).join("");
    } else {
      random = Math.random().toString(16).slice(2, 10);
    }
    return (prefix || "s") + "-" + random;
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function escapeAttr(value) {
    return escapeHtml(value);
  }

  window.CoinpilotPlan = {
    isExpression: isExpression,
    expressionShapeOk: expressionShapeOk,
    isModified: isModified,
    normalizeParams: normalizeParams,
    displayValue: displayValue,
    defaultText: defaultText,
    paramLabel: paramLabel,
    parseRaw: parseRaw,
    parsePlanNumber: parsePlanNumber,
    renderParamPanel: renderParamPanel,
    collectParams: collectParams,
    refreshField: refreshField,
    summarizeStep: summarizeStep,
    renderStepList: renderStepList,
    estimateOf: estimateOf,
    planEstimate: planEstimate,
    formatMinutes: formatMinutes,
    formatRange: formatRange,
    nextId: nextId,
    escapeHtml: escapeHtml,
    setTaskLookup: setTaskLookup,
  };
})();
