/**
 * 「更好的帮助」插件页：左栏在「内容调整 / 画布调整」两个页签间切换，右栏实时预览，
 * 两栏可左右互换。
 *
 * 页面只通过 window.AstrBotPluginPage 与宿主通信，所有落盘都由后端 core.store 校验，
 * 因此这里维护的 state 结构与 help_content.json / help_canvas.json 完全一致。
 */

const bridge = window.AstrBotPluginPage;

const KIND_LABELS = {
  command: "指令",
  feature: "非指令",
};

const KINDS = Object.keys(KIND_LABELS);

const PERMISSION_LABELS = {
  everyone: "所有人",
  member: "成员",
  group_admin: "群管理员",
  shared_group_admin: "共享群管理员",
  admin: "管理员",
};

const PERMISSIONS = Object.keys(PERMISSION_LABELS);

const CONFIDENCE_LABELS = {
  high: "较可信",
  medium: "待确认",
  low: "存疑",
};

const AI_BATCH = 60;
/** 与后端 core.ai.MAX_ITEMS 一致，超出后分批提交。 */

const PREVIEW_DELAY = 600;
/** 改动后自动刷新预览的防抖间隔（毫秒）。 */

/* ------------------------------------------------------------------ DOM 工具 */

const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function button(label, className, onClick) {
  const node = el("button", className || "btn", label);
  node.type = "button";
  if (onClick) node.addEventListener("click", onClick);
  return node;
}

function textInput(value, placeholder, onInput) {
  const node = el("input");
  node.type = "text";
  node.value = value === undefined || value === null ? "" : String(value);
  if (placeholder) node.placeholder = placeholder;
  if (onInput) node.addEventListener("input", () => onInput(node.value));
  return node;
}

function textArea(value, placeholder) {
  const node = el("textarea");
  node.value = value === undefined || value === null ? "" : String(value);
  if (placeholder) node.placeholder = placeholder;
  return node;
}

function checkbox(checked, onToggle) {
  const node = el("input");
  node.type = "checkbox";
  node.checked = Boolean(checked);
  if (onToggle) node.addEventListener("change", () => onToggle(node.checked));
  return node;
}

function numberInput(value, min, max, onChange) {
  const node = el("input");
  node.type = "number";
  node.min = String(min);
  node.max = String(max);
  node.value = String(value);
  node.addEventListener("change", () => {
    let next = Number(node.value);
    if (!Number.isFinite(next)) next = min;
    next = Math.max(min, Math.min(max, Math.round(next)));
    node.value = String(next);
    onChange(next);
  });
  return node;
}

function chip(text, className) {
  return el("span", className ? `chip ${className}` : "chip", text);
}

function fieldNode(label, control, hint) {
  const node = el("div", "field");
  node.append(el("label", null, label), control);
  if (hint) node.append(el("div", "field-hint", hint));
  return node;
}

