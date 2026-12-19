// 第 3 步：大纲 → 正文
// 逐节生成而非一次成文：每节能拿到完整大纲 + 上一节结尾，保证衔接自然又不超上下文。

import { complete } from '../providers/llm.js';

const SYSTEM = `你是专业撰稿人。按要求写出文章中的**一个章节**，直接输出正文 Markdown。
规则：
1. 只写当前章节，不要写其他章节的内容，不要写全文总结（除非当前就是结尾章节）。
2. 章节标题用 "## " 开头，正文分段，可用加粗强调关键结论。
3. 用到数据和事实时必须依据给定资料，并在句末用 [n] 标注资料编号；资料里没有的数字一律不写。
4. 不要出现"本节将介绍""综上所述"这类空话套话，直接进入内容。
5. 不要自己插入图片语法，配图由后续流程处理。`;

/**
 * @param {{outline, research, onProgress?:Function}} opts
 */
export async function runContent({ outline, research, onProgress = () => {} }) {
  const sources = research?.sources || [];
  const facts = research?.digest?.facts || [];
  const quotes = research?.digest?.quotes || [];

  const outlineBrief = outline.sections
    .map((s, i) => `${i + 1}. ${s.heading}${s.summary ? ` —— ${s.summary}` : ''}`)
    .join('\n');

  const sections = [];
  let prevTail = '';

  for (let i = 0; i < outline.sections.length; i++) {
    const s = outline.sections[i];
    onProgress({
      stage: 'section',
      index: i,
      total: outline.sections.length,
      message: `正在撰写第 ${i + 1}/${outline.sections.length} 节：${s.heading}`,
    });

    // 只把本节引用到的资料喂进去，避免上下文膨胀和跑题
    const cited = s.sourceIndexes.length
      ? s.sourceIndexes.map((n) => sources[n]).filter(Boolean).map((src) => ({ src, n: sources.indexOf(src) }))
      : sources.slice(0, 6).map((src, n) => ({ src, n }));

    const sourceBlock = cited.length
      ? cited
          .map(({ src, n }) => `[${n}] ${src.title}（${src.site}）\n     ${src.snippet}`)
          .join('\n')
      : '（无指定资料，请只写可靠的通识内容，不要编造数据）';

    const relevantFacts = facts
      .filter((f) => !s.sourceIndexes.length || s.sourceIndexes.includes(f.sourceIndex))
      .map((f) => `- ${f.point} [${f.sourceIndex}]`)
      .join('\n');

    const relevantQuotes = i === 0 || s.sourceIndexes.length
      ? quotes
          .filter((q) => !s.sourceIndexes.length || s.sourceIndexes.includes(q.sourceIndex))
          .map((q) => `- ${q.speaker || '相关人士'}：「${q.text}」`)
          .join('\n')
      : '';

    const position =
      i === 0 ? '这是文章的开篇章节，需要迅速建立问题意识，抓住读者。'
      : i === outline.sections.length - 1 ? '这是文章的收尾章节，需要收束全文、给出判断或展望，但不要流水账式复述前文。'
      : '这是文章的中间章节，承接上文、推进论述。';

    const prompt = `文章标题：${outline.title}
${outline.subtitle ? `导语：${outline.subtitle}\n` : ''}核心角度：${outline.angle || '（未指定）'}
目标读者：${outline.audience || '泛科技读者'}
语言风格：${outline.tone || '专业、克制'}

全文大纲：
${outlineBrief}

────────────────
现在写第 ${i + 1} 节：${s.heading}
${position}
本节要讲清楚：${s.summary || '（见要点）'}
必须覆盖的要点：
${s.points.length ? s.points.map((p) => `- ${p}`).join('\n') : '- （按章节标题自行展开）'}
建议字数：${s.wordBudget} 字左右

可用资料：
${sourceBlock}
${relevantFacts ? `\n关键事实（可直接引用，务必带 [n] 标注）：\n${relevantFacts}` : ''}
${relevantQuotes ? `\n可用引述：\n${relevantQuotes}` : ''}
${prevTail ? `\n上一节的结尾是：「...${prevTail}」，请自然承接，不要重复其措辞。` : ''}`;

    const { text } = await complete('writer', { system: SYSTEM, prompt });
    const body = cleanBody(text, s.heading);

    sections.push({
      id: s.id,
      heading: s.heading,
      markdown: body,
      words: countWords(body),
      imageHint: s.imageHint,
      sourceIndexes: s.sourceIndexes,
    });

    prevTail = body.replace(/\s+/g, ' ').slice(-120);
  }

  const markdown = sections.map((s) => s.markdown).join('\n\n');

  return {
    title: outline.title,
    subtitle: outline.subtitle,
    sections,
    markdown,
    words: countWords(markdown),
  };
}

/** 去掉模型爱加的围栏、重复标题，并保证有且只有一个 ## 标题 */
function cleanBody(text, heading) {
  let t = (text || '')
    .replace(/^\s*```(?:markdown|md)?\s*/i, '')
    .replace(/\s*```\s*$/, '')
    .trim();

  // 模型有时会写 # 一级标题，降级成 ##
  t = t.replace(/^#\s+/gm, '## ');

  if (!/^##\s+/.test(t)) t = `## ${heading}\n\n${t}`;
  return t.trim();
}

/** 中文按字算，英文按词算 */
export function countWords(text) {
  const plain = String(text || '').replace(/[#*>`\-[\]()]/g, ' ');
  const cjk = (plain.match(/[一-龥]/g) || []).length;
  const latin = (plain.match(/[A-Za-z]+/g) || []).length;
  return cjk + latin;
}
