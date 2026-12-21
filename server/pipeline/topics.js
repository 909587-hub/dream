// 首页选题推荐：选定行业后实时检索该行业的最新动态，再归纳成可写的选题。
// 信息来源覆盖权威新闻、官方网站与社交平台三类。

import { search } from '../providers/search.js';
import { completeJSON } from '../providers/llm.js';

const ANGLES = [
  { key: 'news', label: '权威新闻', intent: 'research', query: (ind, ym) => `${ind} 最新动态 新闻 ${ym}` },
  { key: 'official', label: '官方网站', intent: 'research', query: (ind, ym) => `${ind} 官方网站 公告 发布 最新 ${ym}` },
  { key: 'social', label: '社交平台', intent: 'social', query: (ind, ym) => `${ind} 微博 知乎 热议 最新 ${ym}` },
];

const TOPIC_SYSTEM = `你是资深媒体选题编辑。根据给定的行业最新检索资料，推荐 5 个适合写成深度文章的选题。
只返回 JSON：
{
  "topics": [
    {
      "title": "具体、有信息增量的文章选题标题（不要空泛，不要问句堆砌）",
      "angle": "建议的切入角度，一句话",
      "reason": "为什么现在值得写：新闻由头、读者关心点、信息增量，1~2 句",
      "keywords": ["关键词1", "关键词2"],
      "sourceIndexes": [0, 3]
    }
  ]
}
硬性要求：
1. 每个选题必须有明确的新闻由头，sourceIndexes 引用给定资料编号，不得编造来源。
2. 优先采用官网/官方公告、权威新闻与社交平台热议中的真实最新动态。
3. 选题之间不要重复，覆盖不同侧面；若资料不足，宁可少给几个。`;

/**
 * @param {{industry:string}} opts
 */
export async function runTopicSuggest({ industry }) {
  const ind = String(industry || '').trim();
  if (!ind) throw new Error('请先选择或输入一个行业');

  const now = new Date();
  const ym = `${now.getFullYear()}年${now.getMonth() + 1}月`;

  const results = await Promise.all(
    ANGLES.map((a) =>
      search(a.query(ind, ym), { limit: 8, intent: a.intent })
        .then((r) => ({ angle: a, res: r }))
        .catch(() => null),
    ),
  );

  const sources = [];
  const seen = new Set();
  let degraded = false;
  const notes = new Set();

  for (const item of results) {
    if (!item) continue;
    const { angle, res } = item;
    if (res.degraded) degraded = true;
    if (res.note) notes.add(res.note);
    for (const h of res.hits) {
      const key = h.url.replace(/[#?].*$/, '');
      if (seen.has(key)) continue;
      seen.add(key);
      sources.push({
        ...h,
        category: angle.label,
        index: sources.length,
      });
    }
  }

  if (!sources.length) {
    return {
      industry: ind,
      topics: [],
      sources: [],
      degraded: true,
      note: [...notes].join('；') || '没有检索到该行业的最新动态',
      generatedAt: new Date().toISOString(),
    };
  }

  const sourceBlock = sources
    .map(
      (s, i) =>
        `[${i}] ${s.title}\n    来源类型：${s.category} | 站点：${s.site}${s.date ? ` | ${s.date}` : ''}\n    链接：${s.url}\n    摘要：${s.snippet}`,
    )
    .join('\n\n');

  let topics = [];
  let note = [...notes].join('；');
  try {
    const { data } = await completeJSON('outline', {
      system: TOPIC_SYSTEM,
      prompt: `行业：${ind}\n当前时间：${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}\n\n最新检索资料：\n${sourceBlock}`,
    });
    topics = (Array.isArray(data.topics) ? data.topics : [])
      .filter((t) => t && t.title)
      .slice(0, 6)
      .map((t) => ({
        title: String(t.title).trim(),
        angle: String(t.angle || '').trim(),
        reason: String(t.reason || '').trim(),
        keywords: (Array.isArray(t.keywords) ? t.keywords : [])
          .map((k) => String(k).trim())
          .filter(Boolean)
          .slice(0, 4),
        sourceIndexes: (Array.isArray(t.sourceIndexes) ? t.sourceIndexes : [])
          .map(Number)
          .filter((n) => Number.isInteger(n) && n >= 0 && n < sources.length),
      }));
  } catch (e) {
    note = [note, `选题归纳失败：${e.message}`].filter(Boolean).join('；');
  }

  // 模型归纳失败时，直接用最新资料标题兜底成选题
  if (!topics.length) {
    topics = sources.slice(0, 5).map((s, i) => ({
      title: s.title,
      angle: '',
      reason: s.snippet || '',
      keywords: [],
      sourceIndexes: [i],
    }));
  }

  return {
    industry: ind,
    topics,
    sources,
    degraded,
    note,
    generatedAt: new Date().toISOString(),
  };
}
