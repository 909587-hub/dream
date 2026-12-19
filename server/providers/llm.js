// LLM 调用层。按 provider.kind 分派：openai 兼容（chat / responses）或 anthropic。
// 对上层只暴露 complete() 和 completeJSON()。

import { resolveRole } from '../config.js';

const TIMEOUT_MS = 300_000;

async function post(url, headers, body) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    const text = await res.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      throw new Error(`${res.status} 返回非 JSON：${text.slice(0, 300)}`);
    }
    if (!res.ok || data.error) {
      const err = data.error || {};
      const e = new Error(err.message || `HTTP ${res.status}`);
      e.code = err.code;
      e.status = res.status;
      throw e;
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * 调用某个角色的模型。
 * @param {string} roleName  config/models.json 里的角色名
 * @param {{system?:string, prompt:string, images?:string[], json?:boolean}} opts
 * @returns {Promise<{text:string, citations:Array, raw:object}>}
 */
export async function complete(roleName, opts) {
  const r = resolveRole(roleName);
  if (!r.apiKey) throw new Error(`角色 "${roleName}"（${r.providerName}）缺少 API Key`);

  if (r.providerKind === 'anthropic') return anthropicCall(r, opts);
  if (r.api === 'responses') return responsesCall(r, opts);
  return chatCall(r, opts);
}

// ---------- OpenAI 兼容 /chat/completions ----------
async function chatCall(r, { system, prompt, images = [], json = false }) {
  const content = images.length
    ? [
        { type: 'text', text: prompt },
        ...images.map((url) => ({ type: 'image_url', image_url: { url } })),
      ]
    : prompt;

  const messages = [];
  if (system) messages.push({ role: 'system', content: system });
  messages.push({ role: 'user', content });

  const body = { model: r.model, messages };
  if (r.temperature != null) body.temperature = r.temperature;
  if (r.maxOutputTokens) body.max_tokens = r.maxOutputTokens;
  if (json) body.response_format = { type: 'json_object' };

  const data = await post(`${r.baseUrl}/chat/completions`, authHeader(r), body);
  return {
    text: data.choices?.[0]?.message?.content ?? '',
    citations: [],
    raw: data,
  };
}

// ---------- OpenAI 兼容 /responses（支持内置 web_search 工具） ----------
async function responsesCall(r, { system, prompt, json = false }) {
  const body = { model: r.model, input: prompt };
  if (system) body.instructions = system;
  if (r.maxOutputTokens) body.max_output_tokens = r.maxOutputTokens;
  if (r.tools?.length) body.tools = r.tools.map((t) => ({ type: t }));

  const data = await post(`${r.baseUrl}/responses`, authHeader(r), body);

  // responses API 的输出是 output[] 数组，文本在 message 类型里
  let text = data.output_text ?? '';
  const citations = [];
  if (!text && Array.isArray(data.output)) {
    for (const item of data.output) {
      for (const c of item.content || []) {
        if (c.type === 'output_text' || c.type === 'text') text += c.text || '';
        for (const ann of c.annotations || []) {
          if (ann.url) citations.push({ url: ann.url, title: ann.title || '' });
        }
      }
    }
  }
  return { text, citations, raw: data };
}

// ---------- Anthropic /v1/messages ----------
async function anthropicCall(r, { system, prompt, images = [] }) {
  const content = [{ type: 'text', text: prompt }];
  for (const url of images) {
    content.push({ type: 'image', source: { type: 'url', url } });
  }
  const body = {
    model: r.model,
    max_tokens: r.maxOutputTokens || 8000,
    messages: [{ role: 'user', content }],
  };
  if (system) body.system = system;
  if (r.temperature != null) body.temperature = r.temperature;

  const data = await post(
    `${r.baseUrl}/v1/messages`,
    { 'x-api-key': r.apiKey, 'anthropic-version': '2023-06-01' },
    body,
  );
  return {
    text: (data.content || []).filter((c) => c.type === 'text').map((c) => c.text).join(''),
    citations: [],
    raw: data,
  };
}

function authHeader(r) {
  return { Authorization: `Bearer ${r.apiKey}` };
}

/** 要求模型返回 JSON，并容错解析（模型爱加 ```json 围栏） */
export async function completeJSON(roleName, opts) {
  const { text, citations, raw } = await complete(roleName, { ...opts, json: true });
  return { data: parseLooseJSON(text), citations, raw, text };
}

export function parseLooseJSON(text) {
  if (!text || !text.trim()) throw new Error('模型返回了空内容');
  const cleaned = text
    .replace(/^\s*```(?:json)?\s*/i, '')
    .replace(/\s*```\s*$/, '')
    .trim();
  try {
    return JSON.parse(cleaned);
  } catch {
    // 退一步：抓第一个完整的 {...} 或 [...]
    const start = cleaned.search(/[[{]/);
    if (start >= 0) {
      const open = cleaned[start];
      const close = open === '{' ? '}' : ']';
      const end = cleaned.lastIndexOf(close);
      if (end > start) {
        try {
          return JSON.parse(cleaned.slice(start, end + 1));
        } catch { /* fall through */ }
      }
    }
    throw new Error(`模型未返回合法 JSON：${cleaned.slice(0, 200)}`);
  }
}
