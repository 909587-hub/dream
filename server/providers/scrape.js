// 网页原图抓取：给定新闻/官网页面 URL，提取页面里的正文大图 + 来源信息。
// 零依赖，正则解析 HTML —— 只需要图片地址和少量元数据，不需要完整 DOM。

const UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36';

async function fetchHTML(url) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 30_000);
  try {
    const res = await fetch(url, {
      signal: ctrl.signal,
      redirect: 'follow',
      headers: { 'User-Agent': UA, Accept: 'text/html,application/xhtml+xml' },
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const type = res.headers.get('content-type') || '';
    if (!type.includes('html')) throw new Error(`非 HTML 页面（${type}）`);
    return { html: await res.text(), finalUrl: res.url || url };
  } finally {
    clearTimeout(timer);
  }
}

/**
 * 从一个网页里提取候选原图。
 * @returns {Promise<Array<{imageUrl, pageUrl, pageTitle, caption, siteName, score}>>}
 */
export async function extractImages(url, { limit = 8 } = {}) {
  let html, finalUrl;
  try {
    ({ html, finalUrl } = await fetchHTML(url));
  } catch {
    return [];
  }

  const pageTitle = decodeEntities(
    meta(html, 'og:title') || tag(html, 'title') || '',
  ).trim();
  const siteName = decodeEntities(meta(html, 'og:site_name') || hostOf(finalUrl));

  const found = new Map(); // imageUrl -> candidate

  const add = (raw, caption, score) => {
    const abs = absolutize(raw, finalUrl);
    if (!abs || !looksLikeContentImage(abs)) return;
    const prev = found.get(abs);
    if (prev) {
      if (score > prev.score) prev.score = score;
      if (!prev.caption && caption) prev.caption = caption;
      return;
    }
    found.set(abs, {
      imageUrl: abs,
      pageUrl: finalUrl,
      pageTitle,
      siteName,
      caption: (caption || '').trim().slice(0, 200),
      score,
    });
  };

  // 1) og:image / twitter:image —— 媒体给出的首图，通常就是报道配图，权重最高
  for (const key of ['og:image', 'og:image:secure_url', 'twitter:image', 'twitter:image:src']) {
    const v = meta(html, key);
    if (v) add(v, pageTitle, 100);
  }

  // 2) <figure> 里的图 + <figcaption> —— 带图注的正文图，新闻站的标准结构
  const figureRe = /<figure[^>]*>([\s\S]{0,4000}?)<\/figure>/gi;
  let fm;
  while ((fm = figureRe.exec(html))) {
    const block = fm[1];
    const cap = decodeEntities(stripTags(capture(block, /<figcaption[^>]*>([\s\S]*?)<\/figcaption>/i)));
    for (const src of imgSrcs(block)) add(src, cap, 80);
  }

  // 3) 正文里的普通 <img>
  for (const { src, alt } of imgTags(html)) add(src, decodeEntities(alt), 40);

  return [...found.values()].sort((a, b) => b.score - a.score).slice(0, limit);
}

/** 校验图片可访问且够大，顺带拿到真实体积 */
export async function probeImage(imageUrl, { minWidth = 600 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 20_000);
  try {
    const res = await fetch(imageUrl, {
      signal: ctrl.signal,
      headers: { 'User-Agent': UA, Referer: originOf(imageUrl) },
    });
    if (!res.ok) return { ok: false, reason: `HTTP ${res.status}` };
    const type = res.headers.get('content-type') || '';
    if (!type.startsWith('image/')) return { ok: false, reason: `非图片（${type}）` };

    const buf = Buffer.from(await res.arrayBuffer());
    if (buf.length < 8000) return { ok: false, reason: '文件过小，可能是图标' };

    const dim = imageSize(buf);
    if (dim && dim.width < minWidth) {
      return { ok: false, reason: `宽度仅 ${dim.width}px，低于 ${minWidth}px` };
    }
    return { ok: true, bytes: buf.length, contentType: type, ...(dim || {}) };
  } catch (e) {
    return { ok: false, reason: e.name === 'AbortError' ? '下载超时' : e.message };
  } finally {
    clearTimeout(timer);
  }
}

/** 读 JPEG / PNG / GIF / WebP 文件头拿宽高，不依赖图像库 */
export function imageSize(buf) {
  // PNG
  if (buf.length > 24 && buf.readUInt32BE(0) === 0x89504e47) {
    return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
  }
  // GIF
  if (buf.length > 10 && buf.toString('ascii', 0, 3) === 'GIF') {
    return { width: buf.readUInt16LE(6), height: buf.readUInt16LE(8) };
  }
  // WebP (VP8X / VP8 / VP8L)
  if (buf.length > 30 && buf.toString('ascii', 0, 4) === 'RIFF' && buf.toString('ascii', 8, 12) === 'WEBP') {
    const fmt = buf.toString('ascii', 12, 16);
    if (fmt === 'VP8X') {
      return {
        width: 1 + (buf[24] | (buf[25] << 8) | (buf[26] << 16)),
        height: 1 + (buf[27] | (buf[28] << 8) | (buf[29] << 16)),
      };
    }
    if (fmt === 'VP8 ') {
      return { width: buf.readUInt16LE(26) & 0x3fff, height: buf.readUInt16LE(28) & 0x3fff };
    }
    if (fmt === 'VP8L') {
      const b = buf.readUInt32LE(21);
      return { width: (b & 0x3fff) + 1, height: ((b >> 14) & 0x3fff) + 1 };
    }
  }
  // JPEG：扫 SOFn 段
  if (buf.length > 4 && buf[0] === 0xff && buf[1] === 0xd8) {
    let i = 2;
    while (i < buf.length - 9) {
      if (buf[i] !== 0xff) { i++; continue; }
      const marker = buf[i + 1];
      if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
        return { height: buf.readUInt16BE(i + 5), width: buf.readUInt16BE(i + 7) };
      }
      i += 2 + buf.readUInt16BE(i + 2);
    }
  }
  return null;
}

