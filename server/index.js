// HTTP 服务：零依赖，用 Node 内置 http。
// 耗时的步骤（资料、正文、配图、封面）用 SSE 流式回传进度，前端能看到每一节的处理状态。

import { createServer } from 'node:http';
import { readFileSync, existsSync, statSync } from 'node:fs';
import { join, extname, normalize } from 'node:path';
import { ROOT, auditRoles, config } from './config.js';
import { searchStatus } from './providers/search.js';
import * as store from './store.js';
import * as tasks from './tasks.js';
import { runResearch } from './pipeline/research.js';
import { runOutline, normalizeOutline } from './pipeline/outline.js';
import { runContent, applySectionEdit } from './pipeline/content.js';
import { runIllustrate } from './pipeline/illustrate.js';
import { runLayout, themeList } from './pipeline/layout.js';
import { runCover, styleList } from './pipeline/cover.js';
import { runTopicSuggest } from './pipeline/topics.js';
import { runReview } from './pipeline/review.js';
import * as models from './models.js';

const PORT = Number(process.env.PORT) || 5173;

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  const path = decodeURIComponent(url.pathname);

  try {
    if (path.startsWith('/api/')) return await api(req, res, path, url);
    return serveStatic(res, path);
  } catch (e) {
    if (!res.headersSent) json(res, 500, { error: e.message });
    else res.end();
  }
});

// ---------- API ----------

