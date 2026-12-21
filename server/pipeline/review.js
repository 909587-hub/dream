// 正文评审（参考）：确定性规则检查 + 独立评审模型打分。
// 分数只是参考，用来横向比较提示词改动前后的效果，不是权威结论。

import { completeJSON } from '../providers/llm.js';
import { resolveRole } from '../config.js';
import { countWords } from './content.js';

// ---------- 规则检查（纯函数，可单测） ----------

const CLICHES = [
  '本节将介绍', '本章将', '综上所述', '值得注意的是', '由此可见', '不难发现',
  '总的来说', '总而言之', '换言之', '简而言之', '毋庸置疑', '毫无疑问',
  '在当今', '随着…的发展', '让我们一起', '首先，', '其次，', '最后，', '此外，', '同时，',
];

const ENDING_MARKERS = /(尚未|尚不能|尚待|仍待|仍存|还需|仍有待|取决于|不透明|未公开|无法独立|无证据|尚无证据)/;

const COLON_HEADING = /[：:]/;
const CN_NUMBER_PREFIX = /^[一二三四五六七八九十]+[、.．]/;

/** 规则检查：不需要模型，确定、可复现 */
export function runRuleChecks({ article, outline, research } = {}) {
  const sections = article?.sections || [];
  const fullText = sections.map((s) => s.markdown || '').join('\n\n');
  const words = countWords(fullText);
  const paragraphs = fullText
    .split(/\n{2,}/)
    .map((p) => p.replace(/^#{1,4}\s+/gm, '').replace(/\s+/g, ' ').trim())
    .filter(Boolean);

  const items = [];
  const push = (key, label, level, count, examples = [], detail = '') =>
    items.push({ key, label, level, count, examples: examples.slice(0, 5), detail });

  // 1) 套话 / 模板过渡 / 禁用句式
  const clicheHits = [];
  for (const phrase of CLICHES) {
    if (phrase.includes('…')) continue;
    let idx = fullText.indexOf(phrase);
    while (idx >= 0 && clicheHits.length < 20) {
      clicheHits.push({ phrase, context: fullText.slice(Math.max(0, idx - 8), idx + phrase.length + 8).replace(/\s+/g, ' ') });
      idx = fullText.indexOf(phrase, idx + phrase.length);
    }
  }
  for (const re of [/不是[^。！？\n]{1,24}而是/, /第一[，、][^。！？\n]{0,60}第二[，、]/]) {
    const m = re.exec(fullText);
    if (m) clicheHits.push({ phrase: m[0].slice(0, 24), context: fullText.slice(Math.max(0, m.index - 6), m.index + m[0].length + 6).replace(/\s+/g, ' ') });
  }
  push('cliche', '套话与模板过渡', clicheHits.length ? 'warn' : 'ok', clicheHits.length,
    clicheHits.map((h) => `${h.phrase}：…${h.context}…`));

  // 2) 标题句式：冒号式数量、中文序号
  const headings = sections.map((s) => s.heading || /^##\s+(.+)$/m.exec(s.markdown || '')?.[1] || '');
  const colonHeadings = headings.filter((h) => COLON_HEADING.test(h));
  const numberedHeadings = headings.filter((h) => CN_NUMBER_PREFIX.test(h));
  push('headings', '标题句式', colonHeadings.length > 1 || numberedHeadings.length ? 'warn' : 'ok',
    colonHeadings.length + numberedHeadings.length,
    [
      colonHeadings.length > 1 ? `冒号式标题 ${colonHeadings.length}/${headings.length}：${colonHeadings.slice(0, 3).join(' / ')}` : '',
      numberedHeadings.length ? `带中文序号：${numberedHeadings.slice(0, 3).join(' / ')}` : '',
    ].filter(Boolean));

  // 3) 每节用"转折限定段"收尾的节数
  let caveatEndings = 0;
  const caveatExamples = [];
  for (const s of sections) {
    const ps = (s.markdown || '').split(/\n{2,}/).map((x) => x.trim()).filter(Boolean);
    const last = ps[ps.length - 1] || '';
    if (ENDING_MARKERS.test(last) && /(但|然而|不过|只是|唯)/.test(last)) {
      caveatEndings++;
      caveatExamples.push(`${s.heading}：…${last.slice(-36)}`);
    }
  }
  push('endings', '收尾段句式重复', caveatEndings > Math.max(2, Math.ceil(sections.length / 2)) ? 'warn' : 'ok',
    caveatEndings, caveatExamples, `共 ${sections.length} 节，其中 ${caveatEndings} 节以转折限定段收尾`);

  // 4) 段落长短变化
  const lengths = paragraphs.map((p) => countWords(p));
  const mean = lengths.length ? lengths.reduce((a, b) => a + b, 0) / lengths.length : 0;
  const sd = lengths.length ? Math.sqrt(lengths.reduce((a, b) => a + (b - mean) ** 2, 0) / lengths.length) : 0;
  const cv = mean ? sd / mean : 0;
  push('variation', '段落长短变化', lengths.length > 3 && cv < 0.3 ? 'warn' : 'ok', Math.round(cv * 100),
    [], `平均 ${Math.round(mean)} 字/段，变异系数 ${cv.toFixed(2)}（低于 0.30 说明段落过于整齐）`);

  // 5) [n] 引用标注
  const citeRe = /\[(\d{1,3})\]/g;
  const cites = [...fullText.matchAll(citeRe)].map((m) => Number(m[1]));
  const sourceCount = research?.sources?.length || 0;
  const invalid = sourceCount ? cites.filter((n) => n >= sourceCount) : [];
  const sectionsWithoutCite = sections
    .filter((s) => (s.sourceIndexes || []).length > 0 && !/\[\d{1,3}\]/.test(s.markdown || ''))
    .map((s) => s.heading);
  push('citations', '引用标注', invalid.length || sectionsWithoutCite.length ? 'warn' : 'ok',
    invalid.length + sectionsWithoutCite.length,
    [
      invalid.length ? `越界编号：${[...new Set(invalid)].join(',')}（共 ${sourceCount} 条资料）` : '',
      sectionsWithoutCite.length ? `该引用资料但正文无标注：${sectionsWithoutCite.slice(0, 3).join(' / ')}` : '',
    ].filter(Boolean),
    `全文 [n] 标注 ${cites.length} 处，涉及 ${new Set(cites).size} 条资料`);

  // 6) 跨节重复片段：14 字窗口在多个章节出现
  const norm = (t) => t.replace(/[\s*#>\[\]()（）「」""''，。；：、!?！？\-—]/g, '');
  const seen = new Map(); // 片段 -> Set(sectionIdx)
  sections.forEach((s, si) => {
    const text = norm(s.markdown || '');
    for (let i = 0; i + 14 <= text.length; i += 2) {
      const w = text.slice(i, i + 14);
      if (!seen.has(w)) seen.set(w, new Set());
      seen.get(w).add(si);
    }
  });
  const dupeWindows = [...seen.entries()].filter(([, set]) => set.size > 1);
  // 合并重叠片段，取若干代表
  const dupeExamples = [];
  for (const [w] of dupeWindows) {
    if (dupeExamples.some((e) => e.includes(w) || w.includes(e))) continue;
    dupeExamples.push(w);
    if (dupeExamples.length >= 5) break;
  }
  push('duplication', '跨节重复片段', dupeExamples.length ? 'warn' : 'ok', dupeWindows.length, dupeExamples);

  // 7) 破折号密度
  const dashCount = (fullText.match(/——/g) || []).length;
  push('dashes', '破折号密度', words > 300 && dashCount > Math.ceil(words / 400) ? 'warn' : 'ok',
    dashCount, [], `全文 ${dashCount} 处，约每 ${dashCount ? Math.round(words / dashCount) : '∞'} 字一处`);

  // 8) 章节字数 vs 大纲预算
  const budgetOff = [];
  if (outline?.sections?.length) {
    sections.forEach((s, i) => {
      const budget = outline.sections[i]?.wordBudget || 0;
      if (!budget) return;
      const actual = countWords(s.markdown || '');
      if (actual > budget * 1.5 || actual < budget * 0.5) {
        budgetOff.push(`${s.heading}：${actual}/${budget} 字`);
      }
    });
  }
  push('budget', '章节字数偏离大纲', budgetOff.length > 1 ? 'warn' : 'ok', budgetOff.length, budgetOff);

  const warns = items.filter((x) => x.level === 'warn').length;
  return { words, paragraphs: paragraphs.length, warns, items };
}

// ---------- 评审模型 ----------

const JUDGE_SYSTEM = `你是资深中文编辑，负责给一篇待发布的文章做独立评审。你只做参考性评价，不打官腔，不放水也不吹毛求疵。
评分标准（1-5 分）：
1 = 明显模板腔/空话多，像机器批量生成
2 = 有信息但机器腔明显，读者能看出来是 AI
3 = 及格，事实和结构过关，文风普通
4 = 读起来像有经验的编辑写的，几乎看不出机器痕迹
5 = 资深记者/编辑亲笔，有判断、有细节、有节奏
校准：大多数达标文章的分数应落在 3-4 分；只有通读后确实找不到一处可改进的表达问题才给 5 分，不要客套抬分。

只返回 JSON：
{
  "overall": 1-5 的整数,
  "dimensions": [
    { "key": "naturalness", "label": "自然度/人味", "score": 1-5, "reason": "一句话，指出具体依据" },
    { "key": "substance", "label": "信息量与具体性", "score": 1-5, "reason": "一句话" },
    { "key": "structure", "label": "结构与衔接", "score": 1-5, "reason": "一句话" },
    { "key": "faithfulness", "label": "事实克制与引用", "score": 1-5, "reason": "一句话" }
  ],
  "strengths": ["写得好的具体之处，最多 3 条，每条引用或指向原文"],
  "issues": [
    { "quote": "原文里的问题片段（逐字摘录，不超过 40 字）", "problem": "问题是什么", "suggestion": "怎么改" }
  ],
  "summary": "一到两句话总评"
}
issues 最多 5 条，按严重程度排序；没有真问题就返回空数组，不要凑数。`;

function normalizeJudge(data) {
  const clamp = (n) => Math.max(1, Math.min(5, Math.round(Number(n) || 0) || 0));
  const dims = Array.isArray(data.dimensions) ? data.dimensions : [];
  return {
    overall: clamp(data.overall),
    dimensions: dims
      .filter((d) => d && d.score != null)
      .map((d) => ({
        key: String(d.key || ''),
        label: String(d.label || d.key || '维度'),
        score: clamp(d.score),
        reason: String(d.reason || ''),
      })),
    strengths: (Array.isArray(data.strengths) ? data.strengths : []).map(String).filter(Boolean).slice(0, 3),
    issues: (Array.isArray(data.issues) ? data.issues : [])
      .filter((x) => x && (x.problem || x.quote))
      .map((x) => ({
        quote: String(x.quote || ''),
        problem: String(x.problem || ''),
        suggestion: String(x.suggestion || ''),
      }))
      .slice(0, 5),
    summary: String(data.summary || ''),
  };
}

/**
 * @param {{article, outline?, research?, onProgress?:Function}} opts
 */
export async function runReview({ article, outline, research, onProgress = () => {} }) {
  if (!article?.markdown) throw new Error('还没有正文可评审');

  onProgress({ stage: 'rules', message: '正在做规则检查…' });
  const rules = runRuleChecks({ article, outline, research });

  let judge = null;
  let judgeError = null;
  let model = null;
  try {
    const r = resolveRole('reviewer');
    model = { role: 'reviewer', provider: r.providerName, model: r.model };
  } catch { /* ignore */ }

  if (!model) {
    judgeError = '未配置 reviewer 角色（config/models.json）';
  } else {
    onProgress({ stage: 'judge', message: `正在调用评审模型 ${model.model} 打分…` });
    try {
      const outlineBrief = (outline?.sections || [])
        .map((s, i) => `${i + 1}. ${s.heading}${s.summary ? ` —— ${s.summary}` : ''}`)
        .join('\n');
      const prompt = `文章标题：${outline?.title || article.title || '（未命名）'}
${outline?.angle ? `核心角度：${outline.angle}` : ''}
${outline?.tone ? `目标文风：${outline.tone}` : ''}
${outlineBrief ? `\n全文大纲：\n${outlineBrief}\n` : ''}
正文：
${article.markdown}`;
      const { data } = await completeJSON('reviewer', { system: JUDGE_SYSTEM, prompt });
      judge = normalizeJudge(data);
    } catch (e) {
      judgeError = e.message || String(e);
    }
  }

  onProgress({ stage: 'judge', message: '评审完成' });
  return {
    generatedAt: new Date().toISOString(),
    words: rules.words,
    model,
    rules,
    judge,
    judgeError,
    note: '评审模型与写作模型分开配置，分数仅作参考，不作为权威结论；最终以人工判断为准。',
  };
}
