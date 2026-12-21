// 搜索层：按 config.search.chain 顺序尝试，第一个可用的生效。
// 目前链路是 ark（方舟联网搜索）→ mock（插件未开通时的离线兜底）。
// 接口对上层稳定，将来接 Bing / Serper / Tavily 只需在这里加一个 provider。

import { config, resolveRole } from '../config.js';
import { complete, parseLooseJSON } from './llm.js';

/** @typedef {{title:string, url:string, snippet:string, site:string, date?:string}} Hit */

// lastError 只记录"试过并且失败了"，probed 记录"试过"。两者都为空时说明还没真正
// 调用过——此时只能说明凭证齐全，不能说明插件已开通，状态要如实报成"待实测"。
const state = { lastError: new Map(), probed: new Set() };

/**
 * 搜索网页资料。
 * @param {string} query
 * @param {{limit?:number, intent?:'research'|'image'}} opts
 * @returns {Promise<{provider:string, degraded:boolean, hits:Hit[], note:string}>}
 */
export async function search(query, { limit = 8, intent = 'research' } = {}) {
  const chain = config.search?.chain?.length ? config.search.chain : ['mock'];
  const errors = [];

  for (const name of chain) {
    try {
      const hits = await runProvider(name, query, { limit, intent });
      state.probed.add(name);
      if (hits.length) {
        state.lastError.delete(name);
        return {
          provider: name,
          degraded: name === 'mock',
          hits,
          note: name === 'mock' ? MOCK_NOTE : '',
        };
      }
      errors.push(`${name}: 无结果`);
    } catch (e) {
      const msg = e.message || String(e);
      state.probed.add(name);
      state.lastError.set(name, msg);
      errors.push(`${name}: ${msg}`);
    }
  }

  return { provider: 'none', degraded: true, hits: [], note: errors.join('；') };
}

function runProvider(name, query, opts) {
  if (name === 'ark') return arkSearch(query, opts);
  if (name === 'mock') return mockSearch(query, opts);
  throw new Error(`未知搜索 provider "${name}"`);
}

// ---------- 方舟联网搜索 ----------

const ARK_SYSTEM = `你是资料检索助手。请联网检索，并严格只返回 JSON，不要任何解释文字。
格式：{"hits":[{"title":"标题","url":"完整原文链接","snippet":"80字以内摘要","site":"站点名","date":"YYYY-MM-DD 或空"}]}
要求：
1. url 必须是检索到的真实网页地址，不得编造或拼接。
2. 优先权威来源：官方网站、政府机构、主流新闻媒体、学术机构。
3. 优先时效性强的内容。`;

const ARK_IMAGE_SYSTEM = `你是配图线索检索助手。请联网检索「含有相关新闻图片或官方图片的网页」，严格只返回 JSON：
{"hits":[{"title":"标题","url":"网页地址","snippet":"该页面可能包含的图片内容描述","site":"站点名","date":"YYYY-MM-DD 或空"}]}
要求：
1. 返回的是**网页地址**（新闻报道页、官网新闻稿页、产品页），不是图片直链。
2. 强烈优先：官方网站新闻中心、主流新闻媒体报道页——这类页面的配图是可溯源的原图。
3. 不要返回图库站、聚合站、社交媒体。`;

const ARK_SOCIAL_SYSTEM = `你是舆情与社交平台动态检索助手。请联网检索社交平台上关于该话题的最新讨论、热帖与爆料，严格只返回 JSON：
{"hits":[{"title":"标题","url":"完整原文链接","snippet":"80字以内摘要","site":"站点名","date":"YYYY-MM-DD 或空"}]}
要求：
1. url 必须是检索到的真实可访问的社交平台帖子或讨论页地址，不得编造。
2. 优先微博、知乎、小红书、抖音、B站、微信公众号、X、Reddit 等平台上的高热度内容。
3. 优先时效性强的内容，标注站点名与日期。`;

async function arkSearch(query, { limit, intent }) {
  const r = resolveRole('research');
  if (!r.apiKey) throw new Error('research 角色缺少 API Key');
  if (!r.tools?.includes('web_search')) {
    throw new Error('research 角色未配置 web_search 工具');
  }

  const system =
    intent === 'image' ? ARK_IMAGE_SYSTEM : intent === 'social' ? ARK_SOCIAL_SYSTEM : ARK_SYSTEM;

  const { text, citations } = await complete('research', {
    system,
    prompt: `检索：${query}\n返回不超过 ${limit} 条。`,
  });

  let hits = [];
  try {
    const parsed = parseLooseJSON(text);
    hits = Array.isArray(parsed) ? parsed : parsed.hits || [];
  } catch {
    hits = [];
  }

  // 模型漏了 JSON，但 responses API 带回了 annotation 引用，也能用
  if (!hits.length && citations.length) {
    hits = citations.map((c) => ({ title: c.title || c.url, url: c.url, snippet: '' }));
  }

  return hits
    .filter((h) => h && typeof h.url === 'string' && /^https?:\/\//.test(h.url))
    .slice(0, limit)
    .map((h) => ({
      title: String(h.title || '').slice(0, 200),
      url: h.url,
      snippet: String(h.snippet || '').slice(0, 400),
      site: String(h.site || hostOf(h.url)),
      date: String(h.date || ''),
    }));
}

// ---------- 离线兜底 ----------

const MOCK_NOTE =
  '联网搜索未开通，当前为占位资料：流程可完整跑通，但资料与配图不是真实检索结果。' +
  '前往 https://console.volcengine.com/common-buy/CC_content_plugin 开通后自动切换为真实检索。';

async function mockSearch(query, { limit }) {
  const base = String(query).slice(0, 40);
  return Array.from({ length: Math.min(limit, 4) }, (_, i) => ({
    title: `[占位] 关于「${base}」的参考资料 ${i + 1}`,
    url: `https://example.com/placeholder/${encodeURIComponent(base)}/${i + 1}`,
    snippet: `这是占位摘要，用于在联网搜索未开通时跑通流程。真实运行时此处为「${base}」的检索摘要。`,
    site: 'example.com',
    date: '',
    placeholder: true,
  }));
}

/** 给前端的搜索能力体检 */
export async function searchStatus() {
  const chain = config.search?.chain || [];
  const out = [];
  for (const name of chain) {
    if (name === 'mock') {
      out.push({
        provider: name, label: config.search.providers?.mock?.label || 'mock',
        ready: true, probed: true, degraded: true,
      });
      continue;
    }
    if (name === 'ark') {
      let ready = false;
      let probed = state.probed.has('ark');
      let reason = '';
      try {
        const r = resolveRole('research');
        if (!r.apiKey) { reason = 'API Key 未配置'; probed = true; }
        else if (!r.tools?.includes('web_search')) { reason = '未配置 web_search 工具'; probed = true; }
        else {
          reason = state.lastError.get('ark') || '';
          ready = !reason;
        }
      } catch (e) {
        reason = e.message;
        probed = true;
      }
      out.push({
        provider: 'ark', label: config.search.providers?.ark?.label || 'ark',
        ready, probed, reason, degraded: false,
      });
    }
  }
  return out;
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}