async function api(req, res, path, url) {
  const m = req.method;

  if (path === '/api/health' && m === 'GET') {
    return json(res, 200, {
      roles: auditRoles(),
      search: await searchStatus(),
      themes: themeList,
      coverStyles: styleList,
      imagePolicy: config.imagePolicy,
    });
  }

  // ---- 模型管理：角色切换供应商/模型，供应商维护 ----
  if (path === '/api/models' && m === 'GET') {
    return json(res, 200, models.getModelsView());
  }
  const roleM = /^\/api\/models\/roles\/([a-z0-9_-]+)$/i.exec(path);
  if (roleM && m === 'PUT') {
    const body = await readBody(req);
    try {
      return json(res, 200, { models: models.updateRole(roleM[1], body), roles: auditRoles() });
    } catch (e) {
      return json(res, 400, { error: e.message });
    }
  }
  const provM = /^\/api\/models\/providers\/([a-z0-9_-]+)$/i.exec(path);
  if (provM && m === 'PUT') {
    const body = await readBody(req);
    try {
      return json(res, 200, { models: models.saveProvider(provM[1], body), roles: auditRoles() });
    } catch (e) {
      return json(res, 400, { error: e.message });
    }
  }
  if (provM && m === 'DELETE') {
    try {
      return json(res, 200, { models: models.deleteProvider(provM[1]), roles: auditRoles() });
    } catch (e) {
      return json(res, 400, { error: e.message });
    }
  }
  const testM = /^\/api\/models\/providers\/([a-z0-9_-]+)\/test$/.exec(path);
  if (testM && m === 'POST') {
    try {
      return json(res, 200, await models.testProvider(testM[1]));
    } catch (e) {
      return json(res, 400, { error: e.message });
    }
  }

  if (path === '/api/projects' && m === 'GET') {
    return json(res, 200, { projects: store.listProjects() });
  }

  if (path === '/api/projects' && m === 'POST') {
    const body = await readBody(req);
    return json(res, 200, { project: store.createProject(body) });
  }

  // 首页选题推荐：按行业实时检索最新动态
  if (path === '/api/topics/suggest' && m === 'POST') {
    const body = await readBody(req);
    try {
      return json(res, 200, await runTopicSuggest({ industry: body.industry }));
    } catch (e) {
      return json(res, 400, { error: e.message || String(e) });
    }
  }

  const pm = /^\/api\/projects\/([a-z0-9-]+)(\/.*)?$/i.exec(path);
  if (!pm) return json(res, 404, { error: '未知接口' });

  const id = pm[1];
  const sub = pm[2] || '';

  if (!sub && m === 'GET') return json(res, 200, { project: store.load(id) });
  // 刷新页面后用它查后台任务是否还在跑
  if (sub === '/task' && m === 'GET') return json(res, 200, { task: tasks.getRunning(id) });
  if (!sub && m === 'DELETE') {
    store.removeProject(id);
    return json(res, 200, { ok: true });
  }

  // ---- 第 1 步：资料搜集 ----
  if (sub === '/research' && m === 'POST') {
    const p = store.load(id);
    return stream(res, id, 'research', async (emit) => {
      const research = await runResearch({
        topic: p.topic,
        notes: p.notes,
        onProgress: emit,
      });
      p.research = research;
      store.invalidateFrom(p, 'research');
      store.save(p);
      return { project: p };
    });
  }

  // ---- 第 2 步：大纲 ----
  if (sub === '/outline' && m === 'POST') {
    const p = store.load(id);
    return stream(res, id, 'outline', async (emit) => {
      emit({ stage: 'outline', message: '正在生成大纲…' });
      p.outline = await runOutline({
        topic: p.topic,
        research: p.research,
        requirements: p.requirements,
      });
      store.invalidateFrom(p, 'outline');
      store.save(p);
      return { project: p };
    });
  }

  // 保存前端编辑后的大纲
  if (sub === '/outline' && m === 'PUT') {
    const p = store.load(id);
    const body = await readBody(req);
    p.outline = normalizeOutline(body.outline || {});
    store.invalidateFrom(p, 'outline');
    store.save(p);
    return json(res, 200, { project: p });
  }

  // ---- 第 3 步：正文 ----
  if (sub === '/content' && m === 'POST') {
    const p = store.load(id);
    if (!p.outline) return json(res, 400, { error: '请先生成大纲' });
    return stream(res, id, 'content', async (emit) => {
      p.article = await runContent({ outline: p.outline, research: p.research, onProgress: emit });
      store.invalidateFrom(p, 'content');
      store.save(p);
      return { project: p };
    });
  }

  // 人工修改某一节正文
  const sm = /^\/content\/([^/]+)$/.exec(sub);
  if (sm && m === 'PUT') {
    const p = store.load(id);
    if (!p.article) return json(res, 400, { error: '还没有正文' });
    const body = await readBody(req);
    try {
      applySectionEdit(p.article, sm[1], body.markdown);
    } catch (e) {
      return json(res, 400, { error: e.message });
    }
    store.invalidateFrom(p, 'content');
    store.save(p);
    return json(res, 200, { project: p });
  }

  // 正文评审（参考）：规则检查 + 独立评审模型打分
  if (sub === '/review' && m === 'POST') {
    const p = store.load(id);
    if (!p.article) return json(res, 400, { error: '请先生成正文' });
    return stream(res, id, 'review', async (emit) => {
      p.review = await runReview({
        article: p.article,
        outline: p.outline,
        research: p.research,
        onProgress: emit,
      });
      store.save(p);
      return { project: p };
    });
  }

  // ---- 第 4 步：配图 ----
  if (sub === '/illustrate' && m === 'POST') {
    const p = store.load(id);
    if (!p.article) return json(res, 400, { error: '请先生成正文' });
    const body = await readBody(req);
    return stream(res, id, 'illustrate', async (emit) => {
      p.illustrations = await runIllustrate({
        article: p.article,
        outline: p.outline,
        verify: Boolean(body.verify),
        onProgress: emit,
      });
      store.invalidateFrom(p, 'illustrate');
      store.save(p);
      return { project: p };
    });
  }

  // 换图
  const cm = /^\/illustrate\/([^/]+)\/choose$/.exec(sub);
  if (cm && m === 'PUT') {
    const p = store.load(id);
    const body = await readBody(req);
    const sec = p.illustrations?.sections?.find((s) => s.sectionId === cm[1]);
    if (!sec) return json(res, 404, { error: '章节不存在' });
    sec.chosenId = body.candidateId || null;
    if (p.layout) p.layout = null; // 换了图，排版要重做
    store.save(p);
    return json(res, 200, { project: p });
  }

  // ---- 第 5 步：排版 ----
  if (sub === '/layout' && m === 'POST') {
    const p = store.load(id);
    if (!p.article) return json(res, 400, { error: '请先生成正文' });
    const body = await readBody(req);
    const cover = p.cover?.variants?.find((v) => v.id === p.cover.chosenId) || null;
    p.layout = runLayout({
      article: p.article,
      illustrations: p.illustrations,
      research: p.research,
      cover,
      options: body.options || {},
    });
    store.save(p);
    return json(res, 200, { project: p });
  }

  // ---- 第 6 步：封面 ----
  if (sub === '/cover' && m === 'POST') {
    const p = store.load(id);
    if (!p.article) return json(res, 400, { error: '请先生成正文' });
    const body = await readBody(req);
    return stream(res, id, 'cover', async (emit) => {
      emit({ stage: 'brief', message: '正在读正文、提炼封面创意…' });
      p.cover = await runCover({
        article: p.article,
        illustrations: p.illustrations,
        options: body.options || {},
      });
      // 封面定了，重排一次让预览带上封面
      if (p.layout) {
        const cover = p.cover.variants.find((v) => v.id === p.cover.chosenId) || null;
        p.layout = runLayout({
          article: p.article,
          illustrations: p.illustrations,
          research: p.research,
          cover,
          options: { theme: p.layout.theme },
        });
      }
      store.save(p);
      return { project: p };
    });
  }

  if (sub === '/cover/choose' && m === 'PUT') {
    const p = store.load(id);
    const body = await readBody(req);
    if (!p.cover) return json(res, 400, { error: '还没有封面' });
    p.cover.chosenId = body.variantId || null;
    if (p.layout) {
      const cover = p.cover.variants.find((v) => v.id === p.cover.chosenId) || null;
      p.layout = runLayout({
        article: p.article,
        illustrations: p.illustrations,
        research: p.research,
        cover,
        options: { theme: p.layout.theme },
      });
    }
    store.save(p);
    return json(res, 200, { project: p });
  }

  // ---- 导出 ----
  if (sub === '/export.html' && m === 'GET') {
    const p = store.load(id);
    if (!p.layout) return json(res, 400, { error: '请先排版' });
    res.writeHead(200, {
      'Content-Type': 'text/html; charset=utf-8',
      'Content-Disposition': `attachment; filename="${encodeURIComponent(p.outline?.title || p.topic)}.html"`,
    });
    return res.end(p.layout.html);
  }

  if (sub === '/export.md' && m === 'GET') {
    const p = store.load(id);
    if (!p.layout) return json(res, 400, { error: '请先排版' });
    res.writeHead(200, {
      'Content-Type': 'text/markdown; charset=utf-8',
      'Content-Disposition': `attachment; filename="${encodeURIComponent(p.outline?.title || p.topic)}.md"`,
    });
    return res.end(p.layout.markdown);
  }

  // 预览用：直接渲染排版结果
  if (sub === '/preview' && m === 'GET') {
    const p = store.load(id);
    if (!p.layout) return json(res, 400, { error: '请先排版' });
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    return res.end(p.layout.html);
  }

  return json(res, 404, { error: `未知接口 ${sub}` });
}

