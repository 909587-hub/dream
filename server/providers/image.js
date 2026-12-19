// 图片生成层（封面 / 章节示意图）。模型从 config 的 image 角色取，不写死。

import { createWriteStream, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { pipeline } from 'node:stream/promises';
import { Readable } from 'node:stream';
import { resolveRole, ROOT } from '../config.js';

const ASSET_DIR = join(ROOT, 'data/assets');

/**
 * 生成图片。
 * @param {{prompt:string, size?:string, refImages?:string[]}} opts
 *        refImages: 参考图 URL（封面可以用文中的真实配图当参考，风格更贴题）
 * @returns {Promise<{url:string, size:string, model:string}>}
 */
export async function generateImage({ prompt, size, refImages = [] }) {
  const r = resolveRole('image');
  if (!r.apiKey) throw new Error(`图片角色（${r.providerName}）缺少 API Key`);

  const body = {
    model: r.model,
    prompt,
    size: size || r.size || '2048x1152',
    response_format: 'url',
  };
  if (r.watermark === false) body.watermark = false;
  if (refImages.length) body.image = refImages.length === 1 ? refImages[0] : refImages;

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 300_000);
  let data;
  try {
    const res = await fetch(`${r.baseUrl}/images/generations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${r.apiKey}` },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    const text = await res.text();
    try {
      data = JSON.parse(text);
    } catch {
      throw new Error(`图片接口返回非 JSON：${text.slice(0, 200)}`);
    }
  } finally {
    clearTimeout(timer);
  }

  if (data.error) throw new Error(data.error.message || '图片生成失败');
  const first = data.data?.[0];
  if (!first?.url) throw new Error('图片接口未返回 URL');

  return { url: first.url, size: first.size || body.size, model: r.model };
}

/**
 * 把远程图片落盘到 data/assets，避免模型返回的临时 URL 过期（方舟的链接 24h 失效）。
 * @returns {Promise<string>} 可供前端访问的本地路径 /assets/xxx.jpg
 */
export async function downloadAsset(url, name) {
  mkdirSync(ASSET_DIR, { recursive: true });
  const ext = guessExt(url);
  const file = `${name}${ext}`;
  const dest = join(ASSET_DIR, file);

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 120_000);
  try {
    const res = await fetch(url, {
      signal: ctrl.signal,
      headers: { 'User-Agent': UA, Referer: safeOrigin(url) },
    });
    if (!res.ok) throw new Error(`下载失败 HTTP ${res.status}`);
    await pipeline(Readable.fromWeb(res.body), createWriteStream(dest));
  } finally {
    clearTimeout(timer);
  }
  return `/assets/${file}`;
}

const UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36';

function safeOrigin(url) {
  try {
    return new URL(url).origin;
  } catch {
    return '';
  }
}

function guessExt(url) {
  const m = /\.(jpe?g|png|webp|gif|avif)(?:[?#]|$)/i.exec(url);
  return m ? `.${m[1].toLowerCase().replace('jpeg', 'jpg')}` : '.jpg';
}
