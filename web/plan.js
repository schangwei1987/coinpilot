/* coinpilot 计划与参数编辑共享组件（无构建，挂在 window.CoinpilotPlan）。
   模板编辑、任务中心计划篮、收益统计重新提交共用同一套参数面板与步骤列表。 */
(function () {
  "use strict";

  var EXPR_PREFIXES = ["random(", "randint(", "uniform(", "choice("];
  var taskLookup = null;

  // 应用配色修饰类：全站唯一口径（收益统计 / 运行记录 / 计划篮共用），
  // 颜色本身定义在 style.css 的 --app-<key> 变量里。
  var APP_COLOR_CLASS = { kuaishou: "ks", hema: "hm", douyin: "dy" };

  function appColorClass(key) {
    return APP_COLOR_CLASS[key] || "";
  }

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

  // ---- 数值参数的结构化填写（固定值 / 随机范围 / 手动表达式） ----
  function parseRangeExpression(value) {
    if (typeof value !== "string") return null;
    var text = value.trim();
    var m = /^(random|randint|uniform)\s*\(\s*(-?\d+(?:\.\d+)?)\s*[,~\-]\s*(-?\d+(?:\.\d+)?)\s*\)$/i.exec(text);
    if (!m) return null;
    var lo = m[2], hi = m[3];
    if (m[1].toLowerCase() === "randint" && (lo.indexOf(".") >= 0 || hi.indexOf(".") >= 0)) return null;
    return { lo: lo, hi: hi, fn: m[1].toLowerCase() };
  }

  function rangeExpressionFor(spec, lo, hi) {
    var fn = spec.type === "float" ? "uniform" : "random";
    return fn + "(" + lo + ", " + hi + ")";
  }

  function structuredState(spec, value) {
    var base = value;
    if (base === undefined || base === null || base === "") {
      base = spec.default;
    }
    if (isExpression(base)) {
      var range = parseRangeExpression(base);
      if (range) {
        return { mode: "range", lo: range.lo, hi: range.hi, raw: displayValue(base) };
      }
      return { mode: "manual", raw: displayValue(base), lo: "", hi: "" };
    }
    var text = displayValue(base);
    if (/^-?\d+(?:\.\d+)?$/.test(text)) {
      return { mode: "fixed", fixed: text, raw: text, lo: text, hi: text };
    }
    return { mode: "manual", raw: text, lo: "", hi: "" };
  }

  function numericInputMode(spec) {
    return spec.type === "int" ? "numeric" : "decimal";
  }

  function rangeExplain(spec, lo, hi) {
    var unit = spec.unit ? " " + spec.unit : "";
    return "每次执行时在 " + lo + "–" + hi + unit + " 之间随机";
  }

  function structuredEditorHtml(spec, params, prefix) {
    var id = prefix + "-" + spec.name;
    var value = valueOf(params, spec);
    var st = structuredState(spec, value);
    var inputMode = numericInputMode(spec);
    var unit = spec.unit ? '<span class="plan-unit">' + escapeHtml(spec.unit) + "</span>" : "";
    var rawValue = displayValue(value);
    var fixedValue = st.mode === "fixed" ? st.fixed : (st.mode === "range" ? st.lo : rawValue);
    var seg = '<div class="plan-mode-seg" role="group" aria-label="取值方式">' +
      '<button type="button" class="' + (st.mode === "fixed" ? "active" : "") +
      '" data-action="param-mode" data-mode="fixed">固定值</button>' +
      '<button type="button" class="' + (st.mode === "range" ? "active" : "") +
      '" data-action="param-mode" data-mode="range">随机范围</button>' +
      (st.mode === "manual" ? '<span class="plan-fx-tag">手动表达式</span>' : "") +
      "</div>";
    var fixedPane = '<div class="plan-range-single" data-mode-pane="fixed"' +
      (st.mode === "fixed" ? "" : " hidden") + ">" +
      '<input type="text" id="' + escapeAttr(id) + '" class="plan-value-input' +
      (st.mode === "fixed" ? "" : " is-default") + '" inputmode="' + inputMode +
      '" autocomplete="off" data-param-fixed value="' + escapeAttr(fixedValue) +
      '" aria-label="' + escapeAttr(paramLabel(spec)) + '">' + unit + "</div>";
    var rangePane = '<div class="plan-range-pair" data-mode-pane="range"' +
      (st.mode === "range" ? "" : " hidden") + ">" +
      '<input type="text" class="plan-range-input" inputmode="' + inputMode +
      '" autocomplete="off" data-param-min value="' + escapeAttr(st.lo) +
      '" placeholder="最小" aria-label="' + escapeAttr(spec.label) + '最小值">' +
      '<span class="plan-range-dash">–</span>' +
      '<input type="text" class="plan-range-input" inputmode="' + inputMode +
      '" autocomplete="off" data-param-max value="' + escapeAttr(st.hi) +
      '" placeholder="最大" aria-label="' + escapeAttr(spec.label) + '最大值">' + unit + "</div>";
    var composed = st.mode === "range" ? rangeExpressionFor(spec, st.lo, st.hi) : rawValue;
    var fxLine = '<div class="plan-fx-line" data-fx-line' +
      (st.mode === "range" ? "" : " hidden") + ">" +
      '<span class="plan-fx-code" data-fx-code>' + escapeHtml(composed) + "</span>" +
      '<span class="plan-fx-explain" data-fx-explain>' +
      escapeHtml(st.mode === "range" ? rangeExplain(spec, st.lo, st.hi) : "") + "</span>" +
      '<button type="button" class="link plan-fx-manual" data-action="param-mode" data-mode="manual">手动编辑</button>' +
      "</div>";
    var manualPane = '<div class="plan-manual" data-mode-pane="manual"' +
      (st.mode === "manual" ? "" : " hidden") + ">" +
      '<input type="text" class="plan-value-input mono" data-param-raw value="' + escapeAttr(st.raw) +
      '" placeholder="random(4, 9)" aria-label="' + escapeAttr(paramLabel(spec)) + '表达式">' +
      '<div class="plan-fx-line">' +
      '<span class="plan-fx-explain">支持 random / randint / uniform / choice</span>' +
      '<button type="button" class="link plan-fx-manual" data-action="param-mode" data-mode="fixed">切回结构化</button>' +
      "</div></div>";
    var hidden = '<input type="hidden" data-plan-param="' + escapeAttr(spec.name) +
      '" data-plan-kind="' + escapeAttr(spec.type) + '" value="' + escapeAttr(rawValue) + '">';
    return '<div class="plan-value-editor" data-value-editor data-mode="' + st.mode +
      '" data-param-name="' + escapeAttr(spec.name) + '" data-kind="' + escapeAttr(spec.type) + '">' +
      seg + fixedPane + rangePane + fxLine + manualPane + hidden + "</div>";
  }

  function lookupSpecForInput(input) {
    var editor = input.closest("[data-value-editor]") || input.closest("[data-param-row]");
    var row = input.closest("[data-param-row]");
    if (!row) return null;
    var panel = input.closest("[data-param-panel]");
    var taskKey = panel ? panel.dataset.taskKey : "";
    var foundEntry = taskLookup ? taskLookup(taskKey) : null;
    var specs = (foundEntry && foundEntry.task && foundEntry.task.params) || [];
    var name = row.dataset.paramRow;
    for (var i = 0; i < specs.length; i += 1) {
      if (specs[i].name === name) return specs[i];
    }
    return null;
  }

  function explainRawExpression(spec, raw) {
    var range = parseRangeExpression(raw);
    if (!range) return "";
    return rangeExplain(spec, range.lo, range.hi);
  }

  /* 结构化输入变化后，把结果写回隐藏的 data-plan-param 输入并刷新校验。 */
  function syncStructured(target) {
    var editor = target.closest("[data-value-editor]");
    if (!editor) return;
    var hidden = editor.querySelector("[data-plan-param]");
    if (!hidden) return;
    var spec = lookupSpecForInput(hidden);
    var mode = editor.dataset.mode;
    var error = "";
    if (mode === "manual") {
      var rawInput = editor.querySelector("[data-param-raw]");
      hidden.value = rawInput ? rawInput.value.trim() : "";
    } else if (mode === "fixed") {
      var fixedInput = editor.querySelector("[data-param-fixed]");
      hidden.value = fixedInput ? fixedInput.value.trim() : "";
    } else if (mode === "range") {
      var minInput = editor.querySelector("[data-param-min]");
      var maxInput = editor.querySelector("[data-param-max]");
      var lo = minInput ? minInput.value.trim() : "";
      var hi = maxInput ? maxInput.value.trim() : "";
      if (lo === "" || hi === "") {
        error = "请填写最小值和最大值";
        hidden.value = "";
      } else if (!/^-?\d+(?:\.\d+)?$/.test(lo) || !/^-?\d+(?:\.\d+)?$/.test(hi)) {
        error = "最小值和最大值必须是数字";
        hidden.value = "";
      } else if (spec && spec.type === "int" && (lo.indexOf(".") >= 0 || hi.indexOf(".") >= 0)) {
        error = "整数参数不能填写小数";
        hidden.value = "";
      } else if (Number(lo) > Number(hi)) {
        error = "最小值不能大于最大值";
        hidden.value = "";
      } else {
        hidden.value = rangeExpressionFor(spec || { type: "int" }, lo, hi);
      }
      var codeEl = editor.querySelector("[data-fx-code]");
      var explainEl = editor.querySelector("[data-fx-explain]");
      if (codeEl) codeEl.textContent = hidden.value || (spec ? rangeExpressionFor(spec, lo || "?", hi || "?") : "");
      if (explainEl) explainEl.textContent = error ? error : (spec ? rangeExplain(spec, lo, hi) : "");
    }
    hidden.dataset.paramError = error;
    refreshField(hidden);
  }

  /* 在「固定值 / 随机范围 / 手动表达式」之间切换。 */
  function setStructuredMode(button) {
    var editor = button.closest("[data-value-editor]");
    if (!editor) return;
    var mode = button.dataset.mode;
    var hidden = editor.querySelector("[data-plan-param]");
    var spec = lookupSpecForInput(hidden);
    if (!hidden || !spec) return;
    var current = editor.dataset.mode;
    var raw = hidden.value;
    if (mode === current) return;
    if (mode === "manual") {
      var rawInput = editor.querySelector("[data-param-raw]");
      if (rawInput) rawInput.value = raw;
    } else if (mode === "fixed") {
      var fixedInput = editor.querySelector("[data-param-fixed]");
      if (fixedInput) {
        var numeric = /^-?\d+(?:\.\d+)?$/.test(raw) ? raw : "";
        if (!numeric) {
          var st = structuredState(spec, raw);
          numeric = st.mode === "fixed" ? st.fixed : (/^-?\d+(?:\.\d+)?$/.test(displayValue(spec.default)) ? displayValue(spec.default) : "");
        }
        fixedInput.value = numeric;
      }
    } else if (mode === "range") {
      var minInput = editor.querySelector("[data-param-min]");
      var maxInput = editor.querySelector("[data-param-max]");
      var range = parseRangeExpression(raw);
      var lo = range ? range.lo : "";
      var hi = range ? range.hi : "";
      if (!range) {
        var fixed = /^-?\d+(?:\.\d+)?$/.test(raw) ? raw : (/^-?\d+(?:\.\d+)?$/.test(displayValue(spec.default)) ? displayValue(spec.default) : "");
        lo = fixed; hi = fixed;
      }
      if (minInput) minInput.value = lo;
      if (maxInput) maxInput.value = hi;
    }
    editor.dataset.mode = mode;
    editor.querySelectorAll("[data-action=\"param-mode\"][data-mode]").forEach(function (btn) {
      var target = btn.dataset.mode;
      if (target === "fixed" || target === "range") {
        btn.classList.toggle("active", target === mode);
      }
    });
    editor.querySelectorAll("[data-mode-pane]").forEach(function (pane) {
      pane.hidden = pane.dataset.modePane !== mode;
    });
    var fxLine = editor.querySelector("[data-fx-line]");
    if (fxLine) fxLine.hidden = mode !== "range";
    var tag = editor.querySelector(".plan-fx-tag");
    if (mode === "manual" && !tag) {
      var seg = editor.querySelector(".plan-mode-seg");
      if (seg) {
        tag = document.createElement("span");
        tag.className = "plan-fx-tag";
        tag.textContent = "手动表达式";
        seg.appendChild(tag);
      }
    } else if (mode !== "manual" && tag) {
      tag.remove();
    }
    if (mode === "manual") {
      var rawEl = editor.querySelector("[data-param-raw]");
      if (rawEl) { syncStructured(rawEl); rawEl.focus(); return; }
    }
    var primary = mode === "range" ? editor.querySelector("[data-param-min]") : editor.querySelector("[data-param-fixed]");
    syncStructured(primary || hidden);
    if (primary && typeof primary.focus === "function") {
      try { primary.focus(); } catch (e) {}
    }
  }

  function deviceTargetsRows(value) {
    var text = displayValue(value).trim();
    if (!text) return [{ device: "", friends: "" }];
    var rows = [];
    text.replace(/；/g, ";").split(/[;\n]+/).forEach(function (part) {
      part = part.trim();
      if (!part) return;
      var idx = part.indexOf("=");
      if (idx < 0) {
        rows.push({ device: part, friends: "" });
      } else {
        rows.push({
          device: part.slice(0, idx).trim(),
          friends: part.slice(idx + 1).trim()
        });
      }
    });
    return rows.length ? rows : [{ device: "", friends: "" }];
  }

  function deviceTargetRowHtml(row) {
    return '<div class="device-target-row" data-device-target-row>' +
      '<input type="text" class="plan-value-input" data-dt-device ' +
      'autocomplete="off" placeholder="设备标识，如 43.122" value="' +
      escapeAttr(row.device || "") + '" aria-label="设备标识">' +
      '<span class="device-target-eq">=</span>' +
      '<input type="text" class="plan-value-input" data-dt-friends ' +
      'autocomplete="off" placeholder="好友，逗号分隔，如 兔子201" value="' +
      escapeAttr(row.friends || "") + '" aria-label="好友列表">' +
      '<button type="button" class="link" data-action="device-target-remove" ' +
      'title="移除该设备">移除</button></div>';
  }

  function deviceTargetsHtml(spec, params, prefix) {
    var value = valueOf(params, spec);
    var rows = deviceTargetsRows(value);
    var rowsHtml = rows.map(deviceTargetRowHtml).join("");
    var rawValue = displayValue(value);
    return '<div class="device-targets" data-device-targets ' +
      'data-param-name="' + escapeAttr(spec.name) + '">' +
      '<div data-device-rows>' + rowsHtml + "</div>" +
      '<div class="device-target-actions">' +
      '<button type="button" class="link" data-action="device-target-add">' +
      "+ 添加设备</button>" +
      '<span class="plan-fx-explain">每行一台设备：设备标识 = 好友1,好友2；' +
      "设备标识可写完整 IP 或末尾片段（如 43.122）。</span></div>" +
      '<input type="hidden" data-plan-param="' + escapeAttr(spec.name) +
      '" data-plan-kind="' + escapeAttr(spec.type) +
      '" value="' + escapeAttr(rawValue) + '"></div>';
  }

  function serializeDeviceTargets(container) {
    var rows = container.querySelectorAll("[data-device-target-row]");
    var parts = [];
    var error = "";
    rows.forEach(function (row) {
      var device = (row.querySelector("[data-dt-device]") || {}).value || "";
      var friends = (row.querySelector("[data-dt-friends]") || {}).value || "";
      device = device.trim();
      friends = friends.replace(/，/g, ",").trim();
      if (!device && !friends) return;
      if (!device || !friends) {
        if (!error) error = "每行都需要填写设备标识和好友（设备=好友1,好友2）";
        return;
      }
      parts.push(device + "=" + friends);
    });
    return { text: parts.join(";"), error: error };
  }

  function syncDeviceTargets(target) {
    var container = target.closest("[data-device-targets]");
    if (!container) return;
    var hidden = container.querySelector("[data-plan-param]");
    if (!hidden) return;
    var result = serializeDeviceTargets(container);
    hidden.value = result.text;
    hidden.dataset.paramError = result.error || "";
    refreshField(hidden);
  }

  function addDeviceTargetRow(button) {
    var container = button.closest("[data-device-targets]");
    if (!container) return;
    var rows = container.querySelector("[data-device-rows]");
    if (!rows) return;
    rows.insertAdjacentHTML("beforeend",
      deviceTargetRowHtml({ device: "", friends: "" }));
    syncDeviceTargets(button);
    var inputs = rows.querySelectorAll("[data-dt-device]");
    if (inputs.length) inputs[inputs.length - 1].focus();
  }

  function removeDeviceTargetRow(button) {
    var container = button.closest("[data-device-targets]");
    if (!container) return;
    var row = button.closest("[data-device-target-row]");
    if (!row) return;
    var rows = container.querySelectorAll("[data-device-target-row]");
    if (rows.length <= 1) {
      row.querySelectorAll("input").forEach(function (input) {
        input.value = "";
      });
    } else {
      row.remove();
    }
    syncDeviceTargets(button);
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
    } else if (spec.type === "string" && spec.widget === "device_targets") {
      control = deviceTargetsHtml(spec, params, prefix);
    } else if (spec.type === "int" || spec.type === "float") {
      control = structuredEditorHtml(spec, params, prefix);
    } else {
      var inputMode = "text";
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
      var result = input.dataset.paramError
        ? { error: input.dataset.paramError } : parseInput(spec, input);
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
    var result = input.dataset.paramError
      ? { error: input.dataset.paramError } : parseInput(found, input);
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
        ? '<span class="plan-app-badge ' + appColorClass(app.key) + '">' +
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

  // ---- 定时规则：Cron 解析、可视化填写与多时间点预览 ----
  var CRON_PRESETS = [
    ["daily", "每天"],
    ["weekdays", "工作日（周一至周五）"],
    ["weekly", "每周指定几天"],
    ["monthly", "每月某日"],
    ["interval", "每隔 N 分钟"],
    ["hourly", "每小时第 N 分"]
  ];
  var CRON_MODES = [["preset", "预设"], ["custom", "自定义"], ["raw", "原始表达式"]];
  var CRON_DOW = ["日", "一", "二", "三", "四", "五", "六"];
  var CRON_BOUNDS = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]];
  var CRON_MAX_ENTRIES = 20;

  function pad2(n) { return (n < 10 ? "0" : "") + n; }

  /* 单个 cron 字段：支持 *、列表、范围、步长，与后端 scheduling.py 同规则。 */
  function parseCronField(raw, low, high, isDow) {
    var text = String(raw == null ? "" : raw).trim();
    if (!text) throw new Error("cron 字段不能为空");
    var values = {};
    text.split(",").forEach(function (rawPart) {
      var part = rawPart.trim();
      if (!part) throw new Error("cron 字段格式错误: " + raw);
      var step = 1;
      var base = part;
      if (part.indexOf("/") >= 0) {
        var pair = part.split("/");
        base = pair[0];
        if (!/^\d+$/.test(pair[1]) || parseInt(pair[1], 10) <= 0) {
          throw new Error("cron 步长无效: " + part);
        }
        step = parseInt(pair[1], 10);
      }
      var start;
      var end;
      if (base === "*") {
        start = low;
        end = high;
      } else if (base.indexOf("-") >= 0) {
        var range = base.split("-");
        if (!/^\d+$/.test(range[0]) || !/^\d+$/.test(range[1])) {
          throw new Error("cron 范围无效: " + part);
        }
        start = parseInt(range[0], 10);
        end = parseInt(range[1], 10);
        if (part.indexOf("/") >= 0 && start > end) {
          throw new Error("cron 范围无效: " + part);
        }
      } else if (/^\d+$/.test(base)) {
        start = parseInt(base, 10);
        end = part.indexOf("/") >= 0 ? high : start;
      } else {
        throw new Error("cron 字段格式错误: " + part);
      }
      if (start < low || end > high || start > end) {
        throw new Error("cron 数值超出范围 " + low + "-" + high + ": " + part);
      }
      for (var value = start; value <= end; value += step) {
        values[isDow && value === 7 ? 0 : value] = true;
      }
    });
    return values;
  }

  function sortedKeys(map) {
    return Object.keys(map).map(Number).sort(function (a, b) { return a - b; });
  }

  function parseCron(text) {
    var fields = String(text == null ? "" : text).trim()
      .split(/\s+/).filter(Boolean);
    if (fields.length !== 5) {
      throw new Error("cron 必须包含 5 个字段：分 时 日 月 周");
    }
    var parsed = fields.map(function (field, index) {
      return parseCronField(field, CRON_BOUNDS[index][0],
        CRON_BOUNDS[index][1], index === 4);
    });
    return {
      fields: fields,
      minutes: sortedKeys(parsed[0]),
      hours: sortedKeys(parsed[1]),
      days: sortedKeys(parsed[2]),
      months: sortedKeys(parsed[3]),
      weekdays: sortedKeys(parsed[4]),
      domWild: fields[2].trim() === "*" || fields[2].trim() === "*/1",
      dowWild: fields[4].trim() === "*" || fields[4].trim() === "*/1"
    };
  }

  /* 把表达式翻译成中文；认不出的表达式返回空串。 */
  function describeCron(text) {
    var spec;
    try { spec = parseCron(text); } catch (e) { return ""; }
    var mi = spec.fields[0].trim();
    var hh = spec.fields[1].trim();
    var dom = spec.fields[2].trim();
    var mon = spec.fields[3].trim();
    var dow = spec.fields[4].trim();
    if (mon !== "*") return "";
    if (/^\*\/\d+$/.test(mi) && hh === "*" && dom === "*" && dow === "*") {
      return "每隔 " + mi.split("/")[1] + " 分钟";
    }
    if (/^\d+$/.test(mi) && hh === "*" && dom === "*" && dow === "*") {
      return "每小时第 " + parseInt(mi, 10) + " 分";
    }
    if (!/^\d+$/.test(mi) || !/^\d+$/.test(hh)) return "";
    var time = pad2(parseInt(hh, 10)) + ":" + pad2(parseInt(mi, 10));
    if (dom === "*" && dow === "*") return "每天 " + time;
    if (dom === "*" && dow === "1-5") return "工作日 " + time;
    if (dom === "*" && /^[0-7](,[0-7])*$/.test(dow)) {
      var days = [];
      dow.split(",").forEach(function (part) {
        var value = parseInt(part, 10) === 7 ? 0 : parseInt(part, 10);
        if (days.indexOf(value) < 0) days.push(value);
      });
      days.sort(function (a, b) {
        return (a === 0 ? 7 : a) - (b === 0 ? 7 : b);
      });
      if (days.length === 2 && days.indexOf(0) >= 0 && days.indexOf(6) >= 0) {
        return "周末 " + time;
      }
      return "每周" + days.map(function (value) {
        return CRON_DOW[value];
      }).join("、") + " " + time;
    }
    if (/^\d+$/.test(dom) && dow === "*") {
      return "每月 " + parseInt(dom, 10) + " 日 " + time;
    }
    return "";
  }

  function defaultCronPreset() {
    return { kind: "daily", time: "08:00", days: [1, 2, 3, 4, 5],
             dom: 1, interval: 30, minute: 0 };
  }

  /* 由预设选项拼出表达式；每周一天都没选时返回 null。 */
  function buildCronPreset(preset) {
    var p = preset || defaultCronPreset();
    var parts = String(p.time || "08:00").split(":");
    var hour = parseInt(parts[0], 10);
    if (isNaN(hour)) hour = 8;
    var minute = parseInt(parts[1], 10);
    if (isNaN(minute)) minute = 0;
    if (p.kind === "daily") return minute + " " + hour + " * * *";
    if (p.kind === "weekdays") return minute + " " + hour + " * * 1-5";
    if (p.kind === "weekly") {
      var days = (p.days || []).slice().sort(function (a, b) {
        return (a === 0 ? 7 : a) - (b === 0 ? 7 : b);
      });
      if (!days.length) return null;
      var joined = days.join(",");
      if (joined === "1,2,3,4,5") joined = "1-5";
      return minute + " " + hour + " * * " + joined;
    }
    if (p.kind === "monthly") return minute + " " + hour + " " + (p.dom || 1) + " * *";
    if (p.kind === "interval") {
      var step = Math.max(1, Math.min(59, Math.round(Number(p.interval) || 1)));
      return "*/" + step + " * * * *";
    }
    if (p.kind === "hourly") {
      var only = Math.max(0, Math.min(59, Math.round(Number(p.minute) || 0)));
      return only + " * * * *";
    }
    return minute + " " + hour + " * * *";
  }

  /* 反向识别：表达式能落到某个预设就返回该预设，否则 null。 */
  function detectCronPreset(text) {
    var spec;
    try { spec = parseCron(text); } catch (e) { return null; }
    var mi = spec.fields[0].trim();
    var hh = spec.fields[1].trim();
    var dom = spec.fields[2].trim();
    var mon = spec.fields[3].trim();
    var dow = spec.fields[4].trim();
    if (mon !== "*") return null;
    if (/^\*\/\d+$/.test(mi) && hh === "*" && dom === "*" && dow === "*") {
      var interval = defaultCronPreset();
      interval.kind = "interval";
      interval.interval = parseInt(mi.split("/")[1], 10);
      return interval;
    }
    if (/^\d+$/.test(mi) && hh === "*" && dom === "*" && dow === "*") {
      var hourly = defaultCronPreset();
      hourly.kind = "hourly";
      hourly.minute = parseInt(mi, 10);
      return hourly;
    }
    if (!/^\d+$/.test(mi) || !/^\d+$/.test(hh)) return null;
    var time = pad2(parseInt(hh, 10)) + ":" + pad2(parseInt(mi, 10));
    if (dom === "*" && dow === "*") {
      var daily = defaultCronPreset();
      daily.kind = "daily";
      daily.time = time;
      return daily;
    }
    if (dom === "*" && dow === "1-5") {
      var weekdays = defaultCronPreset();
      weekdays.kind = "weekdays";
      weekdays.time = time;
      return weekdays;
    }
    if (dom === "*" && /^[0-7](,[0-7])*$/.test(dow)) {
      var days = [];
      dow.split(",").forEach(function (part) {
        var value = parseInt(part, 10) === 7 ? 0 : parseInt(part, 10);
        if (days.indexOf(value) < 0) days.push(value);
      });
      days.sort(function (a, b) {
        return (a === 0 ? 7 : a) - (b === 0 ? 7 : b);
      });
      var weekly = defaultCronPreset();
      weekly.kind = "weekly";
      weekly.time = time;
      weekly.days = days;
      return weekly;
    }
    if (/^\d+$/.test(dom) && dow === "*") {
      var monthly = defaultCronPreset();
      monthly.kind = "monthly";
      monthly.time = time;
      monthly.dom = parseInt(dom, 10);
      return monthly;
    }
    return null;
  }

  /* 多行 cron（停用行以 # 前缀）拆成时间点数组，与后端一致。 */
  function scheduleEntries(text) {
    var entries = [];
    String(text == null ? "" : text).split(/\r?\n/).forEach(function (raw) {
      var line = raw.trim();
      if (!line) return;
      var enabled = true;
      if (line.charAt(0) === "#") {
        enabled = false;
        line = line.slice(1).trim();
        if (!line) return;
      }
      entries.push({ cron: line, enabled: enabled });
    });
    return entries;
  }

  /* 编辑器里的一个时间点：表达式 + 各自的填写模式与启用状态。 */
  function newScheduleEntry(text, enabled) {
    var value = text || "0 8 * * *";
    var preset = detectCronPreset(value);
    var custom = { minute: "0", hour: "8", dom: "*", month: "*", dow: "*" };
    try {
      var spec = parseCron(value);
      custom = {
        minute: spec.fields[0], hour: spec.fields[1], dom: spec.fields[2],
        month: spec.fields[3], dow: spec.fields[4]
      };
    } catch (e) { /* 保留默认值，交给 raw 模式修正 */ }
    return {
      uid: nextId("ce"),
      mode: preset ? "preset" : "raw",
      preset: preset || defaultCronPreset(),
      custom: custom,
      text: value,
      enabled: enabled !== false,
      buildError: ""
    };
  }

  /* 按当前填写模式重算表达式文本；返回 true 表示文本有变化。 */
  function computeScheduleEntry(entry) {
    var before = entry.text;
    if (entry.mode === "preset") {
      if (entry.preset.kind === "weekly" && !(entry.preset.days || []).length) {
        entry.text = "";
        entry.buildError = "每周至少选择一天";
        return before !== entry.text;
      }
      entry.buildError = "";
      var built = buildCronPreset(entry.preset);
      entry.text = built == null ? "" : built;
      if (!built) entry.buildError = "无法生成表达式";
      return before !== entry.text;
    }
    if (entry.mode === "custom") {
      entry.buildError = "";
      var c = entry.custom;
      entry.text = [c.minute, c.hour, c.dom, c.month, c.dow].map(function (part) {
        var value = String(part == null ? "" : part).trim();
        return value || "*";
      }).join(" ");
      return before !== entry.text;
    }
    entry.buildError = "";
    return false;
  }

  /* 时间点自身的错误提示（构建失败或表达式非法）。 */
  function scheduleEntryError(entry) {
    if (entry.buildError) return entry.buildError;
    var text = String(entry.text || "").trim();
    if (!text) return "请填写 Cron 表达式";
    try { parseCron(text); } catch (e) { return e.message; }
    return "";
  }

  /* 指定时区在某一时刻相对 UTC 的偏移（毫秒）；取不到时退回本机时区。 */
  function tzOffsetMs(tzName, atMs) {
    try {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: tzName, hour12: false,
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit"
      }).formatToParts(new Date(atMs));
      var map = {};
      parts.forEach(function (part) { map[part.type] = part.value; });
      var asUtc = Date.UTC(Number(map.year), Number(map.month) - 1,
        Number(map.day), Number(map.hour) % 24, Number(map.minute),
        Number(map.second));
      return asUtc - atMs;
    } catch (e) {
      return -new Date(atMs).getTimezoneOffset() * 60000;
    }
  }

  function cronDayMatches(spec, year, month, day) {
    var weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    var domMatch = spec.days.indexOf(day) >= 0;
    var dowMatch = spec.weekdays.indexOf(weekday) >= 0;
    if (spec.domWild && spec.dowWild) return true;
    if (spec.domWild) return dowMatch;
    if (spec.dowWild) return domMatch;
    return domMatch || dowMatch;
  }

  /* 严格晚于 afterMs 的下一次触发（毫秒时间戳）。 */
  function nextCronFire(spec, tzName, afterMs) {
    var offset = tzOffsetMs(tzName, afterMs);
    var local = new Date(afterMs + offset);
    var startDay = Date.UTC(local.getUTCFullYear(), local.getUTCMonth(),
      local.getUTCDate());
    for (var i = 0; i <= 366 * 5; i += 1) {
      var day = new Date(startDay + i * 86400000);
      var year = day.getUTCFullYear();
      var month = day.getUTCMonth() + 1;
      var date = day.getUTCDate();
      if (spec.months.indexOf(month) < 0) continue;
      if (!cronDayMatches(spec, year, month, date)) continue;
      for (var h = 0; h < spec.hours.length; h += 1) {
        for (var m = 0; m < spec.minutes.length; m += 1) {
          var localMs = Date.UTC(year, month - 1, date,
            spec.hours[h], spec.minutes[m]);
          var guess = tzOffsetMs(tzName, localMs - offset);
          var candidate = localMs - guess;
          var precise = tzOffsetMs(tzName, candidate);
          if (precise !== guess) candidate = localMs - precise;
          if (candidate > afterMs) return candidate;
        }
      }
    }
    return null;
  }

  /* 多个表达式合并后接下来 count 次触发：升序、同一时刻去重。 */
  function schedulePreview(crons, tzName, count, afterMs) {
    var limit = Math.max(1, Math.min(20, Math.round(Number(count) || 5)));
    var now = typeof afterMs === "number" ? afterMs : Date.now();
    var specs = [];
    (crons || []).forEach(function (text, index) {
      try {
        specs.push({ spec: parseCron(text), index: index });
      } catch (e) { /* 非法表达式不参与预览 */ }
    });
    if (!specs.length) return [];
    var results = [];
    var cursor = now;
    var seen = {};
    var guard = limit * 8;
    while (results.length < limit && guard > 0) {
      guard -= 1;
      var best = null;
      specs.forEach(function (item) {
        var fire = nextCronFire(item.spec, tzName || "Asia/Shanghai", cursor);
        if (fire == null) return;
        if (!best || fire < best.ms) best = { ms: fire, idx: item.index };
      });
      if (!best) break;
      cursor = best.ms;
      if (seen[best.ms]) continue;
      seen[best.ms] = true;
      results.push(best);
    }
    return results;
  }

  /* 按指定时区显示 MM-DD 周X HH:MM；跨年时补年份。 */
  function formatLocal(ms, tzName, options) {
    if (typeof ms !== "number" || !isFinite(ms)) return "-";
    var offset = tzOffsetMs(tzName || "Asia/Shanghai", ms);
    var date = new Date(ms + offset);
    var prefix = "";
    if (options && options.year) prefix = date.getUTCFullYear() + "-";
    return prefix + pad2(date.getUTCMonth() + 1) + "-" + pad2(date.getUTCDate()) +
      " 周" + CRON_DOW[date.getUTCDay()] +
      " " + pad2(date.getUTCHours()) + ":" + pad2(date.getUTCMinutes());
  }

  /* 距离触发还有多久，用于列表和预览。 */
  function relativeLabel(ms, nowMs) {
    var now = typeof nowMs === "number" ? nowMs : Date.now();
    var diff = ms - now;
    if (diff < 0) return "已过期";
    var minutes = Math.round(diff / 60000);
    if (minutes < 1) return "不到 1 分钟";
    if (minutes < 60) return "还有 " + minutes + " 分钟";
    var hours = Math.floor(minutes / 60);
    var restMin = minutes % 60;
    if (hours < 24) {
      return "还有 " + hours + " 小时" + (restMin ? " " + restMin + " 分" : "");
    }
    var days = Math.floor(hours / 24);
    var restHour = hours % 24;
    return "还有 " + days + " 天" + (restHour ? " " + restHour + " 小时" : "");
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
    syncStructured: syncStructured,
    syncDeviceTargets: syncDeviceTargets,
    addDeviceTargetRow: addDeviceTargetRow,
    removeDeviceTargetRow: removeDeviceTargetRow,
    setStructuredMode: setStructuredMode,
    summarizeStep: summarizeStep,
    renderStepList: renderStepList,
    estimateOf: estimateOf,
    planEstimate: planEstimate,
    formatMinutes: formatMinutes,
    formatRange: formatRange,
    nextId: nextId,
    escapeHtml: escapeHtml,
    setTaskLookup: setTaskLookup,
    appColorClass: appColorClass,
    cronPresets: function () { return CRON_PRESETS; },
    cronModes: function () { return CRON_MODES; },
    cronMaxEntries: CRON_MAX_ENTRIES,
    parseCron: parseCron,
    describeCron: describeCron,
    defaultCronPreset: defaultCronPreset,
    buildCronPreset: buildCronPreset,
    detectCronPreset: detectCronPreset,
    scheduleEntries: scheduleEntries,
    newScheduleEntry: newScheduleEntry,
    computeScheduleEntry: computeScheduleEntry,
    scheduleEntryError: scheduleEntryError,
    schedulePreview: schedulePreview,
    formatLocal: formatLocal,
    relativeLabel: relativeLabel,
  };
})();