// ---------- SSE ----------

/** 把一个长任务包成 SSE：过程 emit progress，结束 emit done/error。
 *  任务本身登记在 tasks 里，连接断开（刷新页面）不中断任务，重新进入项目可以接上进度。 */
function stream(res, id, kind, work) {
  const task = tasks.startTask(id, kind, work);
  if (!task) {
    return json(res, 409, { error: '该项目已有任务正在运行，请等待完成或刷新查看进度', running: true });
  }

  res.writeHead(200, {
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-cache',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });

  const send = (event, data) => {
    if (res.writableEnded) return;
    res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  };

  // 心跳，防代理掐断长连接
  const beat = setInterval(() => !res.writableEnded && res.write(': ping\n\n'), 15_000);

  const detach = tasks.attachTask(task, ({ event, data }) => {
    send(event, data);
    if (event === 'done' || event === 'error') {
      clearInterval(beat);
      res.end();
    }
  });

  // 客户端断开（刷新/关页）只解绑这次 SSE，任务继续跑
  res.on('close', () => {
    clearInterval(beat);
    detach();
  });
}

// ---------- 工具 ----------

function json(res, code, data) {
  const body = JSON.stringify(data);
  res.writeHead(code, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
  });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > 10e6) {
        reject(new Error('请求体过大'));
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => {
      const raw = Buffer.concat(chunks).toString('utf8').trim();
      if (!raw) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch {
        reject(new Error('请求体不是合法 JSON'));
      }
    });
    req.on('error', reject);
  });
}

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
};

function serveStatic(res, path) {
  let rel;
  if (path.startsWith('/assets/')) rel = join('data', path);
  else rel = join('web', path === '/' ? '/index.html' : path);

  const file = normalize(join(ROOT, rel));
  // 防目录穿越
  if (!file.startsWith(ROOT)) return json(res, 403, { error: 'forbidden' });
  if (!existsSync(file) || !statSync(file).isFile()) {
    return json(res, 404, { error: 'not found' });
  }

  const data = readFileSync(file);
  res.writeHead(200, {
    'Content-Type': MIME[extname(file).toLowerCase()] || 'application/octet-stream',
    'Content-Length': data.length,
    'Cache-Control': path.startsWith('/assets/') ? 'public, max-age=86400' : 'no-cache',
  });
  res.end(data);
}

server.listen(PORT, () => {
  const roles = auditRoles();
  const bad = roles.filter((r) => !r.ready);
  console.log(`\n  AI 文章工作台  →  http://localhost:${PORT}\n`);
  console.log('  模型配置（config/models.json）：');
  for (const r of roles) {
    console.log(`    ${r.ready ? '✓' : '✗'} ${r.role.padEnd(11)} ${r.model || ''} ${r.ready ? '' : `— ${r.reason}`}`);
  }
  if (bad.length) console.log('\n  提示：缺少凭证的角色请在 .env 中补齐。');
  console.log('');
});
