// 第 5 步：排版
// 把正文 + 选定配图 + 引用来源合成最终稿：Markdown（可复制）和 HTML（可预览/导出）。

const THEMES = {
  clean: { label: '简洁白', bg: '#ffffff', fg: '#1a1a1a', accent: '#2563eb', sub: '#6b7280' },
  paper: { label: '纸张米', bg: '#faf7f0', fg: '#2b2520', accent: '#9a6a3a', sub: '#857b6d' },
  night: { label: '夜读黑', bg: '#15171c', fg: '#e6e8ec', accent: '#60a5fa', sub: '#8b93a1' },
};

export const themeList = Object.entries(THEMES).map(([k, v]) => ({ key: k, label: v.label }));

/**
 * @param {{article, illustrations, research, cover?, options?:{theme?,showCredits?,showSources?,insertAt?}}} opts
 */
export function runLayout({ article, illustrations, research, cover = null, options = {} }) {
  const theme = THEMES[options.theme] || THEMES.clean;
  const showCredits = options.showCredits !== false;
  const showSources = options.showSources !== false;
  const insertAt = options.insertAt || 'after-first-paragraph';

  const picked = new Map();
  for (const s of illustrations?.sections || []) {
    const c = (s.candidates || []).find((x) => x.id === s.chosenId);
    if (c) picked.set(s.sectionId, c);
  }

  const mdParts = [];
  const htmlParts = [];

  // 标题区
  mdParts.push(`# ${article.title}`);
  if (article.subtitle) mdParts.push(`> ${article.subtitle}`);

  htmlParts.push(`<header class="hd">`);
  if (cover?.imageUrl) {
    htmlParts.push(`<img class="cover" src="${esc(cover.imageUrl)}" alt="封面">`);
    mdParts.unshift(`![封面](${cover.imageUrl})`);
  }
  htmlParts.push(`<h1>${esc(article.title)}</h1>`);
  if (article.subtitle) htmlParts.push(`<p class="sub">${esc(article.subtitle)}</p>`);
  htmlParts.push(
    `<p class="meta">${article.sections.length} 节 · 约 ${article.words} 字${research?.sources?.length ? ` · ${research.sources.length} 条参考资料` : ''}</p>`,
  );
  htmlParts.push(`</header>`);

  // 正文 + 配图
  for (const sec of article.sections) {
    const img = picked.get(sec.id);
    const blocks = splitBlocks(sec.markdown);
    const figMd = img ? figureMarkdown(img, showCredits) : '';
    const figHtml = img ? figureHtml(img, showCredits) : '';

    // 配图插在首段之后，读起来比堆在标题下更自然
    const pos = insertAt === 'after-heading' ? 1 : Math.min(2, blocks.length);

    blocks.forEach((b, i) => {
      if (i === pos && figMd) {
        mdParts.push(figMd);
        htmlParts.push(figHtml);
      }
      mdParts.push(b);
      htmlParts.push(blockToHtml(b));
    });

    // 段落太少时图还没插进去，补在末尾
    if (figMd && blocks.length <= pos) {
      mdParts.push(figMd);
      htmlParts.push(figHtml);
    }
  }

  // 参考资料
  if (showSources && research?.sources?.length) {
    const used = collectUsedIndexes(article, research.sources.length);
    const list = used.length ? used.map((i) => research.sources[i]).filter(Boolean) : research.sources;

    mdParts.push('## 参考资料');
    htmlParts.push('<h2>参考资料</h2><ol class="refs">');
    list.forEach((s, n) => {
      const idx = used.length ? used[n] : n;
      mdParts.push(`${n + 1}. [${s.title}](${s.url}) — ${s.site}${s.date ? `，${s.date}` : ''}`);
      htmlParts.push(
        `<li><a href="${esc(s.url)}" target="_blank" rel="noreferrer">${esc(s.title)}</a> <span class="src">${esc(s.site)}${s.date ? `，${esc(s.date)}` : ''}</span> <span class="idx">[${idx}]</span></li>`,
      );
    });
    htmlParts.push('</ol>');
  }

  const markdown = mdParts.join('\n\n');
  const html = wrapHtml(htmlParts.join('\n'), theme, article.title);

  return {
    theme: options.theme || 'clean',
    markdown,
    html,
    imageCount: picked.size,
    words: article.words,
  };
}

function collectUsedIndexes(article, total) {
  const set = new Set();
  for (const s of article.sections) {
    for (const n of s.sourceIndexes || []) if (n >= 0 && n < total) set.add(n);
    for (const m of (s.markdown || '').matchAll(/\[(\d{1,3})\]/g)) {
      const n = Number(m[1]);
      if (n >= 0 && n < total) set.add(n);
    }
  }
  return [...set].sort((a, b) => a - b);
}

function splitBlocks(md) {
  return String(md || '')
    .split(/\n{2,}/)
    .map((b) => b.trim())
    .filter(Boolean);
}