/** 触发词分隔符：斜杠、逗号、顿号、空白都算，前后多余的空格会被丢掉。 */
function splitTriggers(value) {
  return String(value || "")
    .split(/[/,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

/** 触发词去重（忽略大小写），保留首次出现的顺序。 */
function uniqueTriggers(triggers) {
  const seen = new Set();
  const result = [];
  for (const value of triggers) {
    const text = String(value || "").trim();
    if (!text) continue;
    const key = text.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(text);
  }
  return result;
}

/** 一个条目在帮助图里展示的全部触发词：主指令在前，别名去重跟在后面。 */
function entryTriggers(entry) {
  return uniqueTriggers([entry.command, ...(entry.aliases || [])]);
}

/** 解析「指令」输入框：第一个触发词作主指令，其余自动并入别名。
 *
 * 别名没有单独的输入框，全部写在指令框里（`签到/打卡` 或 `签到 打卡`），
 * 存下来后仍然是「主指令 + 别名」两段，帮助图渲染时按触发词逐个加斜杠。
 */
function parseCommandInput(value) {
  const tokens = splitTriggers(value);
  const command = tokens[0] || "";
  const aliases = uniqueTriggers(tokens.slice(1)).filter(
    (item) => item.toLowerCase() !== command.toLowerCase(),
  );
  return { command, aliases };
}

function compareRank(left, right) {
  const size = Math.max(left.length, right.length);
  for (let index = 0; index < size; index += 1) {
    const a = left[index] === undefined ? "" : left[index];
    const b = right[index] === undefined ? "" : right[index];
    if (a < b) return -1;
    if (a > b) return 1;
  }
  return 0;
}

function formatBytes(size) {
  const value = Number(size) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(0)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function formatTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value || "");
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function toHexColor(value, fallback) {
  const text = String(value || "").trim();
  const hex = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/.exec(text);
  if (hex) {
    let body = hex[1];
    if (body.length === 3) {
      body = body
        .split("")
        .map((char) => char + char)
        .join("");
    }
    return `#${body.slice(0, 6)}`.toLowerCase();
  }
  const rgb = /^(?:rgba?\s*\(\s*|\(\s*)(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})/i.exec(
    text,
  );
  if (rgb) {
    const channels = [rgb[1], rgb[2], rgb[3]]
      .map((part) => Math.min(255, Number(part)).toString(16).padStart(2, "0"))
      .join("");
    return `#${channels}`;
  }
  const named = { white: "#ffffff", black: "#000000", transparent: "#000000" };
  return String(named[text.toLowerCase()] || fallback || "#000000").slice(0, 7);
}

/* ------------------------------------------------------------------ 状态 */

const model = {
  scanned: [],
  state: {
    hidden: [],
    overrides: {},
    custom: [],
    appearance: {},
    output: {},
    groups: {},
    order: [],
    ui: {},
    mining: [],
    dismissed: [],
    mine_meta: {},
  },
  schema: [],
  palettes: [],
  defaultPalette: "sky",
  appearance: {},
  appearanceBase: {},
  font: "",
  options: { ignored_plugins: [], filter_by_permission: true, ai_provider: "" },
  outputs: [],
  outputFailures: [],
  search: "",
  selection: new Set(),
  autoPreview: true,
  previewTimer: null,
  previewSeq: 0,
  dragging: null,
  dirty: false,
  busy: false,
  tab: "content",
  swapped: false,
  previewMode: "image",
  previewImage: "",
  previewText: "",
  previewExtra: null,
  autoText: "",
  previewError: "",
};

function applyState(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const ui = source.ui && typeof source.ui === "object" ? source.ui : {};
  model.state = {
    hidden: Array.isArray(source.hidden) ? source.hidden.slice() : [],
    overrides:
      source.overrides && typeof source.overrides === "object"
        ? source.overrides
        : {},
    custom: Array.isArray(source.custom) ? source.custom.slice() : [],
    appearance:
      source.appearance && typeof source.appearance === "object"
        ? source.appearance
        : {},
    output: source.output && typeof source.output === "object" ? source.output : {},
    groups:
      source.groups && typeof source.groups === "object" ? source.groups : {},
    order: Array.isArray(source.order) ? source.order.slice() : [],
    ui,
    mining: Array.isArray(source.mining) ? source.mining.slice() : [],
    dismissed: Array.isArray(source.dismissed) ? source.dismissed.slice() : [],
    mine_meta:
      source.mine_meta && typeof source.mine_meta === "object"
        ? source.mine_meta
        : {},
  };
  model.tab = ["content", "status", "canvas"].includes(ui.tab)
    ? ui.tab
    : String(ui.tab || "").startsWith("output:")
      ? ui.tab
      : "content";
  model.swapped = ui.swapped === true;
}

function markDirty() {
  model.dirty = true;
  renderSummary();
}

/* ------------------------------------------------------------------ 派生数据 */

function groupDescription(name) {
  const meta = model.state.groups[name];
  return meta && typeof meta === "object" ? String(meta.description || "") : "";
}

function isHidden(key) {
  return model.state.hidden.includes(key);
}

/** 条目是否为「非指令功能」：帮助图里不显示斜杠，并追加标注。 */
function isFeature(entry) {
  return (entry.kind || "command") === "feature";
}

/** 没单独设过标注时用的默认文字（外观参数 feature_mark）。 */
function defaultFeatureMark() {
  const value = appearanceValue("feature_mark");
  return value === undefined || value === null ? "" : String(value).trim();
}

/** 某种类型没单独设过标注时默认显示的文字：只有非指令类型才默认带 [非指令]。 */
function markDefaultForKind(kind) {
  return kind === "feature" ? defaultFeatureMark() : "";
}

/** 条目没单独设过标注时默认显示的文字。 */
function defaultMark(entry) {
  return markDefaultForKind((entry && entry.kind) || "command");
}

/** 条目实际用的标注：自己设过就用自己的（空串表示不标注），没设过用默认的。 */
function entryMark(entry) {
  const own = entry ? entry.mark : undefined;
  return typeof own === "string" ? own.trim() : defaultMark(entry);
}

/** 标注芯片：按这一条自己的标注取文字，空的就不加芯片。 */
function markChip(entry) {
  const mark = entryMark(entry);
  return mark ? chip(mark, "feature") : null;
}

/** 「类型」下拉的说明文字。 */
function featureKindHint() {
  return "选「非指令」则整条命令都去掉斜杠";
}

/** 「标注」输入框的说明文字。 */
function markHint(entry) {
  const fallback = defaultMark(entry);
  return fallback
    ? `这一条后面追加的标注；留空表示这条不标注（默认 ${fallback}）`
    : "这一条后面追加的标注；留空表示这条不标注";
}

/** 把输入框里的标注转成存盘值：等于这一条的默认值就不存，继续跟随默认。 */
function markOverride(value, entry) {
  const text = String(value || "").trim();
  return text === defaultMark(entry) ? null : text;
}

/** 让标注框跟着「类型」切换走：只要用户没动过，就同步成新类型的默认值。 */
function bindMarkDefault(input, kindField) {
  let untouched = input.value.trim();
  kindField.addEventListener("change", () => {
    const next = markDefaultForKind(kindField.value);
    if (input.value.trim() === untouched) input.value = next;
    untouched = next;
  });
}

/** 扫描结果 + 自定义条目，应用覆写与隐藏后的完整条目列表（未排序）。
 *
 * 插件黑名单由后端在扫描阶段过滤，这里不再重复判断内置插件。
 *
 * @param {boolean} includeHidden 为 true 时连已隐藏的条目一起返回，
 *   「不展示的条目」弹窗需要用它才能拿到被隐藏条目的当前配置。
 */
function buildEntries(includeHidden = false) {
  const entries = [];
  for (const item of model.scanned) {
    if (!includeHidden && isHidden(item.key)) continue;
    const override = model.state.overrides[item.key] || {};
    const entry = {
      key: item.key,
      plugin: item.plugin || "",
      group: override.group || item.group || "其他",
      command: override.command || item.command || "",
      real: item.command || "",
      aliases: override.aliases || item.aliases || [],
      description:
        override.description === undefined
          ? item.description || ""
          : override.description,
      permission: item.permission || "everyone",
      kind: override.kind || item.kind || "command",
      source: "auto",
    };
    applyEntryMark(entry, override, item);
    entries.push(entry);
  }
  for (const item of model.state.custom) {
    if (!includeHidden && isHidden(item.id)) continue;
    const override = model.state.overrides[item.id] || {};
    const entry = {
      key: item.id,
      plugin: "",
      group: override.group || item.group || "自定义",
      command: override.command || item.command || "",
      real: "",
      aliases: override.aliases || item.aliases || [],
      description:
        override.description === undefined
          ? item.description || ""
          : override.description,
      permission: item.permission || "everyone",
      kind: override.kind || item.kind || "command",
      source: "custom",
    };
    applyEntryMark(entry, override, item);
    entries.push(entry);
  }
  return entries;
}

/** 把逐条设置的标注并进条目。
 *
 * 覆写优先于条目本身；两边都没设过时不写这个键，渲染时回落到默认标注；
 * 空串是有效值，表示这条不追加标注。
 */
function applyEntryMark(entry, override, source) {
  const mark = override.mark === undefined ? source.mark : override.mark;
  if (typeof mark === "string") entry.mark = mark;
}

/** 与后端 scanner.sort_entries 保持同一套排序规则。 */
function sortEntries(entries) {
  const orderIndex = new Map();
  model.state.order.forEach((key, index) => {
    if (!orderIndex.has(key)) orderIndex.set(key, index);
  });
  const unlisted = orderIndex.size;
  const groupMeta = model.state.groups;

  const groupRank = (name) => {
    const meta = groupMeta[name];
    if (meta && typeof meta === "object") {
      return [0, Number(meta.order) || 0, name];
    }
    return [1, 0, name];
  };

  const entryRank = (entry) => {
    const index = orderIndex.get(entry.key);
    if (index === undefined) return [1, unlisted, entry.command];
    return [0, index, ""];
  };

  return entries.slice().sort((left, right) => {
    const byGroup = compareRank(groupRank(left.group), groupRank(right.group));
    if (byGroup !== 0) return byGroup;
    const byEntry = compareRank(entryRank(left), entryRank(right));
    if (byEntry !== 0) return byEntry;
    return compareRank([left.command], [right.command]);
  });
}

function orderedEntries() {
  return sortEntries(buildEntries());
}

function groupEntries(entries) {
  const groups = new Map();
  for (const entry of entries) {
    if (!groups.has(entry.group)) {
      groups.set(entry.group, {
        name: entry.group,
        description: groupDescription(entry.group),
        entries: [],
      });
    }
    groups.get(entry.group).entries.push(entry);
  }
  return Array.from(groups.values());
}

function matchesSearch(entry, keyword) {
  if (!keyword) return true;
  const text = keyword.toLowerCase();
  return (
    entry.command.toLowerCase().includes(text) ||
    entry.group.toLowerCase().includes(text) ||
    (entry.description || "").toLowerCase().includes(text) ||
    (entry.plugin || "").toLowerCase().includes(text) ||
    entry.aliases.some((alias) => alias.toLowerCase().includes(text))
  );
}

function selectedEntries() {
  return orderedEntries().filter((entry) => model.selection.has(entry.key));
}

/** 页面提交给后端的完整配置，字段与 help_data.json 一致。 */
function collectState() {
  const entries = orderedEntries();
  const groups = {};
  entries.forEach((entry, index) => {
    if (!groups[entry.group]) {
      groups[entry.group] = {
        description: groupDescription(entry.group),
        order: index,
      };
    }
  });
  for (const [name, meta] of Object.entries(model.state.groups)) {
    if (!groups[name]) {
      groups[name] = {
        description: String((meta && meta.description) || ""),
        order: Number((meta && meta.order) || 0) || 0,
      };
    }
  }
  return {
    hidden: model.state.hidden.slice(),
    overrides: model.state.overrides,
    custom: model.state.custom,
    appearance: model.state.appearance,
    output: model.state.output,
    groups,
    order: entries.map((entry) => entry.key),
    ui: { tab: model.tab, swapped: model.swapped },
    mining: model.state.mining,
    dismissed: model.state.dismissed,
    mine_meta: model.state.mine_meta,
  };
}

/* ------------------------------------------------------------------ 改动入口 */

function afterChange() {
  markDirty();
  renderAll();
  schedulePreview();
}

function setEntryGroup(key, group) {
  const custom = model.state.custom.find((item) => item.id === key);
  if (custom) {
    custom.group = group;
    return;
  }
  const override = { ...(model.state.overrides[key] || {}), group };
  model.state.overrides[key] = override;
}

function setGroupDescription(name, description) {
  const meta = model.state.groups[name];
  model.state.groups[name] = {
    description,
    order: meta && typeof meta === "object" ? Number(meta.order) || 0 : 0,
  };
}

function hideEntry(key) {
  if (!isHidden(key)) model.state.hidden.push(key);
  model.selection.delete(key);
  afterChange();
}

/** 彻底删除自定义条目（含 AI 挖掘加入的），并清掉它在其它配置里的残留。 */
function removeCustomEntry(key) {
  const entry = buildEntries(true).find((item) => item.key === key);
  const label = entry ? entry.command : key;
  openModal({
    title: "删除条目",
    body: el(
      "div",
      "row-desc",
      `「${label}」会从配置里彻底删除，帮助图和预览都不再出现，且无法撤销。`,
    ),
    okLabel: "删除",
    onConfirm: () => {
      model.state.custom = model.state.custom.filter((item) => item.id !== key);
      model.state.hidden = model.state.hidden.filter((item) => item !== key);
      model.state.order = model.state.order.filter((item) => item !== key);
      model.selection.delete(key);
      delete model.state.overrides[key];
      closeModal();
      afterChange();
      toast(`已删除「${label}」`);
    },
  });
}

function restoreEntry(key) {
  model.state.hidden = model.state.hidden.filter((item) => item !== key);
  if (!model.state.order.includes(key)) model.state.order.push(key);
  afterChange();
}

function hideGroup(name) {
  let count = 0;
  for (const entry of buildEntries()) {
    if (entry.group !== name || isHidden(entry.key)) continue;
    model.state.hidden.push(entry.key);
    model.selection.delete(entry.key);
    count += 1;
  }
  if (count) afterChange();
  else toast("该分组没有可隐藏的条目");
}

function applyDescription(key, description) {
  const custom = model.state.custom.find((item) => item.id === key);
  if (custom) {
    if ((custom.description || "") === description) return false;
    custom.description = description;
    return true;
  }
  const entry = model.scanned.find((item) => item.key === key);
  if (!entry) return false;
  if ((entry.description || "") === description) return false;
  model.state.overrides[key] = {
    ...(model.state.overrides[key] || {}),
    description,
  };
  return true;
}

/* ------------------------------------------------------------------ 顶部信息 */

function renderSummary() {
  const entries = buildEntries();
  const hidden = model.state.hidden.length;
  const custom = model.state.custom.filter((item) => !isHidden(item.id)).length;
  const features = entries.filter(isFeature).length;
  const parts = [
    `自动扫描 ${model.scanned.length} 条`,
    `输出 ${entries.length} 条`,
    `隐藏 ${hidden} 条`,
    `自定义 ${custom} 条`,
  ];
  if (features) parts.push(`非指令 ${features} 条`);
  if (model.state.mining.length) {
    parts.push(`待确认挖掘 ${model.state.mining.length} 条`);
  }
  if (model.dirty) parts.push("有未保存改动");
  $("summary").textContent = parts.join(" · ");
  $("list-stats").textContent = `${groupEntries(entries).length} 组`;
  $("btn-trash").textContent = `不展示的条目 (${hidden})`;
  $("btn-mine").textContent = model.state.mining.length
    ? `AI 挖掘 (${model.state.mining.length})`
    : "AI 挖掘未注册功能";
  $("sel-count").textContent = `已选 ${model.selection.size}`;
}

/* ------------------------------------------------------------------ 左侧清单 */

function buildRowNode(entry) {
  const row = el("div", "row");
  row.draggable = true;
  row.addEventListener("dragstart", (event) => startDrag(event, {
    type: "row",
    key: entry.key,
  }));
  row.addEventListener("dragend", endDrag);
  row.addEventListener("dragover", (event) => onRowDragOver(event, row));
  row.addEventListener("dragleave", () =>
    row.classList.remove("drop-before", "drop-after"),
  );
  row.addEventListener("drop", (event) => onRowDrop(event, row, entry));

  const pick = checkbox(model.selection.has(entry.key), (checked) => {
    if (checked) model.selection.add(entry.key);
    else model.selection.delete(entry.key);
    renderSummary();
  });
  pick.className = "row-pick";
  pick.title = "勾选后可批量 AI 翻译 / 润色";
  row.append(pick);

  const main = el("div", "row-main");
  const title = el("div", "row-title");
  const cmd = el("span", "cmd");
  const triggers = entryTriggers(entry);
  if (isFeature(entry)) {
    cmd.append(document.createTextNode(triggers.join("、")));
  } else {
    triggers.forEach((trigger, index) => {
      if (index) cmd.append(el("span", "sep", "、"));
      cmd.append(el("span", "slash", "/"), document.createTextNode(trigger));
    });
  }
  title.append(cmd);
  // 标注对指令与非指令一视同仁，这条有就显示
  const mark = markChip(entry);
  if (mark) title.append(mark);
  if (entry.source === "custom") title.append(chip("自定义", "custom"));
  if (entry.permission !== "everyone") {
    title.append(
      chip(PERMISSION_LABELS[entry.permission] || entry.permission, "perm"),
    );
  }
  main.append(title);
  main.append(
    el(
      "div",
      entry.description ? "row-desc" : "row-desc empty",
      entry.description || "（无说明）",
    ),
  );
  row.append(main);

  const tools = el("div", "row-tools");
  tools.append(
    button("编辑", "btn ghost", () => openEntryEditor(entry)),
    button("隐藏", "btn ghost", () => hideEntry(entry.key)),
  );
  if (entry.source === "custom") {
    tools.append(
      button("删除", "btn ghost danger", () => removeCustomEntry(entry.key)),
    );
  }
  row.append(tools);
  return row;
}

function buildGroupNode(group) {
  const node = el("div", "group");
  node.addEventListener("dragover", (event) => onGroupDragOver(event, node));
  node.addEventListener("dragleave", () =>
    node.classList.remove("drop-before", "drop-after"),
  );
  node.addEventListener("drop", (event) => onGroupDrop(event, node, group));

  const head = el("div", "group-head");
  const grip = el("span", "grip", "⋮⋮");
  grip.title = "拖动调整分组顺序";
  grip.draggable = true;
  grip.addEventListener("dragstart", (event) => startDrag(event, {
    type: "group",
    group: group.name,
  }));
  grip.addEventListener("dragend", endDrag);

  const desc = textInput(group.description, "分组说明（显示在分组标题右侧）", (value) => {
    setGroupDescription(group.name, value);
    markDirty();
    schedulePreview();
  });
  desc.className = "g-desc";

  const tools = el("div", "row-tools");
  tools.append(
    button("全选", "btn ghost", () => {
      for (const entry of group.entries) model.selection.add(entry.key);
      renderSummary();
      renderList();
    }),
    button("隐藏该组", "btn ghost", () => hideGroup(group.name)),
  );

  head.append(grip, el("span", "g-name", group.name));
  head.append(el("span", "badge", String(group.entries.length)));
  head.append(desc, tools);
  node.append(head);

  const rows = el("div", "group-rows");
  rows.addEventListener("dragover", (event) => {
    if (!model.dragging) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  });
  rows.addEventListener("drop", (event) => {
    const drag = model.dragging;
    if (!drag) return;
    event.preventDefault();
    event.stopPropagation();
    if (drag.type === "row") moveIntoGroup(drag.key, group.name, null, "after");
    else if (drag.type === "group") moveGroup(drag.group, group.name, "after");
    afterChange();
  });
  for (const entry of group.entries) rows.append(buildRowNode(entry));
  node.append(rows);
  return node;
}

function renderList() {
  const list = $("list");
  list.replaceChildren();
  const entries = orderedEntries().filter((entry) =>
    matchesSearch(entry, model.search),
  );
  if (!entries.length) {
    list.append(
      el(
        "div",
        "empty-hint",
        model.search ? "没有匹配的条目" : "没有可展示的条目",
      ),
    );
    return;
  }
  for (const group of groupEntries(entries)) list.append(buildGroupNode(group));
}

/* ------------------------------------------------------------------ 拖拽 */

function startDrag(event, payload) {
  model.dragging = payload;
  event.stopPropagation();
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", payload.key || payload.group || "");
  event.currentTarget.closest(".row")?.classList.add("is-dragging");
  event.currentTarget.closest(".group")?.classList.add("is-dragging");
}

function endDrag() {
  model.dragging = null;
  for (const node of document.querySelectorAll(".is-dragging")) {
    node.classList.remove("is-dragging");
  }
  for (const node of document.querySelectorAll(".drop-before, .drop-after")) {
    node.classList.remove("drop-before", "drop-after");
  }
}

function dropPosition(event, node) {
  const rect = node.getBoundingClientRect();
  return event.clientY > rect.top + rect.height / 2 ? "after" : "before";
}

function onRowDragOver(event, row) {
  if (!model.dragging) return;
  event.preventDefault();
  event.stopPropagation();
  event.dataTransfer.dropEffect = "move";
  const position = dropPosition(event, row);
  row.classList.toggle("drop-before", position === "before");
  row.classList.toggle("drop-after", position === "after");
}

function onRowDrop(event, row, entry) {
  const drag = model.dragging;
  if (!drag) return;
  event.preventDefault();
  event.stopPropagation();
  const position = row.classList.contains("drop-after") ? "after" : "before";
  if (drag.type === "group") {
    if (drag.group !== entry.group) moveGroup(drag.group, entry.group, position);
    else return;
  } else if (drag.type === "row") {
    if (drag.key === entry.key) return;
    moveIntoGroup(drag.key, entry.group, entry.key, position);
  } else {
    return;
  }
  afterChange();
}

function onGroupDragOver(event, node) {
  if (!model.dragging) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  const position = dropPosition(event, node.querySelector(".group-head") || node);
  node.classList.toggle("drop-before", position === "before");
  node.classList.toggle("drop-after", position === "after");
}

function onGroupDrop(event, node, group) {
  const drag = model.dragging;
  if (!drag) return;
  event.preventDefault();
  event.stopPropagation();
  const position = node.classList.contains("drop-after") ? "after" : "before";
  if (drag.type === "group") {
    if (drag.group !== group.name) moveGroup(drag.group, group.name, position);
    else return;
  } else if (drag.type === "row") {
    moveIntoGroup(drag.key, group.name, null, "after");
  } else {
    return;
  }
  afterChange();
}

/** 当前显示顺序（可见条目）。 */
function currentOrder() {
  return orderedEntries().map((entry) => entry.key);
}

/** 按当前显示顺序重排分组：分组序号取各组首次出现的位置。
 *
 * 必须依据 order 数组而不是 orderedEntries()：后者本身就依赖分组序号排序，
 * 用旧序号推导新序号会互相打架。
 */
function refreshGroupOrder() {
  const groupOf = new Map();
  for (const entry of buildEntries()) groupOf.set(entry.key, entry.group);
  const seen = new Set();
  let order = 0;
  for (const key of model.state.order) {
    const group = groupOf.get(key);
    if (!group || seen.has(group)) continue;
    seen.add(group);
    model.state.groups[group] = {
      description: groupDescription(group),
      order,
    };
    order += 1;
  }
}

function commitOrder(keys) {
  model.state.order = keys.slice();
  refreshGroupOrder();
}

/** 把条目移入目标分组，并放到锚点前后；没有锚点时追加到分组末尾。 */
function moveIntoGroup(key, group, anchorKey, position) {
  setEntryGroup(key, group);
  const keys = currentOrder().filter((item) => item !== key);
  if (anchorKey && anchorKey !== key) {
    const index = keys.indexOf(anchorKey);
    if (index >= 0) {
      keys.splice(position === "after" ? index + 1 : index, 0, key);
      commitOrder(keys);
      return;
    }
  }
  const others = sortEntries(buildEntries().filter((entry) => entry.key !== key));
  let insertAt = keys.length;
  for (let index = others.length - 1; index >= 0; index -= 1) {
    if (others[index].group !== group) continue;
    insertAt = keys.indexOf(others[index].key) + 1;
    break;
  }
  keys.splice(insertAt, 0, key);
  commitOrder(keys);
}

/** 整体移动分组，position 为相对目标分组的位置。 */
function moveGroup(source, target, position) {
  const groups = groupEntries(orderedEntries());
  const from = groups.findIndex((item) => item.name === source);
  if (from < 0) return;
  const [moved] = groups.splice(from, 1);
  let to = groups.findIndex((item) => item.name === target);
  if (to < 0) to = groups.length;
  else if (position === "after") to += 1;
  groups.splice(to, 0, moved);
  commitOrder(groups.flatMap((group) => group.entries.map((entry) => entry.key)));
}

/* ------------------------------------------------------------------ 右侧参数面板 */

function buildIntControl(field, value) {
  const low = Number(field.min) || 0;
  const high = Number(field.max) || 100;
  const wrap = el("div", "field-int");
  const range = el("input");
  range.type = "range";
  range.min = String(low);
  range.max = String(high);
  range.value = String(value);
  const number = el("input");
  number.type = "number";
  number.min = String(low);
  number.max = String(high);
  number.value = String(value);

  const apply = (raw) => {
    const parsed = Math.round(Number(raw));
    if (!Number.isFinite(parsed)) return;
    const clamped = Math.min(high, Math.max(low, parsed));
    range.value = String(clamped);
    number.value = String(clamped);
    setAppearance(field.name, clamped);
  };
  range.addEventListener("input", () => apply(range.value));
  number.addEventListener("change", () => apply(number.value));
  wrap.append(range, number);
  return wrap;
}

function buildColorControl(field, value) {
  const wrap = el("div", "field-color");
  const picker = el("input");
  picker.type = "color";
  picker.value = toHexColor(value, field.default);
  const text = textInput(value, "#rrggbb、rgb() 或 (r,g,b)", (next) => {
    picker.value = toHexColor(next, picker.value);
    setAppearance(field.name, next);
  });
  picker.addEventListener("input", () => {
    text.value = picker.value;
    setAppearance(field.name, picker.value);
  });
  wrap.append(picker, text);
  return wrap;
}

/** 当前选中的配色方案键。 */
function paletteKey() {
  const value = model.appearance.palette || model.state.appearance.palette;
  return String(value || model.defaultPalette || "sky");
}

/** 当前选中的配色方案对象，找不到时返回 null。 */
function activePalette() {
  const key = paletteKey();
  return (model.palettes || []).find((item) => item.key === key) || null;
}

/**
 * 某字段的继承值：配色方案优先，其次插件配置兜底，最后是主题默认值。
 * 用户显式改过的值不走这里。
 */
function inheritedAppearance(name) {
  const palette = activePalette();
  const colors = palette && palette.colors ? palette.colors[name] : undefined;
  if (colors !== undefined) return colors;
  if (model.appearanceBase[name] !== undefined) return model.appearanceBase[name];
  const field = appearanceField(name);
  return field ? field.default : "";
}

function setAppearance(name, value) {
  const inherited = inheritedAppearance(name);
  model.appearance[name] = value;
  if (String(value) === String(inherited)) {
    delete model.state.appearance[name];
    delete model.appearance[name];
  } else {
    model.state.appearance[name] = value;
  }
  markDirty();
  schedulePreview();
}

/** 切换整套配色：清掉逐个改过的颜色，只保留方案键，再交给后端解析。 */
function setPalette(key) {
  const palette = (model.palettes || []).find((item) => item.key === key);
  if (!palette) return;
  model.state.appearance.palette = key;
  model.appearance.palette = key;
  for (const name of Object.keys(palette.colors || {})) {
    delete model.state.appearance[name];
    delete model.appearance[name];
  }
  markDirty();
  renderPanel();
  schedulePreview();
  toast(`已套用「${palette.name}」配色`);
}

function buildBoolControl(field, value) {
  const wrap = el("div", "field-bool");
  const state = el("span", "field-hint");
  const box = checkbox(Boolean(value), (checked) => {
    state.textContent = checked ? "已开启" : "已关闭";
    setAppearance(field.name, checked);
  });
  state.textContent = box.checked ? "已开启" : "已关闭";
  wrap.append(box, state);
  return wrap;
}

function buildField(field) {
  const value = appearanceValue(field.name);
  let control;
  if (field.kind === "int") control = buildIntControl(field, value);
  else if (field.kind === "bool") control = buildBoolControl(field, value);
  else if (field.kind === "color") control = buildColorControl(field, value);
  else control = textInput(value, "", (next) => setAppearance(field.name, next));

  let hint = "";
  if (field.name === "font_path") hint = `当前生效：${model.font}`;
  else if (field.name === "show_group_header") {
    hint = "关闭后不渲染分组标题条，所有条目连排成一组";
  }
  return fieldNode(field.label, control, hint);
}

/** 不在折叠面板里出现的项：主标题、副标题已提到页签顶部，标注改成了每条单独设置。 */
const PANEL_HIDDEN_FIELDS = new Set(["title", "subtitle", "feature_mark"]);

function buildSection(section) {
  const node = el("details", "section");
  node.open = true;
  node.append(el("summary", null, section.title));
  const body = el("div", "section-body");
  for (const field of section.fields) {
    if (PANEL_HIDDEN_FIELDS.has(field.name)) continue;
    body.append(buildField(field));
  }
  node.append(body);
  return node;
}

/** 按名字找外观字段描述，拿它的默认值。 */
function appearanceField(name) {
  for (const section of model.schema) {
    for (const field of section.fields) {
      if (field.name === name) return field;
    }
  }
  return null;
}

/** 外观项当前生效值：用户改过的优先，其次按配色方案与插件配置兜底。 */
function appearanceValue(name) {
  if (model.appearance[name] !== undefined) return model.appearance[name];
  return inheritedAppearance(name);
}

/** 页签顶部的两项固定文字：名字、副标题，改完即时进预览。 */
function renderCanvasHead() {
  const head = $("canvas-head");
  if (!head) return;
  head.replaceChildren();
  for (const [name, label, placeholder] of [
    ["title", "名字", ""],
    ["subtitle", "副标题", "留空则显示自动统计的条数"],
  ]) {
    head.append(
      fieldNode(
        label,
        textInput(appearanceValue(name), placeholder, (next) =>
          setAppearance(name, next),
        ),
      ),
    );
  }
}

/** 输出配置段：enabled（勾选的模块）+ settings（每个模块自己的值）。 */
function outputState() {
  model.state.output = model.state.output || {};
  return model.state.output;
}

/** 当前勾选的输出模块列表（顺序即发送顺序）。 */
function outputSelection() {
  const state = outputState();
  const list = state.enabled;
  if (Array.isArray(list)) return list.slice();
  const legacy = String(state.selected || "");
  return legacy ? [legacy] : [];
}

function isOutputEnabled(key) {
  return outputSelection().includes(key);
}

/** 勾选/取消一个输出模块；勾几个就发几个。 */
function toggleOutput(key, checked) {
  const current = outputSelection();
  const next = checked
    ? (current.includes(key) ? current : [...current, key])
    : current.filter((item) => item !== key);
  outputState().enabled = next;
  delete outputState().selected;
  markDirty();
  if (String(model.tab).startsWith("output:")) renderModuleView();
  renderRailCounts();
  renderPreviewLabel();
  schedulePreview();
}

function outputSettings(key) {
  const all = outputState().settings || {};
  return all[key] || {};
}

function setOutputSetting(key, name, value) {
  const state = outputState();
  state.settings = state.settings || {};
  state.settings[key] = state.settings[key] || {};
  const settings = state.settings[key];
  settings[name] = value;
  // 记下用户亲手改过的字段名：后端靠它区分「主动选了默认色」与「系统补的默认值」。
  if (!Array.isArray(settings._touched)) settings._touched = [];
  if (!settings._touched.includes(name)) settings._touched.push(name);
  markDirty();
  schedulePreview();
}

/** 按 config.json 的字段类型渲染一个控件。 */
function outputFieldNode(key, field) {
  const saved = outputSettings(key);
  const value = saved[field.name] !== undefined ? saved[field.name] : field.default;
  let control;

  if (field.type === "bool") {
    control = checkbox(Boolean(value), (checked) =>
      setOutputSetting(key, field.name, checked),
    );
  } else if (field.type === "select" || field.type === "multi") {
    control = el("select");
    if (field.type === "multi") control.multiple = true;
    const chosen = new Set(
      (field.type === "multi" ? value || [] : [value]).map(String),
    );
    for (const option of field.options || []) {
      const opt = el("option", null, option.label ?? option.value ?? option);
      opt.value = option.value ?? option;
      if (chosen.has(String(opt.value))) opt.selected = true;
      control.append(opt);
    }
    control.addEventListener("change", () => {
      const next =
        field.type === "multi"
          ? Array.from(control.selectedOptions).map((o) => o.value)
          : control.value;
      setOutputSetting(key, field.name, next);
    });
  } else if (field.type === "text") {
    control = textArea(value, field.placeholder || "");
    control.addEventListener("input", () =>
      setOutputSetting(key, field.name, control.value),
    );
  } else if (field.type === "int" || field.type === "float") {
    control = numberInput(
      value === undefined || value === null ? 0 : value,
      field.min === undefined ? -999999 : field.min,
      field.max === undefined ? 999999 : field.max,
      (next) => setOutputSetting(key, field.name, next),
    );
  } else if (field.type === "color") {
    control = el("input");
    control.type = "color";
    control.value = /^#[0-9a-f]{6}$/i.test(String(value)) ? value : "#ffffff";
    control.addEventListener("input", () =>
      setOutputSetting(key, field.name, control.value),
    );
  } else {
    control = textInput(value, field.placeholder || "", (next) =>
      setOutputSetting(key, field.name, next),
    );
  }
  return fieldNode(field.label || field.name, control, field.hint || "");
}

/** 「输出」页：每个模块一张卡片，勾选框控制是否发送，可多选。 */
/** 左侧导航上的数量角标。 */
/** 各输出模块的导航图标。 */
const OUTPUT_ICONS = {
  image: "◈",
  text: "≡",
  button: "▤",
};

/** 左栏导航：条目、状态，然后是每个输出模块自己的入口。 */
function renderRailCounts() {
  const count = $("rail-entry-count");
  if (count) count.textContent = String(orderedEntries().length);

  const box = $("rail-outputs");
  if (!box) return;
  box.replaceChildren();
  for (const item of model.outputs || []) {
    const btn = el("button", "rail-item");
    btn.type = "button";
    btn.append(el("span", "rail-icon", OUTPUT_ICONS[item.key] || "◇"));
    btn.append(el("span", "rail-label", item.label || item.key));
    if (isOutputEnabled(item.key)) {
      const dot = el("span", "rail-count", "✓");
      btn.append(dot);
    }
    if (model.tab === `output:${item.key}`) btn.classList.add("is-active");
    btn.addEventListener("click", () => setTab(`output:${item.key}`));
    box.append(btn);
  }
}

/** 预览区底部显示当前走哪个输出。 */
function renderPreviewLabel() {
  const node = $("preview-output");
  if (!node) return;
  const keys = outputSelection();
  if (!keys.length) {
    node.textContent = "输出：未勾选（发送时回落到第一个）";
    return;
  }
  const labels = keys.map((k) => {
    const item = (model.outputs || []).find((i) => i.key === k);
    return item ? item.label || item.key : k;
  });
  node.textContent = "输出：" + labels.join(" + ");
}

/** 模块自己的页面：标题 + 勾选开关 + 它 config.json 里的全部设置。 */
function renderModuleView() {
  const host = $("module-body");
  if (!host) return;
  host.replaceChildren();

  const key = String(model.tab).slice("output:".length);
  const item = (model.outputs || []).find((o) => o.key === key);
  if (!item) {
    host.append(el("div", "empty-hint", "这个输出模块已不存在。"));
    return;
  }

  $("module-title").textContent = item.label || item.key;
  $("module-desc").textContent = item.description || "";

  // 顶部：是否参与发送 + 独立页链接
  const head = el("div", "module-head");
  const toggleWrap = el("label", "module-toggle");
  toggleWrap.append(checkbox(isOutputEnabled(item.key), (next) => toggleOutput(item.key, next)));
  toggleWrap.append(el("span", null, isOutputEnabled(item.key) ? "参与发送" : "未启用"));
  head.append(toggleWrap);
  if (item.page) {
    const link = el("a", "btn tiny", "独立页面");
    link.href = item.page;
    link.target = "_blank";
    link.rel = "noopener";
    head.append(link);
  }
  host.append(head);

  // 配色方案（config.json 里带 palettes 时才有）
  const paletteSection = buildModulePalette(item);
  if (paletteSection) host.append(paletteSection);

  // 按 group 折叠分区
  for (const section of groupModuleFields(item)) {
    const node = el("details", "section");
    node.open = true;
    node.append(el("summary", null, section.title));
    const body = el("div", "section-body");
    for (const field of section.fields) body.append(outputFieldNode(item.key, field));
    node.append(body);
    host.append(node);
  }

  if (!(item.fields || []).length) {
    host.append(el("div", "field-hint", "这个输出没有可调设置项。"));
  }
}

/** 按 field.group 折叠成分区；没有 group 的归到「基本」。 */
function groupModuleFields(item) {
  const order = [];
  const map = new Map();
  for (const field of item.fields || []) {
    const title = field.group || "基本";
    if (!map.has(title)) {
      map.set(title, []);
      order.push(title);
    }
    map.get(title).push(field);
  }
  return order.map((title) => ({ title, fields: map.get(title) }));
}

/** 应用整套配色：清掉该方案覆盖的颜色字段。 */
function applyModulePalette(key, palette) {
  const state = outputState();
  state.settings = state.settings || {};
  state.settings[key] = state.settings[key] || {};
  const settings = state.settings[key];
  settings.palette = palette.key;
  // 只写 palette 不够：模块页把每个颜色字段也存进了 settings，
  // 后端先用方案铺底再逐项覆盖，旧颜色会把整套方案盖回去。
  for (const name of Object.keys(palette.colors || {})) {
    delete settings[name];
    const index = (settings._touched || []).indexOf(name);
    if (index >= 0) settings._touched.splice(index, 1);
  }
  markDirty();
}

/** 模块自带配色方案时渲染成可点选卡片。 */
function buildModulePalette(item) {
  const palettes = item.palettes || [];
  if (!palettes.length) return null;

  const node = el("details", "section");
  node.open = true;
  node.append(el("summary", null, "配色方案"));
  const body = el("div", "section-body");

  const current = String(outputSettings(item.key).palette || item.default_palette || "");
  const grid = el("div", "palette-grid");
  for (const palette of palettes) {
    const card = el("button", palette.key === current ? "palette-card is-active" : "palette-card");
    card.type = "button";
    const dots = el("div", "palette-swatches");
    for (const value of Object.values(palette.colors || {}).slice(0, 4)) {
      const dot = el("span", "palette-dot");
      dot.style.background = value;
      dots.append(dot);
    }
    card.append(dots);
    card.append(el("span", "palette-name", palette.name || palette.key));
    card.addEventListener("click", () => {
      applyModulePalette(item.key, palette);
      renderModuleView();
      schedulePreview();
    });
    grid.append(card);
  }
  body.append(grid);
  body.append(el("div", "field-hint", "点选即成套替换颜色；单独改过的颜色会被重置。"));
  node.append(body);
  return node;
}

/** 「状态」页：运行环境与当前选择。 */
function renderStatusPanel() {
  const panel = $("status-panel");
  if (!panel) return;
  panel.replaceChildren();

  const currentList = outputSelection();
  const currentLabels = currentList.map((k) => {
    const item = (model.outputs || []).find((i) => i.key === k);
    return item ? item.label || item.key : k;
  });
  const rows = [
    ["AstrBot 版本", model.options.version || "未知"],
    ["勾选的输出", currentLabels.length ? currentLabels.join(" + ") : "未勾选（回落到第一个）"],
    ["已注册输出", (model.outputs || []).map((i) => i.label || i.key).join("、") || "无"],
    ["条目总数", String(orderedEntries().length)],
    ["已隐藏", String((model.state.hidden || []).length)],
    ["自定义条目", String((model.state.custom || []).length)],
    ["权限过滤", model.options.filter_by_permission ? "开启" : "关闭"],
    ["内置指令纳入", model.options.show_builtin_commands ? "是" : "否"],
    ["接管内置 /help", model.options.block_builtin_help ? "是" : "否"],
    ["AI 模型", model.options.ai_provider || "当前默认对话模型"],
    ["插件黑名单", (model.options.ignored_plugins || []).join("、") || "无"],
    ["字体", model.font || "内置"],
  ];

  const grid = el("div", "status-grid");
  for (const [key, value] of rows) {
    const cell = el("div", "status-cell");
    cell.append(el("span", "k", key));
    cell.append(el("span", "v", value));
    grid.append(cell);
  }
  panel.append(grid);
}

/** 单个输出模块卡片：标题行点击切换，展开显示它自己的设置。 */
/** 「状态」页：运行环境与当前选择。 */
/** 顶部「切换输出方式」下拉：与「帮助输出」页签里的选择是同一份数据。 */
/** 左侧导航上的数量角标。 */
/** 预览区底部显示当前走哪个输出。 */
/** 单个输出模块卡片：标题行点击切换，展开显示它自己的设置。 */
/** 「状态」页：运行环境与当前选择。 */
/** 单个输出模块卡片：标题行点击切换，展开显示它自己的设置。 */
/** 「状态」页：运行环境与当前选择。 */
function buildInfoSection() {
  const node = el("details", "section");
  node.open = false;
  node.append(el("summary", null, "当前设置"));
  const body = el("div", "section-body");
  body.append(
    fieldNode(
      "权限过滤",
      el(
        "div",
        "field-hint",
        model.options.filter_by_permission
          ? "聊天输出时按发送者权限过滤（插件配置）"
          : "聊天输出不做权限过滤（插件配置）",
      ),
    ),
    fieldNode(
      "插件黑名单",
      el(
        "div",
        "field-hint",
        (model.options.ignored_plugins || []).length
          ? `不参与扫描与挖掘：${(model.options.ignored_plugins || []).join("、")}（插件配置）`
          : "没有排除任何插件（插件配置）",
      ),
    ),
    fieldNode(
      "AI 模型",
      el(
        "div",
        "field-hint",
        model.options.ai_provider || "使用当前默认对话模型",
      ),
    ),
  );
  node.append(body);
  return node;
}

/** 配色方案选择区：一张卡片一套方案，点一下整套换掉。 */
function buildPaletteSection() {
  const palettes = model.palettes || [];
  if (!palettes.length) return null;

  const node = el("details", "section palette-section");
  node.open = true;
  node.append(el("summary", null, "配色方案"));

  const grid = el("div", "palette-grid");
  const current = paletteKey();
  for (const palette of palettes) {
    const colors = palette.colors || {};
    const card = button("", "palette-card", () => setPalette(palette.key));
    card.classList.toggle("is-active", palette.key === current);
    card.title = palette.hint || "";

    const swatch = el("span", "palette-swatch");
    swatch.style.background = `linear-gradient(160deg, ${colors.bg_top || "#ffffff"}, ${
      colors.bg_bottom || "#ffffff"
    })`;
    for (const name of ["card_bg", "cmd_color", "desc_color", "cmd_accent"]) {
      const dot = el("span", "palette-dot");
      dot.style.background = colors[name] || "transparent";
      swatch.append(dot);
    }

    card.append(swatch, el("span", "palette-name", palette.name));
    grid.append(card);
  }

  const body = el("div", "section-body");
  body.append(
    grid,
    el(
      "div",
      "field-hint",
      "点选即整套替换下面的颜色；单独改过的颜色会被重置，方案本身不受影响",
    ),
  );
  node.append(body);
  return node;
}

function renderPanel() {
  const panel = $("panel");
  if (!panel) return;
  panel.replaceChildren();
  const paletteSection = buildPaletteSection();
  if (paletteSection) panel.append(paletteSection);
  for (const section of model.schema) panel.append(buildSection(section));
  panel.append(buildInfoSection());
}

/* ------------------------------------------------------------------ 页签与布局 */

function setTab(tab) {
  if (model.tab === tab) return;
  model.tab = tab;
  renderTabs();
  // 预览跟随当前模块：切到图片看图、切到文字看文本
  renderPreviewLabel();
  renderPreview();
  markDirty();
}


/** 同步左栏页签与左右互换状态；两者都会随配置一起保存。 */
function renderTabs() {
  const tabs = ["content", "status", "canvas"];
  for (const tab of tabs) {
    const btn = $(`tab-btn-${tab}`);
    const view = $(`tab-${tab}`);
    if (btn) btn.classList.toggle("is-active", model.tab === tab);
    if (view) view.classList.toggle("is-hidden", model.tab !== tab);
  }
  // 模块页：同一个容器复用，按 model.tab 渲染对应模块
  const moduleView = $("tab-module");
  const isModule = String(model.tab).startsWith("output:");
  if (moduleView) moduleView.classList.toggle("is-hidden", !isModule);
  $("tab-canvas") && $("tab-canvas").classList.add("is-hidden");
  if (isModule) renderModuleView();
  renderPreview();
  renderRailCounts();
}

/* ------------------------------------------------------------------ 预览 */

/** 预览请求体：带上当前所在模块的 key，后端就只跑那个模块。 */
function previewBody() {
  const tab = String(model.tab || "");
  const key = tab.startsWith("output:") ? tab.slice("output:".length) : "";
  return { state: collectState(), output: key };
}

/** 拉一次预览数据；模块自带预览页时只推消息、不打后端。 */
async function refreshPreview() {
  clearTimeout(model.previewTimer);

  // 模块自己画预览：数据仍由父窗口取（iframe 里的 fetch 拿不到鉴权）
  const frameUrl = currentPreviewFrame();
  if (frameUrl) {
    const sequence = (model.previewSeq += 1);
    $("preview-meta").textContent = "生成中…";
    try {
      const result = await bridge.apiPost("preview", previewBody());
      if (sequence !== model.previewSeq) return;
      model.previewImage = result.image || "";
      model.previewText = result.text || "";
      model.autoText = result.auto_text || "";
      model.previewError = "";
      $("preview-meta").textContent = `${result.count} 条 · ${result.groups} 组 · 图片 ${formatBytes(
        result.bytes,
      )} · 文本 ${model.previewText.length} 字`;
      // 推完整结果：模块自定义字段（如 button）由它自己的预览页解读
      pushPreviewData(frameUrl, { ...result, state: collectState() });
      renderPreview();
    } catch (error) {
      if (sequence !== model.previewSeq) return;
      $("preview-meta").textContent = "预览失败";
      pushPreviewData(frameUrl, { state: collectState() });
      renderPreview();
    }
    return;
  }

  const sequence = (model.previewSeq += 1);
  const meta = $("preview-meta");
  meta.textContent = "生成中…";
  try {
    const result = await bridge.apiPost("preview", previewBody());
    if (sequence !== model.previewSeq) return;
    model.previewImage = result.image || "";
    model.previewText = result.text || "";
    model.autoText = result.auto_text || "";
    model.previewExtra = result;
    model.previewError = "";
    meta.textContent = `${result.count} 条 · ${result.groups} 组 · 图片 ${formatBytes(
      result.bytes,
    )} · 文本 ${model.previewText.length} 字`;
    renderPreview();
  } catch (error) {
    if (sequence !== model.previewSeq) return;
    model.previewImage = "";
    model.previewText = "";
    model.previewError = `预览失败：${error.message}`;
    meta.textContent = "预览失败";
    renderPreview();
  }
}

function schedulePreview() {
  if (!model.autoPreview) return;
  clearTimeout(model.previewTimer);
  model.previewTimer = setTimeout(refreshPreview, PREVIEW_DELAY);
}

/** 取回模块预览页的 HTML 并写进 iframe。
 *
 * 不能直接给 iframe 设 src：扩展接口要求桥接鉴权头，浏览器导航过去会被 401。
 */
async function loadPreviewFrame() {
  const key = String(model.tab || "").slice("output:".length);
  const frame = $("preview-frame");
  if (!frame || !key) return;
  if (frame.dataset.loadedFor === key && frame.srcdoc) return;
  try {
    const result = await bridge.apiPost("output/preview-html", { key });
    const html = (result && result.html) || "";
    if (!html) {
      frame.dataset.loadedFor = "";
      frame.srcdoc = "";
      return;
    }
    frame.dataset.loadedFor = key;
    frame.srcdoc = html;
  } catch (error) {
    frame.srcdoc =
      "<body style=\"font:13px sans-serif;padding:20px;color:#6b7787\">" +
      "预览页加载失败：" + error.message + "</body>";
  }
}

/** 把预览数据推给模块自带的预览页（iframe 无法自己请求扩展接口）。 */
function pushPreviewData(frameUrl, data) {
  const frame = $("preview-frame");
  if (!frame || !frame.contentWindow) return;
  const key = String(model.tab || "").slice("output:".length);
  frame.contentWindow.postMessage(
    { type: "help-page:preview-data", module: key, data },
    "*",
  );
}

/** 预览该显示哪一种：优先跟随当前模块，其次手选。 */
function currentPreviewMode() {
  const tab = String(model.tab || "");
  if (tab.startsWith("output:")) {
    const key = tab.slice("output:".length);
    if (key === "text") return "text";
    if (key === "image") return "image";
  }
  return model.previewMode || "image";
}

/** 当前模块是否自带预览页。 */
function currentPreviewFrame() {
  const tab = String(model.tab || "");
  if (!tab.startsWith("output:")) return "";
  const key = tab.slice("output:".length);
  const item = (model.outputs || []).find((o) => o.key === key);
  return (item && item.preview) || "";
}

function setPreviewMode(mode) {
  model.previewMode = mode === "text" ? "text" : "image";
  renderPreview();
}

/** 模块没写预览页、也没返回图片或文本时的兜底提示。
 *
 * 有自定义字段说明它本想自己画，提示去写 preview/index.html；
 * 什么常见字段都没有则是最普通的空状态。
 */
function fallbackPreviewHint(extra) {
  const skip = new Set([
    "image",
    "text",
    "auto_text",
    "bytes",
    "count",
    "groups",
    "state",
    "subtitle",
  ]);
  const keys = Object.keys(extra || {}).filter((key) => !skip.has(key));
  if (keys.length) {
    return `这个输出返回了自定义数据（${keys.join("、")}），可以在模块目录写 preview/index.html 自定义显示。`;
  }
  return "点击「刷新预览」生成预览";
}

function renderPreview() {
  const frame = $("preview-frame");
  const image = $("preview-img");
  const text = $("preview-text");
  const empty = $("preview-empty");
  const frameUrl = currentPreviewFrame();

  // 模块自带的预览页优先：HTML 由桥接接口取回，用 srcdoc 注入
  const body = $("preview-body");
  if (body) body.classList.toggle("has-frame", Boolean(frameUrl));
  if (frame) {
    frame.hidden = !frameUrl;
    if (frameUrl) loadPreviewFrame();
  }
  if (frameUrl) {
    if (image) image.hidden = true;
    if (text) text.hidden = true;
    if (empty) empty.hidden = true;
    $("preview-modes") && ($("preview-modes").hidden = true);
    return;
  }
  $("preview-modes") && ($("preview-modes").hidden = false);

  const mode = currentPreviewMode();
  const imageMode = mode === "image";
  $("preview-mode-image") && $("preview-mode-image").classList.toggle("is-active", imageMode);
  $("preview-mode-text") && $("preview-mode-text").classList.toggle("is-active", !imageMode);

  const hasImage = Boolean(model.previewImage);
  const hasText = Boolean(model.previewText);

  if (image) {
    image.hidden = !imageMode || !hasImage;
    if (hasImage) image.src = model.previewImage;
  }
  if (text) {
    text.hidden = imageMode || !hasText;
    text.textContent = hasText ? model.previewText : "";
  }

  const has = imageMode ? hasImage : hasText;
  if (empty) {
    empty.hidden = has;
    if (!has) empty.textContent = model.previewError || fallbackPreviewHint(model.previewExtra);
  }
}

/* ------------------------------------------------------------------ 弹窗 */

let modalConfirm = null;

function openModal(options) {
  $("modal-title").textContent = options.title;
  const body = $("modal-body");
  body.replaceChildren();
  if (options.body) body.append(options.body);
  $("modal-note").textContent = options.note || "";
  $("modal-ok").textContent = options.okLabel || "确定";
  $("modal-ok").hidden = !options.onConfirm;
  $("modal-box").classList.toggle("wide", Boolean(options.wide));
  modalConfirm = options.onConfirm || null;
  $("modal").classList.remove("is-hidden");
}

function closeModal() {
  $("modal").classList.add("is-hidden");
  $("modal-body").replaceChildren();
  modalConfirm = null;
}

function optionSelect(options, labels, value, onChange) {
  const select = el("select");
  options.forEach((name, index) => {
    const option = el("option", null, labels[index]);
    option.value = name;
    if (name === value) option.selected = true;
    select.append(option);
  });
  select.addEventListener("change", () => onChange(select.value));
  return select;
}

function permissionSelect(value) {
  const select = el("select");
  for (const name of PERMISSIONS) {
    const option = el("option", null, PERMISSION_LABELS[name]);
    option.value = name;
    if (name === value) option.selected = true;
    select.append(option);
  }
  return select;
}

function kindSelect(value) {
  const select = el("select");
  for (const name of KINDS) {
    const option = el("option", null, KIND_LABELS[name]);
    option.value = name;
    if (name === value) option.selected = true;
    select.append(option);
  }
  return select;
}

function openEntryEditor(entry) {
  const isCustom = entry.source === "custom";
  const body = el("div");
  // 别名和主指令共用这一个输入框：预填时把已有别名一起写进来，保存时再拆回两段
  const nameInput = textInput(entryTriggers(entry).join(" "));
  const groupInput = textInput(entry.group);
  const descArea = textArea(entry.description, "显示在条目下方的注释");
  const kindField = kindSelect(entry.kind || "command");
  // 标注逐条设置：预填当前生效值，清空就表示这一条不要标注
  const markInput = textInput(entryMark(entry));
  bindMarkDefault(markInput, kindField);
  let permSelect = null;

  // 帮助图里展示的就是这个字段：自动扫描的条目默认填真实指令，改了只影响展示。
  const commandHint = entry.real
    ? `实际指令：/${entry.real}（改这里只影响帮助图展示，不会改动插件）`
    : "自定义条目没有真实指令，这里就是它在帮助图里的名称";
  body.append(
    fieldNode(
      "指令",
      nameInput,
      `${commandHint}。写多个用 / 或空格分隔，第一个作主指令，其余自动进别名；按钮模式直接用这个显示名当按钮文字（QQ 键盘上限 10 字符，太长请改短）`,
    ),
  );
  body.append(fieldNode("类型", kindField, featureKindHint()));
  body.append(fieldNode("标注", markInput, markHint(entry)));
  if (isCustom) {
    const custom = model.state.custom.find((item) => item.id === entry.key) || {};
    permSelect = permissionSelect(custom.permission || "everyone");
    body.append(fieldNode("权限", permSelect));
  }
  body.append(fieldNode("分组", groupInput), fieldNode("注释", descArea));

  openModal({
    title: isCustom ? "编辑自定义条目" : "编辑条目",
    body,
    okLabel: "保存",
    onConfirm: () => {
      const parsed = parseCommandInput(nameInput.value);
      if (!parsed.command) {
        toast("指令不能为空");
        return;
      }
      applyEntryEdit(entry, {
        command: parsed.command,
        aliases: parsed.aliases,
        group: groupInput.value.trim() || entry.group,
        description: descArea.value,
        kind: kindField.value,
        mark: markOverride(markInput.value, { kind: kindField.value }),
        permission: permSelect ? permSelect.value : null,
      });
      closeModal();
      afterChange();
    },
  });
}

function applyEntryEdit(entry, values) {
  const key = entry.key;
  if (entry.source === "custom") {
    const custom = model.state.custom.find((item) => item.id === key);
    if (!custom) return;
    custom.command = values.command;
    custom.group = values.group;
    custom.description = values.description;
    custom.kind = values.kind;
    custom.aliases = values.aliases;
    if (values.permission) custom.permission = values.permission;
    if (values.mark === null) delete custom.mark;
    else custom.mark = values.mark;
    delete model.state.overrides[key];
    return;
  }

  const original = model.scanned.find((item) => item.key === key) || {};
  const override = {};
  if (values.command && values.command !== original.command) {
    override.command = values.command;
  }
  if (values.group && values.group !== original.group) {
    override.group = values.group;
  }
  if (values.description !== (original.description || "")) {
    override.description = values.description;
  }
  if (values.kind && values.kind !== (original.kind || "command")) {
    override.kind = values.kind;
  }
  if (values.aliases.join(" ") !== (original.aliases || []).join(" ")) {
    override.aliases = values.aliases;
  }
  // 只有单独设过的条目才写 mark：写成 null 表示跟随默认，写空串才是这条不标注
  if (values.mark !== null) override.mark = values.mark;
  if (Object.keys(override).length) model.state.overrides[key] = override;
  else delete model.state.overrides[key];
}

function openCustomCreator() {
  const body = el("div");
  const groupInput = textInput("自定义", "所属分组，如 娱乐");
  const commandInput = textInput("", "帮助图里展示的触发词，如 签到 或 签到/打卡");
  const kindField = kindSelect("command");
  const permSelect = permissionSelect("everyone");
  const descArea = textArea("", "显示在条目下方的注释");
  // 预填当前类型的默认标注，不动它就等于跟随默认，存盘时不会多写这段
  const markInput = textInput(markDefaultForKind("command"));
  bindMarkDefault(markInput, kindField);
  body.append(
    fieldNode("分组", groupInput),
    fieldNode(
      "指令",
      commandInput,
      "帮助图里展示的触发词，填插件实际支持的指令；别名也写在这里，用 / 或空格分隔，第一个作主指令，其余自动进别名",
    ),
    fieldNode("类型", kindField, featureKindHint()),
    fieldNode("标注", markInput, markHint(null)),
    fieldNode("权限", permSelect),
    fieldNode("注释", descArea),
  );

  openModal({
    title: "新增自定义条目",
    body,
    okLabel: "添加",
    onConfirm: () => {
      const parsed = parseCommandInput(commandInput.value);
      if (!parsed.command) {
        toast("指令不能为空");
        return;
      }
      const item = {
        id: `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
        group: groupInput.value.trim() || "自定义",
        command: parsed.command,
        aliases: parsed.aliases,
        description: descArea.value,
        permission: permSelect.value,
        kind: kindField.value,
      };
      const mark = markOverride(markInput.value, { kind: kindField.value });
      if (mark !== null) item.mark = mark;
      model.state.custom.push(item);
      closeModal();
      afterChange();
    },
  });
}

/** 「不展示的条目」弹窗：查看、编辑、恢复或彻底删除被隐藏的条目。
 *
 * 扫描来的条目只能恢复（来源在插件里，删不掉）；自定义条目（含 AI 挖掘加入的）
 * 可以在这里彻底删除。
 */
function openTrash() {
  const hidden = model.state.hidden;
  if (!hidden.length) {
    toast("没有不展示的条目");
    return;
  }

  // 必须用 buildEntries(true)：默认的 buildEntries() 会跳过隐藏项，而这里要的正是隐藏项
  const all = buildEntries(true);
  const body = el("div");
  const customKeys = [];

  for (const key of hidden) {
    const entry = all.find((item) => item.key === key);
    const custom = model.state.custom.find((item) => item.id === key);
    const node = el("div", "candidate");
    const main = el("div", "candidate-main");
    const title = el("div", "row-title");
    const triggers = entry ? entryTriggers(entry) : [key];
    const kind = (entry && entry.kind) || "command";
    const cmd = el("span", "cmd");
    if (kind === "feature") {
      cmd.append(document.createTextNode(triggers.join("、")));
    } else {
      triggers.forEach((trigger, index) => {
        if (index) cmd.append(el("span", "sep", "、"));
        cmd.append(el("span", "slash", "/"), document.createTextNode(trigger));
      });
    }
    title.append(cmd);
    title.append(
      chip(custom ? "自定义" : entry ? entry.group || "扫描条目" : "已卸载"),
    );
    const mark = markChip(entry);
    if (mark) title.append(mark);
    main.append(title);
    main.append(
      el(
        "div",
        "row-desc",
        entry
          ? entry.description || "（无说明）"
          : "（该条目已不在扫描结果中）",
      ),
    );

    const tools = el("div", "row-tools");
    if (entry) {
      tools.append(button("编辑", "btn ghost", () => openEntryEditor(entry)));
    }
    tools.append(
      button("恢复", "btn ghost", () => {
        restoreEntry(key);
        closeModal();
      }),
    );
    if (custom) {
      customKeys.push(key);
      tools.append(
        button("删除", "btn ghost danger", () => {
          closeModal();
          removeCustomEntry(key);
        }),
      );
    }
    node.append(main, tools);
    body.append(node);
  }

  const note = customKeys.length
    ? "扫描来的条目只能恢复；自定义条目可以彻底删除"
    : "扫描来的条目来源在插件里，只能恢复";

  openModal({
    title: `不展示的条目（${hidden.length} 条）`,
    body,
    note,
    okLabel: "全部恢复",
    wide: true,
    onConfirm: () => {
      for (const key of hidden.slice()) restoreEntry(key);
      closeModal();
    },
  });
}

/* ------------------------------------------------------------------ AI */

function openMineModal() {
  let mode = "candidates";
  let rows = [];

  const action = button("开始查找", "btn tiny accent", () => runMineSearch(render));
  const pileBtn = button("废弃堆 (0)", "btn tiny", () => {
    mode = mode === "dismissed" ? "candidates" : "dismissed";
    render();
  });
  const dumpBtn = button("全部废弃", "btn tiny danger", () => dismissAll());
  const clearPileBtn = button("清空废弃堆", "btn tiny danger", () => clearPile());
  const status = el("span", "mine-status");
  const bar = el("div", "mine-bar");
  bar.append(action, pileBtn, dumpBtn, clearPileBtn, status);

  const listWrap = el("div", "mine-list");
  const body = el("div");
  body.append(bar, listWrap);

  /** 把一条候选直接丢进废弃堆：不用先勾选，也不会顺手把别的条目加进帮助。 */
  function dismissCandidate(id) {
    const index = model.state.mining.findIndex((item) => item.id === id);
    if (index < 0) return;
    const [record] = model.state.mining.splice(index, 1);
    if (!model.state.dismissed.some((item) => item.id === record.id)) {
      model.state.dismissed.push({ ...record, at: new Date().toISOString() });
    }
    markDirty();
    persistState();
    render();
    toast(`「${record.command}」已进废弃堆，下次挖掘不再出现`);
  }

  /** 一次把当前候选全部废弃，适合「这一批全是噪声」的情况。 */
  function dismissAll() {
    if (!model.state.mining.length) return;
    const count = model.state.mining.length;
    const now = new Date().toISOString();
    for (const record of model.state.mining) {
      if (!model.state.dismissed.some((item) => item.id === record.id)) {
        model.state.dismissed.push({ ...record, at: now });
      }
    }
    model.state.mining = [];
    markDirty();
    persistState();
    render();
    toast(`${count} 条候选已全部进废弃堆`);
  }

  /** 清空废弃堆：这些候选会在下次挖掘时重新出现，方便重新判断。 */
  function clearPile() {
    const count = model.state.dismissed.length;
    if (!count) return;
    model.state.dismissed = [];
    markDirty();
    persistState();
    render();
    toast(`已清空废弃堆（${count} 条），下次挖掘会重新出现`);
  }

  /** 把勾选的单条直接加入自定义条目，不必等整批处理。 */
  function addSingle(row) {
    const parsed = parseCommandInput(row.commandInput.value);
    if (!parsed.command) {
      toast("请先填写触发词再点「加入」");
      return;
    }
    model.state.custom.push(
      buildCustomFromCandidate(
        row.candidate,
        parsed,
        row.groupInput.value,
        row.descArea.value,
      ),
    );
    model.state.mining = model.state.mining.filter(
      (item) => item.id !== row.candidate.id,
    );
    markDirty();
    persistState();
    render();
    toast(`已加入「${parsed.command}」`);
  }

  /** 候选列表：勾选的加入自定义条目，未勾选的进废弃堆。 */
  function renderCandidates() {
    const mining = model.state.mining;
    if (!mining.length) {
      listWrap.append(
        el(
          "div",
          "mine-empty",
          model.state.mine_meta.at
            ? "上次的结果已经处理完了，点「再次查找」重新扫一遍。"
            : "还没有挖掘结果。点上面的「开始查找」，让 AI 扫一遍未注册、但能直接响应用户消息的功能。",
        ),
      );
      return;
    }

    const existing = new Set(
      [
        ...model.scanned.map((item) => item.command),
        ...model.state.custom.map((item) => item.command),
      ].map((name) => String(name || "").toLowerCase()),
    );

    for (const candidate of mining) {
      const feature = candidate.kind === "feature";
      const node = el("div", "candidate");
      const taken = existing.has(String(candidate.command || "").toLowerCase());
      // 非指令功能与重名条目默认不勾选，避免把内部钩子混进帮助页
      const pick = checkbox(!feature && !taken, null);
      const main = el("div", "candidate-main");

      const title = el("div", "row-title");
      title.append(chip(candidate.plugin || "未知插件"));
      title.append(
        chip(feature ? defaultFeatureMark() || "非指令" : "指令", feature ? "feature" : "custom"),
      );
      title.append(
        chip(
          CONFIDENCE_LABELS[candidate.confidence] || candidate.confidence || "待确认",
          candidate.confidence === "high"
            ? "conf-high"
            : candidate.confidence === "low"
              ? "conf-low"
              : "",
        ),
      );
      if (taken) title.append(chip("与现有条目重名", "perm"));
      main.append(title);

      const source = candidate.condition
        ? `来自 if：${candidate.condition}`
        : candidate.regex
          ? `匹配 ${candidate.regex}`
          : "";
      if (source) main.append(el("div", "row-desc", source));
      if (candidate.comment) {
        main.append(el("div", "row-desc", `源码注释：${candidate.comment}`));
      }

      const commandInput = textInput(
        entryTriggers(candidate).join(" "),
        "帮助图里展示的触发词",
      );
      const groupInput = textInput(candidate.group || candidate.plugin, "分组");
      const descArea = textArea(candidate.description, "显示在条目下方的注释");
      main.append(
        fieldNode(
          "指令",
          commandInput,
          "默认取自源码里的 if 条件或注释，可自行修正成实际指令；别名也写在这里，用 / 或空格分隔，第一个作主指令，其余自动进别名",
        ),
        fieldNode("分组", groupInput),
        fieldNode("注释", descArea),
      );
      const row = { candidate, pick, commandInput, groupInput, descArea };
      const tools = el("div", "candidate-tools");
      tools.append(
        button("加入", "btn tiny accent", () => addSingle(row)),
        button("废弃", "btn tiny ghost danger", () => dismissCandidate(candidate.id)),
      );
      main.append(tools);
      node.append(pick, main);
      listWrap.append(node);
      rows.push(row);
    }
  }

  /** 废弃堆：被否决过的候选，下次挖掘不再出现；也可以恢复成候选重新确认。 */
  function renderDismissed() {
    const pile = model.state.dismissed;
    if (!pile.length) {
      listWrap.append(el("div", "mine-empty", "废弃堆是空的。"));
      return;
    }
    for (const item of pile) {
      const feature = item.kind === "feature";
      const node = el("div", "candidate");
      const main = el("div", "candidate-main");
      const title = el("div", "row-title");
      const triggers = entryTriggers(item);
      const cmd = el("span", "cmd");
      if (feature) {
        cmd.append(document.createTextNode(triggers.join("、")));
      } else {
        triggers.forEach((trigger, index) => {
          if (index) cmd.append(el("span", "sep", "、"));
          cmd.append(el("span", "slash", "/"), document.createTextNode(trigger));
        });
      }
      title.append(cmd);
      title.append(chip(item.plugin || "未知插件"));
      const mark = markChip(item);
      if (mark) title.append(mark);
      if (item.at) title.append(chip(formatTime(item.at)));
      main.append(title);
      main.append(
        el("div", "row-desc", item.description || item.condition || "（无说明）"),
      );

      const tools = el("div", "row-tools");
      tools.append(
        button("恢复为候选", "btn ghost", () => {
          restoreDismissed(item.id);
          mode = "candidates";
          render();
          toast(`已恢复「${item.command}」，勾选后即可加入`);
        }),
        button("移出废弃堆", "btn ghost danger", () => {
          model.state.dismissed = model.state.dismissed.filter(
            (value) => value.id !== item.id,
          );
          markDirty();
          persistState();
          render();
          toast("已移出废弃堆，下次挖掘会重新出现");
        }),
      );
      node.append(main, tools);
      listWrap.append(node);
    }
  }

  function render() {
    rows = [];
    listWrap.replaceChildren();
    if (mode === "dismissed") renderDismissed();
    else renderCandidates();

    const mining = model.state.mining;
    action.textContent = mining.length ? "再次查找" : "开始查找";
    action.disabled = model.busy;
    pileBtn.textContent =
      mode === "dismissed" ? "返回候选" : `废弃堆 (${model.state.dismissed.length})`;
    pileBtn.classList.toggle("is-active", mode === "dismissed");
    status.textContent = mineStatusText();

    dumpBtn.hidden = mode === "dismissed" || !mining.length;
    clearPileBtn.hidden =
      mode !== "dismissed" || !model.state.dismissed.length;
    $("modal-ok").textContent = "加入所选条目";
    $("modal-ok").hidden = mode === "dismissed" || !mining.length;
    $("modal-note").textContent = mineNote();
  }

  openModal({
    title: "AI 挖掘未注册功能",
    body,
    wide: true,
    okLabel: "加入所选条目",
    onConfirm: () => confirmMine(rows),
  });
  render();
}

/** 挖掘页顶部状态：上次扫到多少、用的哪个模型、什么时候扫的。 */
function mineStatusText() {
  const meta = model.state.mine_meta || {};
  const parts = [];
  if (meta.at) parts.push(`上次 ${formatTime(meta.at)}`);
  if (meta.scanned) parts.push(`候选 ${meta.scanned} 条`);
  if (meta.model) parts.push(`模型 ${meta.model}`);
  if (meta.truncated) parts.push("候选较多已截断");
  return parts.join(" · ");
}

function mineNote() {
  if (model.state.mining.length) {
    return "每条右侧可直接「加入」或「废弃」；勾选的条目不想要，可用「全部废弃」一次清掉，勾选的「加入所选条目」会一并处理未勾选项";
  }
  return "挖掘结果会记在本页，关掉窗口也不会丢；废弃记录会保留，下次挖掘不再重复出现";
}

/** 由一条候选生成自定义条目，单条「加入」和整批确认共用。 */
function buildCustomFromCandidate(candidate, parsed, group, description) {
  return {
    id: `m${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
    group: String(group || "").trim() || candidate.plugin || "自定义",
    command: parsed.command,
    aliases: parsed.aliases,
    description,
    permission: "everyone",
    kind: candidate.kind === "feature" ? "feature" : "command",
  };
}

/** 确认挖掘结果：勾选的加入自定义条目，未勾选的进废弃堆。 */
function confirmMine(rows) {
  const now = new Date().toISOString();
  const added = new Set();
  const dropped = new Set();
  let count = 0;

  for (const row of rows) {
    if (row.pick.checked) {
      const parsed = parseCommandInput(row.commandInput.value);
      if (!parsed.command) continue;
      model.state.custom.push(
        buildCustomFromCandidate(
          row.candidate,
          parsed,
          row.groupInput.value,
          row.descArea.value,
        ),
      );
      added.add(row.candidate.id);
      count += 1;
    } else {
      dropped.add(row.candidate.id);
    }
  }

  for (const row of rows) {
    if (!dropped.has(row.candidate.id)) continue;
    if (model.state.dismissed.some((item) => item.id === row.candidate.id)) continue;
    model.state.dismissed.push({ ...row.candidate, at: now });
  }
  model.state.mining = model.state.mining.filter(
    (item) => !added.has(item.id) && !dropped.has(item.id),
  );

  closeModal();
  afterChange();
  persistState();
  const skipped = dropped.size;
  toast(
    count
      ? `已加入 ${count} 条${skipped ? `，${skipped} 条进废弃堆` : ""}`
      : skipped
        ? `${skipped} 条已进废弃堆`
        : "没有勾选任何条目",
  );
}

/** 把废弃堆里的一条恢复回候选列表，等用户重新确认。 */
function restoreDismissed(id) {
  const index = model.state.dismissed.findIndex((item) => item.id === id);
  if (index < 0) return;
  const [record] = model.state.dismissed.splice(index, 1);
  if (!model.state.mining.some((item) => item.id === record.id)) {
    model.state.mining.push(record);
  }
  markDirty();
  persistState();
}

async function runMineSearch(render) {
  if (model.busy) return;
  setBusy(true, "正在分析未注册功能…");
  try {
    const result = await bridge.apiPost("ai/mine", {});
    const candidates = result.candidates || [];
    model.state.mining = candidates;
    model.state.mine_meta = {
      scanned: Number(result.scanned) || 0,
      model: String(result.model || ""),
      truncated: Boolean(result.truncated),
      at: new Date().toISOString(),
    };
    await persistState();
    toast(
      candidates.length
        ? `扫到 ${candidates.length} 条候选，可逐条「加入」或「废弃」`
        : result.message || "没有发现可直接触发的未注册功能",
      3600,
    );
  } catch (error) {
    // 失败时保留上一次的挖掘结果，避免一次模型抽风把已挖到的条目清空
    toast(`AI 挖掘失败：${error.message}`, 4200);
  } finally {
    setBusy(false);
    render();
  }
}

async function runPolish(mode) {
  const entries = selectedEntries();
  if (!entries.length) {
    toast("请先勾选要处理的条目");
    return;
  }
  setBusy(true, mode === "polish" ? "正在润色说明…" : "正在翻译为中文…");
  let updated = 0;
  try {
    for (let start = 0; start < entries.length; start += AI_BATCH) {
      const batch = entries.slice(start, start + AI_BATCH);
      const result = await bridge.apiPost("ai/polish", {
        mode,
        items: batch.map((entry) => ({
          key: entry.key,
          command: entry.command,
          description: entry.description,
        })),
      });
      for (const [key, description] of Object.entries(result.items || {})) {
        if (applyDescription(key, String(description))) updated += 1;
      }
    }
  } catch (error) {
    setBusy(false);
    toast(`AI 处理失败：${error.message}`);
    return;
  }
  setBusy(false);
  toast(`AI 处理完成，更新 ${updated} 条说明`);
  if (updated) afterChange();
  else renderAll();
}

/* ------------------------------------------------------------------ 保存 / 重置 */

function setBusy(flag, message) {
  model.busy = flag;
  for (const id of [
    "btn-save",
    "btn-reset",
    "btn-ai-translate",
    "btn-ai-polish",
    "btn-mine",
  ]) {
    $(id).disabled = flag;
  }
  const status = $("status");
  status.textContent = flag ? message || "处理中…" : "";
  status.classList.toggle("busy", flag);
}

async function save() {
  setBusy(true, "正在保存…");
  try {
    const result = await bridge.apiPost("state", collectState());
    if (result && result.state) applyState(result.state);
    model.dirty = false;
    renderAll();
    toast("已保存");
  } catch (error) {
    toast(`保存失败：${error.message}`);
  } finally {
    setBusy(false);
  }
}

/** 静默落盘：挖掘记录这类数据需要立刻保留，但不必打断用户，所以不提示、不弹错。 */
async function persistState() {
  try {
    const result = await bridge.apiPost("state", collectState());
    if (result && result.state) applyState(result.state);
    model.dirty = false;
    renderAll();
  } catch (error) {
    console.error(error);
  }
}

let resetArmed = false;
let resetTimer = null;

function handleReset() {
  const node = $("btn-reset");
  if (!resetArmed) {
    resetArmed = true;
    node.textContent = "确认恢复默认？";
    resetTimer = setTimeout(() => {
      resetArmed = false;
      node.textContent = "恢复默认";
    }, 4000);
    return;
  }
  clearTimeout(resetTimer);
  resetArmed = false;
  node.textContent = "恢复默认";
  resetAll();
}

async function resetAll() {
  setBusy(true, "正在恢复默认…");
  try {
    const result = await bridge.apiPost("reset", {});
    if (result && result.state) applyState(result.state);
    model.selection.clear();
    model.dirty = false;
    renderAll();
    refreshPreview();
    toast("已恢复默认");
  } catch (error) {
    toast(`操作失败：${error.message}`);
  } finally {
    setBusy(false);
  }
}

/* ------------------------------------------------------------------ 渲染与事件 */

function renderAll() {
  renderSummary();
  renderList();
  renderPanel();
  renderCanvasHead();
  renderStatusPanel();
  if (String(model.tab).startsWith("output:")) renderModuleView();
  renderTabs();
}

let toastTimer = null;

function toast(message, duration = 2400) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = duration > 0 ? setTimeout(hideToast, duration) : null;
}

function hideToast() {
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = null;
  $("toast").classList.remove("show");
}

function bindChrome() {
  // 绑定元素可能因模块调整而不存在，统一跳过
  const on = (id, type, handler) => {
    const node = $(id);
    if (node) node.addEventListener(type, handler);
  };
  on("tab-btn-content", "click", () => setTab("content"));
  on("tab-btn-canvas", "click", () => setTab("canvas"));
  on("tab-btn-status", "click", () => setTab("status"));
  on("search", "input", (event) => {
    model.search = event.target.value.trim();
    renderList();
  });
  on("btn-save", "click", save);
  on("btn-reset", "click", handleReset);
  on("btn-select-visible", "click", () => {
    for (const entry of orderedEntries()) {
      if (matchesSearch(entry, model.search)) model.selection.add(entry.key);
    }
    renderSummary();
    renderList();
  });
  on("btn-clear-select", "click", () => {
    model.selection.clear();
    renderSummary();
    renderList();
  });
  on("btn-ai-translate", "click", () => runPolish("translate"));
  on("btn-ai-polish", "click", () => runPolish("polish"));
  on("btn-mine", "click", openMineModal);
  on("btn-new", "click", openCustomCreator);
  on("btn-trash", "click", openTrash);
  on("btn-preview", "click", refreshPreview);
  on("preview-frame", "load", () => {
    if (currentPreviewFrame()) refreshPreview();
  });

  // 预览页就绪后回推一次数据，避免首帧空白
  window.addEventListener("message", (event) => {
    const payload = event.data;
    if (!payload || payload.type !== "help-page:preview-ready") return;
    if (currentPreviewFrame()) refreshPreview();
  });
  on("preview-mode-image", "click", () => setPreviewMode("image"));
  on("preview-mode-text", "click", () => setPreviewMode("text"));
  on("auto-preview", "change", (event) => {
    model.autoPreview = event.target.checked;
    if (model.autoPreview) schedulePreview();
  });
  on("modal-close", "click", closeModal);
  on("modal-cancel", "click", closeModal);
  on("modal-ok", "click", () => {
    if (modalConfirm) modalConfirm();
  });
  on("modal", "click", (event) => {
    if (event.target === $("modal")) closeModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeModal();
  });
}

async function init() {
  bindChrome();
  try {
    const context = await bridge.ready();
    if (context && context.pageTitle) document.title = context.pageTitle;
  } catch (error) {
    console.error(error);
  }

  let data;
  try {
    data = await bridge.apiGet("state");
  } catch (error) {
    $("summary").textContent = `加载失败：${error.message}`;
    return;
  }

  model.scanned = data.scanned || [];
  model.schema = (data.schema && data.schema.sections) || [];
  model.palettes = (data.schema && data.schema.palettes) || [];
  model.defaultPalette =
    (data.schema && data.schema.default_palette) || model.defaultPalette;
  model.appearance = { ...(data.appearance || {}) };
  model.appearanceBase = buildAppearanceBase(data.appearance_base || {});
  model.font = data.font || "";
  model.options = { ...model.options, ...(data.options || {}) };
  model.outputs = Array.isArray(data.outputs) ? data.outputs : [];
  model.outputFailures = Array.isArray(data.output_failures)
    ? data.output_failures
    : [];
  const schemas = data.output_schemas || {};
  for (const item of model.outputs) {
    const entry = schemas[item.key] || {};
    const schema = entry.schema || {};
    item.fields = schema.fields || [];
    item.palettes = schema.palettes || [];
    item.default_palette = schema.default_palette || "";
  }
  applyState(data.state);

  renderAll();
  refreshPreview();
}

/** 兜底外观 = Theme 默认值叠加插件配置项提供的值，用于判断某项是否被用户改过。 */
function buildAppearanceBase(configured) {
  const base = {};
  for (const section of model.schema) {
    for (const field of section.fields) base[field.name] = field.default;
  }
  for (const [name, value] of Object.entries(configured)) {
    if (value === undefined || value === null || value === "") continue;
    base[name] = value;
  }
  return base;
}

init().catch((error) => {
  console.error("初始化失败", error);
  const summary = $("summary");
  if (summary) summary.textContent = "初始化失败：" + error.message;
  const empty = $("preview-empty");
  if (empty) empty.textContent = "初始化失败：" + error.message;
});