// ---------- HTML 解析小工具 ----------

function meta(html, prop) {
  const re = new RegExp(
    `<meta[^>]+(?:property|name)\\s*=\\s*["']${prop}["'][^>]*>`,
    'i',
  );
  const m = re.exec(html);
  if (!m) return '';
  return capture(m[0], /content\s*=\s*["']([^"']+)["']/i);
}

function tag(html, name) {
  return stripTags(capture(html, new RegExp(`<${name}[^>]*>([\\s\\S]*?)</${name}>`, 'i')));
}

function capture(text, re) {
  const m = re.exec(text || '');
  return m ? m[1] : '';
}

function stripTags(s) {
  return (s || '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

function* imgTags(html) {
  const re = /<img\b[^>]*>/gi;
  let m;
  while ((m = re.exec(html))) {
    const t = m[0];
    const src =
      capture(t, /\bsrc\s*=\s*["']([^"']+)["']/i) ||
      capture(t, /\bdata-src\s*=\s*["']([^"']+)["']/i) ||
      capture(t, /\bdata-original\s*=\s*["']([^"']+)["']/i) ||
      firstFromSrcset(capture(t, /\bsrcset\s*=\s*["']([^"']+)["']/i));
    if (src) yield { src, alt: capture(t, /\balt\s*=\s*["']([^"']*)["']/i) };
  }
}

function imgSrcs(block) {
  return [...imgTags(block)].map((x) => x.src);
}

// srcset 取最大的那张
function firstFromSrcset(srcset) {
  if (!srcset) return '';
  const best = srcset
    .split(',')
    .map((p) => p.trim().split(/\s+/))
    .map(([u, w]) => ({ u, w: parseInt(w, 10) || 0 }))
    .sort((a, b) => b.w - a.w)[0];
  return best?.u || '';
}

function absolutize(src, base) {
  if (!src) return '';
  const s = src.trim();
  if (s.startsWith('data:')) return '';
  try {
    return new URL(s, base).href;
  } catch {
    return '';
  }
}

// 滤掉图标、广告、占位、追踪像素
const JUNK = /(sprite|logo|icon|favicon|avatar|placeholder|blank|spacer|pixel|tracking|advert|banner|qrcode|watermark|emoji|button)/i;

function looksLikeContentImage(url) {
  if (!/^https?:/i.test(url)) return false;
  if (JUNK.test(url)) return false;
  if (/\.svg(?:[?#]|$)/i.test(url)) return false;
  // 形如 _60x60. / -100x100. 的缩略图
  if (/[_-](\d{1,3})x(\d{1,3})\./i.test(url)) return false;
  return true;
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return '';
  }
}

function decodeEntities(s) {
  return (s || '')
    .replace(/&quot;/g, '"')
    .replace(/&#0?39;/g, "'")
    .replace(/&apos;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/&ldquo;|&rdquo;/g, '"')
    .replace(/&mdash;/g, '—')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

export { hostOf };
