// 第 1 步：选题 → 搜集资料
// 先把选题拆成多个检索角度，并发搜索，再让模型把资料归并成结构化要点。

import { search } from '../providers/search.js';
import { completeJSON } from '../providers/llm.js';

const ANGLE_SYSTEM = `你是资料调研策划。把用户的选题拆成 4-6 个互补的检索角度，覆盖：事实与数据、最新进展、不同立场、背景脉络、影响与争议。
只返回 JSON：{"angles":["检索词1","检索词2"]}
检索词要像真人搜索那样具体，可带时间限定，不要太长。`;

const DIGEST_SYSTEM = `你是资料整理编辑。根据给定的检索结果，为选题整理一份写作资料包。
只返回 JSON：
{
  "summary": "300字以内的选题全景概述",
  "angles": ["建议的切入角度1", "角度2", "角度3"],
  "facts": [{"point":"一条关键事实或数据","sourceIndex":0}],
  "quotes": [{"text":"值得引用的原话或权威表态","speaker":"说话人","sourceIndex":0}],
  "gaps": ["资料中仍缺失、写作时需注意的信息"]
}
硬性要求：
1. facts 的每一条都必须来自给定资料，sourceIndex 是资料编号，不得编造数据。
2. 资料里没有的信息，宁可写进 gaps，也不要凭记忆补充。
3. facts 至少 6 条（资料充足时），quotes 可以为空数组。`;

/**
 * @param {{topic:string, notes?:string, onProgress?:Function}} opts
 */
export async function runResearch({ topic, notes = '', onProgress = () => {} }) {
  onProgress({ stage: 'angles', message: '正在拆解检索角度…' });

  let angles = [];
  try {
    const { data } = await completeJSON('outline', {
      system: ANGLE_SYSTEM,
      prompt: `选题：${topic}${notes ? `\n补充要求：${notes}` : ''}`,
    });
    angles = (data.angles || []).filter((a) => typeof a === 'string' && a.trim()).slice(0, 6);
  } catch {
    angles = [];
  }
  if (!angles.length) angles = [topic, `${topic} 最新进展`, `${topic} 影响 分析`];

  onProgress({ stage: 'search', message: `正在检索 ${angles.length} 个角度…`, angles });

  const results = await Promise.all(
    angles.map((q) => search(q, { limit: 8, intent: 'research' }).catch(() => null)),
  );

  // 按 URL 去重，保留首次出现顺序
  const sources = [];
  const seen = new Set();
  let degraded = false;
  const notesOut = new Set();

  results.forEach((res, i) => {
    if (!res) return;
    if (res.degraded) degraded = true;
    if (res.note) notesOut.add(res.note);
    for (const h of res.hits) {
      const key = h.url.replace(/[#?].*$/, '');
      if (seen.has(key)) continue;
      seen.add(key);
      sources.push({ ...h, angle: angles[i], index: sources.length });
    }
  });

  if (!sources.length) {
    return {
      topic,
      angles,
      sources: [],
      digest: null,
      degraded: true,
      note: [...notesOut].join('；') || '所有检索角度均未返回结果',
    };
  }

  onProgress({ stage: 'digest', message: `已获取 ${sources.length} 条资料，正在归纳要点…` });

  const sourceBlock = sources
    .map((s, i) => `[${i}] ${s.title}\n    站点：${s.site}${s.date ? ` | ${s.date}` : ''}\n    链接：${s.url}\n    摘要：${s.snippet}`)
    .join('\n\n');

  let digest = null;
  try {
    const { data } = await completeJSON('outline', {
      system: DIGEST_SYSTEM,
      prompt: `选题：${topic}${notes ? `\n补充要求：${notes}` : ''}\n\n检索结果：\n${sourceBlock}`,
    });
    digest = {
      summary: data.summary || '',
      angles: data.angles || [],
      facts: (data.facts || []).filter((f) => f && f.point),
      quotes: (data.quotes || []).filter((q) => q && q.text),
      gaps: data.gaps || [],
    };
  } catch (e) {
    digest = { summary: '', angles: [], facts: [], quotes: [], gaps: [`资料归纳失败：${e.message}`] };
  }

  return {
    topic,
    angles,
    sources,
    digest,
    degraded,
    note: [...notesOut].join('；'),
  };
}
