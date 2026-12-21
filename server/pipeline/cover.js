// 第 6 步：封面生成
// 先让文本模型读完正文，提炼出"画面创意"，再把创意 + 文中真实配图（素材）一起喂给图片模型。
// 用真实配图当参考图，封面的主体、配色会和文章内容真正对得上，而不是凭标题臆想。

import { completeJSON } from '../providers/llm.js';
import { generateImage, downloadAsset } from '../providers/image.js';

const BRIEF_SYSTEM = `你是杂志美术指导。读完文章后，为它设计封面画面和封面文案。
只返回 JSON：
{
  "concept": "一句话说明封面的核心视觉创意",
  "subject": "画面主体是什么（具体可画的事物，不要抽象概念）",
  "scene": "环境、构图、视角",
  "palette": "主色调描述",
  "mood": "情绪氛围",
  "summary": "封面摘要，一句话概括全文核心结论，20~40 字中文，适合直接印在封面上",
  "negative": "画面中绝对不该出现的东西"
}
要求：
1. subject 必须是能画出来的具体物体/场景，不要"科技感""未来"这类空词。
2. 构图要为标题和摘要留出干净、显眼的放字区域（如上方、左侧或底部）。
3. 画面中除封面标题与摘要外，不得出现任何其他文字、字母、数字、水印、logo。
4. summary 必须基于正文实际内容，不要空话套话，不要加引号。`;

const STYLES = {
  photo: { label: '写实摄影', hint: '写实新闻摄影风格，自然光，浅景深，高细节，真实质感' },
  editorial: { label: '杂志插画', hint: '现代杂志编辑插画风格，几何构成，扁平高级配色，克制留白' },
  tech: { label: '科技质感', hint: '科技产品大片风格，冷调金属与玻璃质感，精准布光，暗背景' },
  minimal: { label: '极简海报', hint: '极简主义海报，大面积留白，单一主体，强对比，构图克制' },
};

export const styleList = Object.entries(STYLES).map(([k, v]) => ({ key: k, label: v.label }));

/**
 * @param {{article, illustrations, options?:{style?,size?,count?,extra?,useMaterials?}}} opts
 */
export async function runCover({ article, illustrations, options = {} }) {
  const style = STYLES[options.style] || STYLES.editorial;
  const size = options.size || '2048x1152';
  const count = Math.min(Math.max(Number(options.count) || 2, 1), 4);
  const useMaterials = options.useMaterials !== false;

  // 1) 读正文，提炼画面创意
  const excerpt = article.sections
    .map((s) => `## ${s.heading}\n${stripMd(s.markdown).slice(0, 400)}`)
    .join('\n\n')
    .slice(0, 6000);

  let brief;
  try {
    const { data } = await completeJSON('outline', {
      system: BRIEF_SYSTEM,
      prompt: `标题：${article.title}
${article.subtitle ? `导语：${article.subtitle}\n` : ''}
正文节选：
${excerpt}

期望风格：${style.label}${options.extra ? `\n额外要求：${options.extra}` : ''}`,
    });
    brief = {
      concept: data.concept || '',
      subject: data.subject || article.title,
      scene: data.scene || '',
      palette: data.palette || '',
      mood: data.mood || '',
      summary: String(data.summary || '').replace(/^["「『]|["」』]$/g, '').trim(),
      negative: data.negative || '',
    };
  } catch (e) {
    brief = {
      concept: `围绕「${article.title}」的主题视觉`,
      subject: article.title,
      scene: '居中构图，上方留出标题空间',
      palette: '',
      mood: '',
      summary: article.subtitle || '',
      negative: '',
      error: e.message,
    };
  }

  // 封面文字：标题 + 摘要（可在 options 里覆盖，摘要缺省时退回导语）
  const title = String(options.title ?? '').trim() || article.title || '';
  const summary = String(options.summary ?? '').trim() || brief.summary || article.subtitle || '';
  brief.summary = summary;

  // 2) 取文中真实配图当参考素材
  const materials = useMaterials ? pickMaterials(illustrations) : [];

  // 3) 组 prompt 出图
  const prompt = buildPrompt({ brief, style, hasRef: materials.length > 0, title, summary });

  const variants = [];
  for (let i = 0; i < count; i++) {
    try {
      const img = await generateImage({
        prompt: i === 0 ? prompt : `${prompt}\n换一个不同的构图与视角。`,
        size,
        refImages: materials,
      });
      const local = await downloadAsset(img.url, `cover-${Date.now()}-${i}`).catch(() => img.url);
      variants.push({
        id: `cv${i}`,
        imageUrl: local,
        remoteUrl: img.url,
        size: img.size,
        model: img.model,
      });
    } catch (e) {
      variants.push({ id: `cv${i}`, error: e.message });
    }
  }

  const ok = variants.filter((v) => v.imageUrl);
  return {
    brief,
    coverText: { title, summary },
    prompt,
    style: options.style || 'editorial',
    size,
    materials,
    variants,
    chosenId: ok[0]?.id || null,
    error: ok.length ? '' : variants.find((v) => v.error)?.error || '封面生成失败',
  };
}

/** 优先用真实原图当参考，AI 生成的示意图参考价值低 */
function pickMaterials(illustrations) {
  const out = [];
  for (const s of illustrations?.sections || []) {
    const c = (s.candidates || []).find((x) => x.id === s.chosenId);
    if (c?.kind === 'original' && /^https?:/.test(c.imageUrl)) out.push(c.imageUrl);
  }
  return out.slice(0, 3);
}

export function buildPrompt({ brief, style, hasRef, title, summary }) {
  const lines = [
    '设计一张横版文章封面图，封面画面上必须排版出给定的中文标题和摘要文字。',
    `视觉创意：${brief.concept}`,
    `画面主体：${brief.subject}`,
  ];
  if (brief.scene) lines.push(`构图与环境：${brief.scene}`);
  if (brief.palette) lines.push(`色调：${brief.palette}`);
  if (brief.mood) lines.push(`氛围：${brief.mood}`);
  lines.push(`风格：${style.hint}`);
  if (hasRef) {
    lines.push('参考图提供的是文章中的真实画面素材，请沿用其中的主体特征与色彩气质，但重新构图，不要直接拼贴或复制参考图。');
  }
  lines.push('构图上方或一侧留出干净、显眼的区域用于排版标题和摘要，文字区域不要被主体遮挡。');
  lines.push('画面中必须准确渲染以下中文文字，逐字照排，不得增删改字、不得错别字：');
  lines.push(`主标题（大号粗体、醒目）：${title}`);
  if (summary) lines.push(`内容摘要（较小字号，一行或两行）：${summary}`);
  lines.push('文字层级：主标题最大最醒目，摘要字号明显小于标题，排版整齐、清晰易读，与画面整体风格协调。');
  lines.push(
    `严格禁止：除上述主标题和内容摘要外的任何其他文字、字幕、字母、数字、logo、水印、二维码、边框${brief.negative ? `；${brief.negative}` : ''}。`,
  );
  return lines.join('\n');
}

function stripMd(md) {
  return String(md || '')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*`>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}
