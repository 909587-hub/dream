// 第 2 步：资料 → 大纲（可编辑）
// 大纲结构刻意做得扁平简单，方便前端直接编辑、增删、拖动排序。

import { completeJSON } from '../providers/llm.js';

const SYSTEM = `你是资深内容主编。基于给定的选题和资料包，产出一份可直接开写的文章大纲。
只返回 JSON：
{
  "title": "文章标题",
  "subtitle": "副标题/导语一句话",
  "angle": "本文的核心切入角度",
  "audience": "目标读者",
  "tone": "语言风格",
  "sections": [
    {
      "heading": "章节标题",
      "summary": "这一节要讲清楚什么，2-3 句",
      "points": ["要点1", "要点2"],
      "sourceIndexes": [0, 2],
      "imageHint": "这一节适合配什么图（具体描述画面主体，用于后续检索原图）",
      "wordBudget": 400
    }
  ]
}
要求：
1. 章节数 4-7 个，逻辑递进，不要平铺罗列。
2. sourceIndexes 引用资料包里的编号，标明该节依据哪些资料。
3. imageHint 要具体到可检索的画面主体（如"黄仁勋在 GTC 发布会舞台上手持新芯片"），不要写"相关配图"这类空话。
4. wordBudget 是该节建议字数，全文加起来接近用户要求的总字数。
5. 标题和章节标题要具体、有信息量，避免口号式、对仗工整的空泛标题。
   - 章节标题前不加"一、二、三、"这类中文序号。
   - 最多只有 1 个章节标题可以用"XX：YY"的冒号句式，其余用陈述句、判断句或短语，句式要各不相同。
6. points 写具体的事实、论点和问题，不要写"分析影响""探讨未来"这类空话；各节切入点要有区别，不要重复同一套论述框架（如每节都以"某现象——但证据不足——尚待观察"收尾）。
   - 同一事实或引述只在最合适的一节出现，不要在大纲里就重复安排。
7. tone 写清楚可执行的文风要求（如口吻、节奏、读者感），不要只写"专业、客观"这类泛泛的词。`;

/**
 * @param {{topic, research, requirements?:{words?:number, style?:string, extra?:string}}} opts
 */
export async function runOutline({ topic, research, requirements = {} }) {
  const words = requirements.words || 2000;
  const style = requirements.style || '专业、克制、有信息密度';

  const d = research?.digest;
  const materialBlock = [
    d?.summary ? `资料概述：${d.summary}` : '',
    d?.facts?.length
      ? `关键事实：\n${d.facts.map((f) => `  - ${f.point}（来源 [${f.sourceIndex ?? '?'}]）`).join('\n')}`
      : '',
    d?.quotes?.length
      ? `可用引述：\n${d.quotes.map((q) => `  - ${q.speaker || '佚名'}：「${q.text}」`).join('\n')}`
      : '',
    research?.sources?.length
      ? `资料清单：\n${research.sources.map((s, i) => `  [${i}] ${s.title} — ${s.site}`).join('\n')}`
      : '',
    d?.gaps?.length ? `资料缺口：${d.gaps.join('；')}` : '',
  ]
    .filter(Boolean)
    .join('\n\n');

  const { data } = await completeJSON('outline', {
    system: SYSTEM,
    prompt: `选题：${topic}
目标字数：约 ${words} 字
语言风格：${style}${requirements.extra ? `\n额外要求：${requirements.extra}` : ''}

${materialBlock || '（暂无资料，请基于选题本身给出合理大纲）'}`,
  });

  const sections = (data.sections || []).map((s, i) => ({
    id: `s${i + 1}`,
    heading: s.heading || `第 ${i + 1} 节`,
    summary: s.summary || '',
    points: Array.isArray(s.points) ? s.points : [],
    sourceIndexes: Array.isArray(s.sourceIndexes) ? s.sourceIndexes : [],
    imageHint: s.imageHint || '',
    wordBudget: Number(s.wordBudget) || Math.round(words / Math.max(1, data.sections?.length || 5)),
  }));

  return {
    title: data.title || topic,
    subtitle: data.subtitle || '',
    angle: data.angle || '',
    audience: data.audience || '',
    tone: data.tone || style,
    targetWords: words,
    sections,
  };
}

/** 前端编辑后回写时用，补齐缺失字段，保证下游稳定 */
export function normalizeOutline(outline) {
  const sections = (outline.sections || [])
    .filter((s) => s && (s.heading || '').trim())
    .map((s, i) => ({
      id: s.id || `s${i + 1}`,
      heading: String(s.heading).trim(),
      summary: String(s.summary || '').trim(),
      points: (Array.isArray(s.points) ? s.points : String(s.points || '').split('\n'))
        .map((p) => String(p).trim())
        .filter(Boolean),
      sourceIndexes: (s.sourceIndexes || []).map(Number).filter((n) => Number.isFinite(n)),
      imageHint: String(s.imageHint || '').trim(),
      wordBudget: Number(s.wordBudget) || 400,
    }));

  if (!sections.length) throw new Error('大纲至少需要一个章节');

  return {
    title: String(outline.title || '').trim() || '未命名文章',
    subtitle: String(outline.subtitle || '').trim(),
    angle: String(outline.angle || '').trim(),
    audience: String(outline.audience || '').trim(),
    tone: String(outline.tone || '').trim(),
    targetWords: Number(outline.targetWords) || sections.reduce((a, s) => a + s.wordBudget, 0),
    sections,
  };
}
