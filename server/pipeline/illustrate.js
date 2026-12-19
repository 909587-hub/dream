// 第 4 步：按章节找配图
// 优先真实原图：搜新闻报道页/官网页 → 抓页面里的大图 → 校验可用性 → 打分排序
//               →（可选）让视觉模型判断是否真的贴题 → 搜不到再回退 AI 生成示意图。
// 每节返回**候选列表**，默认选第一张，用户可在界面上换图。

import { config } from '../config.js';
import { search } from '../providers/search.js';
import { extractImages, probeImage, hostOf } from '../providers/scrape.js';
import { generateImage, downloadAsset } from '../providers/image.js';
import { complete } from '../providers/llm.js';

const policy = () => config.imagePolicy || {};

/**
 * @param {{article, outline, onProgress?:Function, verify?:boolean}} opts
 */
export async function runIllustrate({ article, outline, onProgress = () => {}, verify = false }) {
  const sections = article.sections;
  const results = [];
  let degraded = false;
  const notes = new Set();

  for (let i = 0; i < sections.length; i++) {
    const sec = sections[i];
    onProgress({
      stage: 'section',
      index: i,
      total: sections.length,
      message: `正在为第 ${i + 1}/${sections.length} 节找配图：${sec.heading}`,
    });

    const query = buildQuery({ article, section: sec });
    const res = await search(query, { limit: 6, intent: 'image' }).catch(() => null);
    if (res?.degraded) degraded = true;
    if (res?.note) notes.add(res.note);

    const pages = (res?.hits || []).filter((h) => !h.placeholder);
    let candidates = [];

    if (pages.length) {
      onProgress({ stage: 'scrape', index: i, message: `正在从 ${pages.length} 个页面提取原图…` });
      candidates = await collectFromPages(pages, sec);
    }

    if (verify && candidates.length) {
      onProgress({ stage: 'verify', index: i, message: '正在用视觉模型核对配图是否贴题…' });
      candidates = await visionRank(candidates, sec, article);
    }

    let chosen = candidates[0] || null;
    let generated = null;

    if (!chosen && policy().fallbackToGenerated !== false) {
      onProgress({ stage: 'generate', index: i, message: '未找到合适原图，正在生成示意图…' });
      generated = await makeIllustration(sec, article, i).catch((e) => ({ error: e.message }));
      if (generated && !generated.error) {
        chosen = generated;
        candidates = [generated];
      }
    }

    results.push({
      sectionId: sec.id,
      heading: sec.heading,
      query,
      chosenId: chosen?.id || null,
      candidates,
      error: !chosen ? (generated?.error || '未找到可用配图') : '',
    });
  }

  return {
    sections: results,
    degraded,
    note: [...notes].join('；'),
  };
}

// ---------- 候选收集 ----------

function buildQuery({ article, section }) {
  const hint = section.imageHint?.trim();
  if (hint) return hint;
  return `${article.title} ${section.heading} 现场 照片`;
}

async function collectFromPages(pages, section) {
  const per = policy().candidatesPerSection || 6;

  // 并发抓取各个页面的图
  const extracted = await Promise.all(
    pages.slice(0, 5).map((p) =>
      extractImages(p.url, { limit: 4 })
        .then((imgs) => imgs.map((im) => ({ ...im, pageSnippet: p.snippet, pageDate: p.date })))
        .catch(() => []),
    ),
  );

  // 同一张图可能出现在多个页面，按图片 URL 去重
  const flat = [];
  const seen = new Set();
  for (const list of extracted) {
    for (const im of list) {
      if (seen.has(im.imageUrl)) continue;
      seen.add(im.imageUrl);
      flat.push(im);
    }
  }

  // 并发校验可访问性和尺寸，淘汰死链和小图
  const minWidth = policy().minWidth || 600;
  const probed = await Promise.all(
    flat.slice(0, per * 3).map(async (im) => {
      const p = await probeImage(im.imageUrl, { minWidth });
      return p.ok ? { ...im, ...p } : null;
    }),
  );

  return probed
    .filter(Boolean)
    .map((im) => ({
      id: hashId(im.imageUrl),
      kind: 'original',
      imageUrl: im.imageUrl,
      pageUrl: im.pageUrl,
      pageTitle: im.pageTitle,
      caption: im.caption || im.pageTitle,
      siteName: im.siteName || hostOf(im.pageUrl),
      width: im.width,
      height: im.height,
      bytes: im.bytes,
      score: scoreCandidate(im, section),
      credit: buildCredit(im),
    }))
    .sort((a, b) => b.score - a.score)
    .slice(0, policy().candidatesPerSection || 6);
}

