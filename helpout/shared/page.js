/* 输出页面公共逻辑：读 schema → 渲染表单 → 保存 → 预览。
 *
 * 传输层自动适配：
 * - 被插件页用 iframe 打开时，走 AstrBot 桥接 SDK；
 * - 独立标签页打开时（没有父窗体），直接 fetch 同源扩展接口，靠 dashboard 的登录 Cookie 鉴权。
 */

const PLUGIN = "astrbot_plugin_help_page";
const API_BASE = `/api/plugins/extensions/${PLUGIN}/`;

const bridge = window.AstrBotPluginView;
const insideFrame = window.parent && window.parent !== window;

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

async function apiGet(endpoint, params) {
  if (insideFrame && bridge) return bridge.apiGet(endpoint, params);
  const url = new URL(API_BASE + endpoint, window.location.origin);
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined) url.searchParams.set(key, String(value));
  }
  const response = await fetch(url, { credentials: "same-origin" });
  return response.json();
}

async function apiPost(endpoint, body) {
  if (insideFrame && bridge) return bridge.apiPost(endpoint, body);
  const response = await fetch(API_BASE + endpoint, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  return response.json();
}

function buildControl(field, value) {
  let input;
  if (field.type === "bool") {
    input = el("input");
    input.type = "checkbox";
    input.checked = Boolean(value);
  } else if (field.type === "select" || field.type === "multi") {
    input = el("select");
    if (field.type === "multi") input.multiple = true;
    const selected = new Set((field.type === "multi" ? value || [] : [value]).map(String));
    for (const option of field.options || []) {
      const opt = el("option", null, option.label ?? option.value ?? option);
      opt.value = option.value ?? option;
      if (selected.has(String(opt.value))) opt.selected = true;
      input.append(opt);
    }
  } else if (field.type === "text") {
    input = el("textarea");
    input.value = value ?? "";
  } else if (field.type === "int" || field.type === "float" || field.type === "range") {
    input = el("input");
    input.type = "number";
    if (field.min !== undefined) input.min = field.min;
    if (field.max !== undefined) input.max = field.max;
    if (field.step !== undefined) input.step = field.step;
    input.value = value ?? "";
  } else if (field.type === "color") {
    input = el("input");
    input.type = "color";
    input.value = /^#[0-9a-f]{6}$/i.test(String(value)) ? value : "#ffffff";
  } else {
    input = el("input");
    input.type = "text";
    input.value = value ?? "";
    if (field.placeholder) input.placeholder = field.placeholder;
  }
  input.dataset.field = field.name;
  input.dataset.type = field.type;
  return input;
}

function readValue(input) {
  const type = input.dataset.type;
  if (type === "bool") return input.checked;
  if (type === "int" || type === "range") return Number.parseInt(input.value, 10) || 0;
  if (type === "float") return Number.parseFloat(input.value) || 0;
  if (type === "multi") return Array.from(input.selectedOptions).map((o) => o.value);
  return input.value;
}

/**
 * 渲染并绑定一个输出设置页。
 *
 * @param {object} options
 * @param {string} options.key 输出模块的 key
 * @param {Element} options.form 表单容器
 * @param {Element} [options.status] 状态文字节点
 * @param {Element} [options.preview] 预览容器
 */
export async function mountOutputPage({ key, form, status, preview }) {
  const setStatus = (text) => {
    if (status) status.textContent = text || "";
  };

  async function load() {
    setStatus("载入中…");
    try {
      const payload = await apiPost("output/config", { key });
      form.replaceChildren();
      const fields = (payload.schema && payload.schema.fields) || [];
      if (!fields.length) {
        form.append(el("p", "hint", "这个输出没有可调设置项。"));
      }
      for (const field of fields) {
        const row = el("div", "row");
        row.append(el("label", null, field.label || field.name));
        row.append(buildControl(field, payload.values[field.name]));
        if (field.hint) row.append(el("div", "hint", field.hint));
        form.append(row);
      }
      setStatus(payload.message ? `载入失败：${payload.message}` : "已载入");
      return payload;
    } catch (error) {
      setStatus(`载入失败：${error.message}`);
      return null;
    }
  }

  async function save() {
    setStatus("保存中…");
    const values = {};
    for (const input of form.querySelectorAll("[data-field]")) {
      values[input.dataset.field] = readValue(input);
    }
    try {
      const result = await apiPost("output/config", { key, values });
      setStatus(result.message ? `保存失败：${result.message}` : "已保存");
      await runPreview();
    } catch (error) {
      setStatus(`保存失败：${error.message}`);
    }
  }

  async function runPreview() {
    if (!preview) return;
    preview.replaceChildren(el("p", "hint", "生成中…"));
    try {
      const data = await apiPost("preview", { state: {} });
      preview.replaceChildren();
      if (data.message) {
        preview.append(el("p", "hint", `预览失败：${data.message}`));
        return;
      }
      if (data.image) {
        const img = el("img");
        img.src = data.image;
        img.alt = "预览";
        preview.append(img);
      }
      if (data.text) preview.append(el("pre", null, data.text));
      if (!data.image && !data.text) {
        preview.append(el("p", "hint", "没有可预览的内容。"));
      }
    } catch (error) {
      preview.replaceChildren(el("p", "hint", `预览失败：${error.message}`));
    }
  }

  await load();
  return { load, save, preview: runPreview };
}

export { bridge };