function figureMarkdown(img, showCredits) {
  const cap = img.caption || '';
  const credit = showCredits && img.credit?.text ? img.credit.text : '';
  const line = [cap, credit].filter(Boolean).join(' · ');
  return `![${escMd(cap)}](${img.imageUrl})${line ? `\n*${escMd(line)}*` : ''}`;
}

function figureHtml(img, showCredits) {
  const cap = img.caption || '';
  const credit = showCredits && img.credit?.text ? img.credit.text : '';
  const creditHtml = credit
    ? img.credit.url
      ? ` <a class="credit" href="${esc(img.credit.url)}" target="_blank" rel="noreferrer">${esc(credit)}</a>`
      : ` <span class="credit">${esc(credit)}</span>`
    : '';
  const tag = img.kind === 'generated' ? '<span class="tag gen">AI 示意图</span>' : '<span class="tag org">原图</span>';
  return `<figure><img src="${esc(img.imageUrl)}" alt="${esc(cap)}" loading="lazy"><figcaption>${tag}${esc(cap)}${creditHtml}</figcaption></figure>`;
}

// 够用的 Markdown→HTML：标题、引用、列表、段落、加粗/斜体/行内码/链接/图片
function blockToHtml(block) {
  const h = /^(#{1,4})\s+(.*)$/.exec(block);
  if (h) return `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`;

  if (/^>\s?/.test(block)) {
    return `<blockquote>${inline(block.replace(/^>\s?/gm, ''))}</blockquote>`;
  }

  if (/^(\s*[-*+]\s+)/.test(block)) {
    const items = block.split('\n').filter((l) => /^\s*[-*+]\s+/.test(l));
    return `<ul>${items.map((l) => `<li>${inline(l.replace(/^\s*[-*+]\s+/, ''))}</li>`).join('')}</ul>`;
  }

  if (/^\s*\d+\.\s+/.test(block)) {
    const items = block.split('\n').filter((l) => /^\s*\d+\.\s+/.test(l));
    return `<ol>${items.map((l) => `<li>${inline(l.replace(/^\s*\d+\.\s+/, ''))}</li>`).join('')}</ol>`;
  }

  if (/^!\[/.test(block)) return inline(block);

  return `<p>${inline(block)}</p>`;
}

function inline(text) {
  return esc(text)
    .replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img src="$2" alt="$1" loading="lazy">')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\n/g, '<br>');
}

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function escMd(s) {
  return String(s ?? '').replace(/([[\]()*_])/g, '\\$1');
}

function wrapHtml(body, t, title) {
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title>
<style>
  :root{--bg:${t.bg};--fg:${t.fg};--ac:${t.accent};--sub:${t.sub}}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
    font:17px/1.9 "PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;
    -webkit-font-smoothing:antialiased}
  .wrap{max-width:720px;margin:0 auto;padding:48px 20px 96px}
  .hd{margin-bottom:40px}
  .cover{width:100%;border-radius:12px;margin-bottom:28px;display:block}
  h1{font-size:34px;line-height:1.35;margin:0 0 12px;letter-spacing:-.01em}
  .sub{font-size:19px;color:var(--sub);margin:0 0 14px;line-height:1.6}
  .meta{font-size:13px;color:var(--sub);margin:0;padding-bottom:20px;border-bottom:1px solid color-mix(in srgb,var(--sub) 25%,transparent)}
  h2{font-size:23px;margin:44px 0 16px;padding-left:12px;border-left:4px solid var(--ac);line-height:1.4}
  h3{font-size:19px;margin:32px 0 12px}
  p{margin:0 0 20px;text-align:justify}
  strong{font-weight:600;color:var(--ac)}
  a{color:var(--ac);text-decoration:none;border-bottom:1px solid color-mix(in srgb,var(--ac) 35%,transparent)}
  blockquote{margin:24px 0;padding:14px 18px;border-left:3px solid var(--ac);
    background:color-mix(in srgb,var(--ac) 7%,transparent);border-radius:0 8px 8px 0;color:var(--sub)}
  ul,ol{padding-left:22px;margin:0 0 20px}
  li{margin:8px 0}
  code{background:color-mix(in srgb,var(--sub) 15%,transparent);padding:2px 6px;border-radius:4px;font-size:.9em}
  figure{margin:28px 0}
  figure img{width:100%;border-radius:10px;display:block}
  figcaption{font-size:13px;color:var(--sub);margin-top:10px;line-height:1.6;text-align:center}
  .tag{display:inline-block;font-size:11px;padding:2px 7px;border-radius:4px;margin-right:7px;vertical-align:1px}
  .tag.org{background:color-mix(in srgb,var(--ac) 16%,transparent);color:var(--ac)}
  .tag.gen{background:color-mix(in srgb,var(--sub) 20%,transparent);color:var(--sub)}
  .credit{color:var(--sub);border:0}
  .refs{font-size:14px;color:var(--sub)}
  .refs li{margin:10px 0}
  .refs .src{opacity:.75}
  .refs .idx{opacity:.5;font-size:12px}
</style></head>
<body><article class="wrap">
${body}
</article></body></html>`;
}