function scoreCandidate(im, section) {
  let score = im.score || 0;

  // 权威站点加权——这正是"新闻报道、官网原图"的核心诉求
  const host = hostOf(im.pageUrl);
  const trusted = policy().trustedDomainHint || [];
  if (trusted.some((d) => host.endsWith(d))) score += 60;
  if (/\.(gov|edu)(\.[a-z]{2})?$/.test(host)) score += 40;

  // 有图注的通常是正文配图，不是装饰图
  if (im.caption && im.caption.length > 8) score += 25;

  // 画面越大越可能是正文主图
  if (im.width) {
    if (im.width >= 1600) score += 30;
    else if (im.width >= 1000) score += 18;
    else if (im.width >= 700) score += 8;
  }

  // 横图更适合文章配图
  if (im.width && im.height) {
    const ratio = im.width / im.height;
    if (ratio >= 1.2 && ratio <= 2.2) score += 15;
    else if (ratio < 0.7) score -= 15;
  }

  // 图注/标题与章节关键词重合
  const text = `${im.caption || ''} ${im.pageTitle || ''}`;
  for (const kw of keywords(section)) {
    if (kw.length >= 2 && text.includes(kw)) score += 10;
  }

  return score;
}

function keywords(section) {
  const src = `${section.heading} ${section.imageHint || ''}`;
  return [
    ...(src.match(/[一-龥]{2,6}/g) || []),
    ...(src.match(/[A-Za-z][A-Za-z0-9]{2,}/g) || []),
  ].slice(0, 12);
}

function buildCredit(im) {
  const site = im.siteName || hostOf(im.pageUrl);
  return {
    text: `图片来源：${site}${im.pageTitle ? ` —《${im.pageTitle}》` : ''}`,
    url: im.pageUrl,
  };
}

// ---------- 视觉复核（可选，较慢） ----------

const VISION_SYSTEM = `你在为文章章节挑选配图。看图后判断它是否真的贴合章节主题。
只返回 JSON：{"fit": 0-100 的贴合度分数, "reason": "一句话理由", "caption": "适合放在文章里的中文图注"}
评分标准：画面主体与章节主题直接相关得高分；无关的风景、人物特写、纯色块、广告、截图得低分。`;

async function visionRank(candidates, section, article) {
  const top = candidates.slice(0, 4);
  const judged = await Promise.all(
    top.map(async (c) => {
      try {
        const { text } = await complete('vision', {
          system: VISION_SYSTEM,
          prompt: `文章：${article.title}\n章节：${section.heading}\n期望画面：${section.imageHint || '（未指定）'}\n请判断这张图是否合适。`,
          images: [c.imageUrl],
        });
        const m = /\{[\s\S]*\}/.exec(text);
        if (!m) return c;
        const v = JSON.parse(m[0]);
        const fit = Number(v.fit);
        return {
          ...c,
          score: c.score + (Number.isFinite(fit) ? fit : 0),
          visionFit: Number.isFinite(fit) ? fit : null,
          visionReason: v.reason || '',
          caption: v.caption || c.caption,
        };
      } catch {
        return c;
      }
    }),
  );

  return [...judged, ...candidates.slice(4)].sort((a, b) => b.score - a.score);
}

// ---------- AI 生成兜底 ----------

async function makeIllustration(section, article, index) {
  const prompt = `为一篇中文文章绘制章节配图，写实新闻摄影风格，画面干净专业，不要出现任何文字和水印。
文章主题：${article.title}
本节主题：${section.heading}
画面内容：${section.imageHint || section.heading}`;

  const img = await generateImage({ prompt, size: '1600x900' });
  const local = await downloadAsset(img.url, `illu-${Date.now()}-${index}`).catch(() => img.url);

  return {
    id: hashId(local + index),
    kind: 'generated',
    imageUrl: local,
    remoteUrl: img.url,
    caption: `示意图：${section.heading}`,
    siteName: 'AI 生成',
    score: 0,
    credit: { text: `示意图由 ${img.model} 生成，非真实照片`, url: '' },
  };
}

function hashId(s) {
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
  return `img${h.toString(36)}`;
}
