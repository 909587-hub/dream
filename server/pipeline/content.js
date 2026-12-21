// 第 3 步：大纲 → 正文
// 逐节生成而非一次成文：每节能拿到完整大纲 + 上一节结尾，保证衔接自然又不超上下文。

import { complete } from '../providers/llm.js';

const SYSTEM = `你是专业撰稿人。按要求写出文章中的**一个章节**，直接输出正文 Markdown。
内容规则：
1. 只写当前章节，不要写其他章节的内容，不要写全文总结（除非当前就是结尾章节）。
2. 章节标题用 "## " 开头，正文分段，可用加粗强调关键结论。
3. 用到数据和事实时必须依据给定资料，并在句末用 [n] 标注资料编号；资料里没有的数字一律不写。
4. 不要自己插入图片语法，配图由后续流程处理。

去机器腔要求（写得像一个懂行的编辑在跟同事讲这件事）：
5. 直接进入内容。禁用"本节将介绍""综上所述""值得注意的是""由此可见""不难发现""总的来说""总而言之"这类套话和模板过渡。
6. 禁用"不是……而是……"句式；不要用"首先/其次/最后/此外/同时"机械排列段落；不要三连排比，不要把每节写成工整对仗的排比段。
7. 去泛化：少用"至关重要""意义重大""深刻影响""丰富多彩""极其震撼"这类大词虚词，换成具体的人、事、数字、时间、动作和结果。
8. 句子和段落长短错落：长短句交错，段落不要一样长，不要每段都是"总—分—总"并拔高收尾；相邻段落不要用相同的句式起头。
9. 少用破折号、比喻和形容词堆砌；用具体细节和事实说话，资料里有原话就直接引用。
10. 写完后默读一遍，把仍显模板化、口号化、空泛的句子改掉再输出。
11. 不要每节都用一个"转折/限定"段收尾（"但……尚未公开""取决于……""仍待观察"）；这种证据边界说明最多两三节出现一次，其余章节用事实、场景或引述自然收束。
12. 同一人物、机构的译名全文统一（不要一处写"本顿"、一处写"Joe Benton"）；前文已经讲过的事实和引用过的原话不要重复展开，需要呼应时一句话带过即可。
13. 不要用"换言之""简而言之"这类换词复述句，直接把意思写清楚。`;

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
  const prevLead = []; // 前文各段开头句，用于避免跨节重复同一事实/引述
  const usedQuotes = new Set();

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
          .filter((q) => !usedQuotes.has((q.text || '').slice(0, 12)))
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
${prevLead.length ? `\n前文已写过的内容（不要重复讲同一事实或原话，呼应时一句带过即可）：\n${prevLead.map((x) => `- ${x}`).join('\n')}` : ''}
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

    // 记录本节各段开头句（去掉标题），供后续章节避免重复
    for (const para of body.split(/\n{2,}/)) {
      const p = para.replace(/^##\s+.*$/gm, '').replace(/\s+/g, ' ').trim();
      if (p) prevLead.push(p.slice(0, 70));
    }
    for (const q of quotes) {
      const key = (q.text || '').slice(0, 12);
      if (key && body.includes(key)) usedQuotes.add(key);
    }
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

/**
 * 人工修改某一节正文：只替换这一节，重算该节与全文的字数和全文 Markdown。
 * 章节标题以 Markdown 里第一行的 "## " 为准，同步回 section.heading。
 */
export function applySectionEdit(article, sectionId, markdown) {
  const sec = article?.sections?.find((s) => s.id === sectionId);
  if (!sec) throw new Error('章节不存在');
  const md = String(markdown ?? '').replace(/\r\n/g, '\n').trim();
  if (!md) throw new Error('正文不能为空');

  sec.markdown = md;
  sec.words = countWords(md);
  const h = /^##\s+(.+)$/m.exec(md);
  if (h) sec.heading = h[1].trim();

  article.markdown = article.sections.map((s) => s.markdown).join('\n\n');
  article.words = countWords(article.markdown);
  return article;
}
