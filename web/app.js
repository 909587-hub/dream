// AI 文章工作台 —— 前端（零框架）

const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') n.className = v;
    else if (k === 'html') n.innerHTML = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v !== null && v !== undefined && v !== false) n.setAttribute(k, v);
  }
  for (const c of kids.flat()) {
    if (c === null || c === undefined || c === false) continue;
    n.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return n;
};

const STEPS = [
  { key: 'research', name: '选题与资料', need: null },
  { key: 'outline', name: '大纲', need: 'research' },
  { key: 'content', name: '正文', need: 'outline' },
  { key: 'illustrate', name: '配图', need: 'article' },
  { key: 'layout', name: '排版', need: 'article' },
  { key: 'cover', name: '封面', need: 'article' },
];

const S = {
  projects: [],
  p: null,
  health: null,
  step: 0,
  busy: false,
  progress: null,
  draft: null, // 大纲编辑草稿
};

// ---------- API ----------

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

/** POST 一个 SSE 接口，onProgress 收进度，返回 done 的数据 */
async function sse(path, body, onProgress) {
  const res = await fetch(`/api${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    throw new Error(d.error || `HTTP ${res.status}`);
  }

  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  let result = null;
  let error = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });

    let i;
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      if (chunk.startsWith(':')) continue; // 心跳

      let ev = 'message';
      let data = '';
      for (const line of chunk.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim();
        else if (line.startsWith('data:')) data += line.slice(5).trim();
      }
      if (!data) continue;
      let parsed;
      try { parsed = JSON.parse(data); } catch { continue; }

      if (ev === 'progress') onProgress?.(parsed);
      else if (ev === 'done') result = parsed;
      else if (ev === 'error') error = parsed.error;
    }
  }

  if (error) throw new Error(error);
  if (!result) throw new Error('任务中断，未返回结果');
  return result;
}

// ---------- 通用 UI ----------

let toastTimer;
function toast(msg, isErr = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = `toast${isErr ? ' err' : ''}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isErr ? 6000 : 3000);
}

function lightbox(src) {
  $('#lbImg').src = src;
  $('#lightbox').hidden = false;
}
$('#lightbox').addEventListener('click', () => ($('#lightbox').hidden = true));

/** 跑一个长任务：统一处理 busy 状态、进度、报错 */
async function run(fn) {
  if (S.busy) return;
  S.busy = true;
  S.progress = { message: '正在启动…' };
  renderPanel();
  try {
    await fn((p) => {
      S.progress = p;
      renderProgress();
    });
  } catch (e) {
    toast(e.message, true);
  } finally {
    S.busy = false;
    S.progress = null;
    render();
  }
}

function renderProgress() {
  const box = $('#progBox');
  if (!box || !S.progress) return;
  const p = S.progress;
  const n = p.total ? ` (${(p.index ?? 0) + 1}/${p.total})` : '';
  box.querySelector('span').textContent = (p.message || '处理中…') + n;
}

// ---------- 启动 ----------

async function boot() {
  try {
    S.health = await api('/health');
  } catch (e) {
    toast(`读取配置失败：${e.message}`, true);
  }
  await loadProjects();
  renderHealth();
  render();
}

async function loadProjects() {
  try {
    S.projects = (await api('/projects')).projects;
  } catch { S.projects = []; }
}

function renderHealth() {
  const box = $('#health');
  if (!S.health) return;
  box.innerHTML = '';

  for (const r of S.health.roles) {
    box.append(
      el('div', { class: 'h', title: r.reason || `${r.provider} / ${r.model}` },
        el('b', {}, r.label || r.role),
        el('span', { class: 'mdl' }, r.model || ''),
        el('span', { class: `st ${r.ready ? 'ok' : 'no'}` }, r.ready ? '✓' : '✗'),
      ),
    );
  }

  // 搜索状态分三档：实测可用 ✓ / 还没真正调用过（只能说明凭证齐全）? / 已知不可用 !
  const search = S.health.search || [];
  const net = search.find((s) => s.provider !== 'mock');
  const live = net?.ready && net?.probed;
  const untested = net?.ready && !net?.probed;
  box.append(
    el('div', {
      class: 'h',
      title: untested ? '凭证已配置，但还没发起过真实检索，开通状态未知' : net?.reason || '',
    },
      el('b', {}, '联网搜索'),
      el('span', { class: 'mdl' }, live ? net.label : untested ? '待实测' : '未开通（占位兜底）'),
      el('span', { class: `st ${live ? 'ok' : 'warn'}` }, live ? '✓' : untested ? '?' : '!'),
    ),
  );
}

function renderProjectList() {
  const box = $('#plist');
  box.innerHTML = '';
  if (!S.projects.length) {
    box.append(el('div', { class: 'hint' }, '还没有项目'));
    return;
  }
  for (const p of S.projects) {
    box.append(
      el('div', {
        class: `pitem${S.p?.id === p.id ? ' on' : ''}`,
        onclick: () => openProject(p.id),
      },
        el('div', { class: 't', title: p.title || p.topic }, p.title || p.topic),
        el('div', { class: 'm' },
          el('span', {}, `${p.step}/6`),
          el('span', { class: 'bar' }, el('i', { style: `width:${(p.step / 6) * 100}%` })),
          p.words ? el('span', {}, `${p.words}字`) : null,
        ),
      ),
    );
  }
}

async function openProject(id) {
  try {
    S.p = (await api(`/projects/${id}`)).project;
    S.draft = null;
    S.step = firstUnfinished(S.p);
    render();
  } catch (e) {
    toast(e.message, true);
  }
}

function firstUnfinished(p) {
  const have = [p.research, p.outline, p.article, p.illustrations, p.layout, p.cover];
  const i = have.findIndex((x) => !x);
  return i < 0 ? 5 : i;
}

function stepUnlocked(i) {
  const need = STEPS[i].need;
  if (!need) return true;
  return Boolean(S.p?.[need]);
}

// ---------- 渲染 ----------

function render() {
  renderProjectList();
  const has = Boolean(S.p);
  $('#empty').hidden = has;
  $('#work').hidden = !has;
  if (!has) return;

  const p = S.p;
  $('#wTitle').textContent = p.outline?.title || p.topic;
  $('#wSub').textContent = [
    p.outline?.title ? `选题：${p.topic}` : '',
    p.article ? `${p.article.words} 字` : '',
    p.illustrations ? `${p.illustrations.sections.filter((s) => s.chosenId).length} 张配图` : '',
  ].filter(Boolean).join(' · ') || '尚未开始';

  const can = Boolean(p.layout);
  for (const [sel, href] of [['#previewBtn', `/api/projects/${p.id}/preview`], ['#expMd', `/api/projects/${p.id}/export.md`], ['#expHtml', `/api/projects/${p.id}/export.html`]]) {
    const a = $(sel);
    if (can) { a.href = href; a.style.pointerEvents = ''; a.style.opacity = ''; }
    else { a.removeAttribute('href'); a.style.pointerEvents = 'none'; a.style.opacity = '.45'; }
  }

  renderSteps();
  renderPanel();
}

function renderSteps() {
  const box = $('#steps');
  box.innerHTML = '';
  const have = [S.p.research, S.p.outline, S.p.article, S.p.illustrations, S.p.layout, S.p.cover];
  STEPS.forEach((s, i) => {
    const unlocked = stepUnlocked(i);
    box.append(
      el('div', {
        class: `step${S.step === i ? ' on' : ''}${have[i] ? ' done' : ''}${unlocked ? '' : ' lock'}`,
        onclick: () => { if (unlocked && !S.busy) { S.step = i; renderSteps(); renderPanel(); } },
      },
        el('span', { class: 'n' }, have[i] && S.step !== i ? '✓' : String(i + 1)),
        s.name,
      ),
    );
  });
}

function renderPanel() {
  const box = $('#panel');
  box.innerHTML = '';
  if (S.busy) box.append(progBox());
  [viewResearch, viewOutline, viewContent, viewIllustrate, viewLayout, viewCover][S.step](box);
}

function progBox() {
  return el('div', { class: 'prog', id: 'progBox' },
    el('span', { class: 'spin' }),
    el('span', {}, S.progress?.message || '处理中…'),
  );
}

function degradedNote(obj) {
  if (!obj?.degraded && !obj?.note) return null;
  return el('div', { class: 'note warn', html: linkify(obj.note || '当前使用占位数据') });
}

function linkify(text) {
  return String(text || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/(https?:\/\/[^\s，。；]+)/g, '<a href="$1" target="_blank" rel="noreferrer">$1</a>');
}

// ---------- 第 1 步：资料 ----------

function viewResearch(box) {
  const p = S.p;
  const r = p.research;

  const card = el('div', { class: 'card' },
    el('h3', {}, '选题与资料搜集'),
    el('p', { class: 'desc' }, '把选题拆成多个检索角度并发搜索，再归纳成结构化的写作资料包。资料编号会在正文里以 [n] 形式溯源。'),
    el('label', {}, '选题'),
    el('textarea', { id: 'rTopic', rows: 2 }, p.topic),
    el('label', {}, '补充要求'),
    el('textarea', { id: 'rNotes', rows: 2, placeholder: '想强调的角度、必须覆盖的内容…' }, p.notes || ''),
    el('div', { class: 'row' },
      el('div', {}, el('label', {}, '目标字数'), el('input', { id: 'rWords', type: 'number', value: p.requirements.words, min: 500, step: 100 })),
      el('div', { class: 'grow' }, el('label', {}, '语言风格'), el('input', { id: 'rStyle', value: p.requirements.style })),
    ),
    el('div', { class: 'acts' },
      el('button', {
        class: 'btn primary', disabled: S.busy,
        onclick: () => run(async (onP) => {
          await saveMeta();
          const d = await sse(`/projects/${p.id}/research`, {}, onP);
          S.p = d.project;
          await loadProjects();
          S.step = 1;
        }),
      }, r ? '重新搜集资料' : '开始搜集资料'),
      r ? el('button', { class: 'btn', onclick: () => { S.step = 1; render(); } }, '下一步：生成大纲 →') : null,
    ),
  );
  box.append(card);

  if (!r) return;

  const note = degradedNote(r);
  if (note) box.append(note);

  if (r.digest?.summary) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, '资料概述'),
      el('p', { class: 'desc', style: 'margin:0' }, r.digest.summary),
      r.digest.angles?.length ? el('div', { style: 'margin-top:12px' },
        el('label', { style: 'margin-top:0' }, '建议切入角度'),
        el('div', { class: 'tags' }, r.digest.angles.map((a) => el('span', { class: 'tag' }, a))),
      ) : null,
    ));
  }

  if (r.digest?.facts?.length) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, `关键事实（${r.digest.facts.length}）`),
      el('ul', { class: 'facts' }, r.digest.facts.map((f) =>
        el('li', {}, f.point, ' ', el('span', { class: 'ref' }, `[${f.sourceIndex ?? '?'}]`)),
      )),
    ));
  }

  if (r.digest?.quotes?.length) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, '可用引述'),
      el('ul', { class: 'facts' }, r.digest.quotes.map((q) =>
        el('li', {}, `${q.speaker || '相关人士'}：「${q.text}」`, ' ', el('span', { class: 'ref' }, `[${q.sourceIndex ?? '?'}]`)),
      )),
    ));
  }

  if (r.digest?.gaps?.length) {
    box.append(el('div', { class: 'note warn' }, `资料缺口：${r.digest.gaps.join('；')}`));
  }

  if (r.sources?.length) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, `资料来源（${r.sources.length}）`),
      el('p', { class: 'desc' }, '检索角度：' + (r.angles || []).join('　/　')),
      el('div', { class: 'srcs' }, r.sources.map((s, i) =>
        el('div', { class: 'src' },
          el('span', { class: 'idx' }, `[${i}]`),
          el('div', {},
            el('div', { class: 't' }, s.title),
            s.snippet ? el('div', { class: 's' }, s.snippet) : null,
            el('div', { class: 'meta' },
              el('a', { href: s.url, target: '_blank', rel: 'noreferrer' }, s.site || s.url),
              s.date ? ` · ${s.date}` : '',
              s.angle ? ` · 角度：${s.angle}` : '',
            ),
          ),
        ),
      )),
    ));
  }
}

async function saveMeta() {
  const p = S.p;
  p.topic = $('#rTopic')?.value.trim() || p.topic;
  p.notes = $('#rNotes')?.value || '';
  p.requirements.words = Number($('#rWords')?.value) || p.requirements.words;
  p.requirements.style = $('#rStyle')?.value || p.requirements.style;
}

// ---------- 第 2 步：大纲（可编辑） ----------

function viewOutline(box) {
  const p = S.p;

  box.append(el('div', { class: 'card' },
    el('h3', {}, '大纲'),
    el('p', { class: 'desc' }, '大纲完全可编辑：改标题、调顺序、增删章节、写配图提示。确认无误后保存，再进入正文生成。'),
    el('div', { class: 'acts' },
      el('button', {
        class: `btn ${p.outline ? '' : 'primary'}`, disabled: S.busy,
        onclick: () => run(async (onP) => {
          const d = await sse(`/projects/${p.id}/outline`, {}, onP);
          S.p = d.project;
          S.draft = structuredClone(S.p.outline);
          await loadProjects();
        }),
      }, p.outline ? '重新生成大纲' : '生成大纲'),
      p.outline ? el('button', { class: 'btn', onclick: () => { S.draft = structuredClone(p.outline); renderPanel(); toast('已还原为上次保存的大纲'); } }, '放弃修改') : null,
    ),
  ));

  if (!p.outline) return;
  if (!S.draft) S.draft = structuredClone(p.outline);
  const o = S.draft;

  const meta = el('div', { class: 'card' },
    el('h3', {}, '文章信息'),
    el('label', {}, '标题'),
    el('input', { value: o.title, oninput: (e) => (o.title = e.target.value) }),
    el('label', {}, '导语 / 副标题'),
    el('input', { value: o.subtitle || '', oninput: (e) => (o.subtitle = e.target.value) }),
    el('div', { class: 'row' },
      el('div', { class: 'grow' }, el('label', {}, '核心角度'), el('input', { value: o.angle || '', oninput: (e) => (o.angle = e.target.value) })),
      el('div', { class: 'grow' }, el('label', {}, '目标读者'), el('input', { value: o.audience || '', oninput: (e) => (o.audience = e.target.value) })),
    ),
    el('div', { class: 'row' },
      el('div', { class: 'grow' }, el('label', {}, '语言风格'), el('input', { value: o.tone || '', oninput: (e) => (o.tone = e.target.value) })),
      el('div', {}, el('label', {}, '目标字数'), el('input', { type: 'number', value: o.targetWords, oninput: (e) => (o.targetWords = Number(e.target.value)) })),
    ),
  );
  box.append(meta);

  const list = el('div', {});
  const redraw = () => { list.innerHTML = ''; o.sections.forEach((s, i) => list.append(sectionEditor(s, i, o, redraw))); };
  redraw();

  box.append(el('div', { class: 'card' },
    el('h3', {}, `章节（${o.sections.length}）`),
    el('p', { class: 'desc' }, '点击章节标题展开编辑。配图提示会直接用于后续检索原图，写得越具体越好。'),
    list,
    el('div', { class: 'acts' },
      el('button', {
        class: 'btn sm', onclick: () => {
          o.sections.push({ id: `s${Date.now()}`, heading: '新章节', summary: '', points: [], sourceIndexes: [], imageHint: '', wordBudget: 400 });
          redraw();
        },
      }, '+ 添加章节'),
      el('span', { class: 'spacer' }),
      el('span', { class: 'desc', style: 'margin:0' }, `合计约 ${o.sections.reduce((a, s) => a + (Number(s.wordBudget) || 0), 0)} 字`),
    ),
  ));

  box.append(el('div', { class: 'acts' },
    el('button', {
      class: 'btn primary', disabled: S.busy,
      onclick: async () => {
        try {
          const d = await api(`/projects/${p.id}/outline`, { method: 'PUT', body: { outline: o } });
          S.p = d.project;
          S.draft = structuredClone(S.p.outline);
          await loadProjects();
          toast('大纲已保存');
          S.step = 2;
          render();
        } catch (e) { toast(e.message, true); }
      },
    }, '保存大纲，下一步：生成正文 →'),
    el('button', {
      class: 'btn',
      onclick: async () => {
        try {
          const d = await api(`/projects/${p.id}/outline`, { method: 'PUT', body: { outline: o } });
          S.p = d.project;
          S.draft = structuredClone(S.p.outline);
          toast('大纲已保存');
          render();
        } catch (e) { toast(e.message, true); }
      },
    }, '仅保存'),
  ));
}

function sectionEditor(s, i, o, redraw) {
  const node = el('div', { class: 'sec' });
  const toggle = () => { node.classList.toggle('open'); };

  node.append(
    el('div', { class: 'sec-hd' },
      el('span', { class: 'n' }, String(i + 1)),
      el('input', { value: s.heading, oninput: (e) => (s.heading = e.target.value) }),
      el('div', { class: 'ops' },
        el('button', { class: 'iconbtn', title: '展开 / 收起', onclick: toggle }, '✎'),
        el('button', { class: 'iconbtn', title: '上移', disabled: i === 0, onclick: () => { [o.sections[i - 1], o.sections[i]] = [o.sections[i], o.sections[i - 1]]; redraw(); } }, '↑'),
        el('button', { class: 'iconbtn', title: '下移', disabled: i === o.sections.length - 1, onclick: () => { [o.sections[i + 1], o.sections[i]] = [o.sections[i], o.sections[i + 1]]; redraw(); } }, '↓'),
        el('button', { class: 'iconbtn', title: '删除', disabled: o.sections.length <= 1, onclick: () => { o.sections.splice(i, 1); redraw(); } }, '×'),
      ),
    ),
    el('div', { class: 'sec-fold' }, s.summary || '（未填写本节要点）'),
    el('div', { class: 'sec-body' },
      el('label', {}, '本节要讲清楚什么'),
      el('textarea', { rows: 2, oninput: (e) => (s.summary = e.target.value) }, s.summary || ''),
      el('label', {}, '要点（每行一条）'),
      el('textarea', { rows: 3, oninput: (e) => (s.points = e.target.value.split('\n').map((x) => x.trim()).filter(Boolean)) }, (s.points || []).join('\n')),
      el('label', {}, '配图提示（用于检索原图，越具体越好）'),
      el('input', { value: s.imageHint || '', placeholder: '例如：黄仁勋在 GTC 发布会舞台上手持新芯片', oninput: (e) => (s.imageHint = e.target.value) }),
      el('div', { class: 'row' },
        el('div', {}, el('label', {}, '建议字数'), el('input', { type: 'number', value: s.wordBudget, oninput: (e) => (s.wordBudget = Number(e.target.value)) })),
        el('div', { class: 'grow' },
          el('label', {}, '引用资料编号（逗号分隔）'),
          el('input', {
            value: (s.sourceIndexes || []).join(','),
            placeholder: '0,2,5',
            oninput: (e) => (s.sourceIndexes = e.target.value.split(/[,，\s]+/).map(Number).filter((n) => Number.isFinite(n))),
          }),
        ),
      ),
    ),
  );
  return node;
}

// ---------- 第 3 步：正文 ----------

function viewContent(box) {
  const p = S.p;
  box.append(el('div', { class: 'card' },
    el('h3', {}, '正文'),
    el('p', { class: 'desc' }, '逐节撰写，每节都能看到完整大纲和上一节结尾，保证衔接自然。用到的数据会带 [n] 标注资料来源。'),
    el('div', { class: 'acts' },
      el('button', {
        class: `btn ${p.article ? '' : 'primary'}`, disabled: S.busy,
        onclick: () => run(async (onP) => {
          const d = await sse(`/projects/${p.id}/content`, {}, onP);
          S.p = d.project;
          await loadProjects();
        }),
      }, p.article ? '重新生成正文' : '生成正文'),
      p.article ? el('button', { class: 'btn primary', onclick: () => { S.step = 3; render(); } }, '下一步：找配图 →') : null,
      p.article ? el('button', { class: 'btn', onclick: () => { navigator.clipboard.writeText(p.article.markdown); toast('正文 Markdown 已复制'); } }, '复制 Markdown') : null,
    ),
  ));

  if (!p.article) return;

  for (const s of p.article.sections) {
    box.append(el('div', { class: 'card' },
      el('div', { class: 'article', html: mdToHtml(s.markdown) + `<div class="wordtag">${s.words} 字</div>` }),
    ));
  }
}

/** 预览用的轻量 Markdown 渲染 */
function mdToHtml(md) {
  const esc = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return String(md || '')
    .split(/\n{2,}/)
    .map((b) => {
      const t = b.trim();
      if (!t) return '';
      const h = /^(#{1,4})\s+(.*)$/.exec(t);
      const inline = (x) => esc(x)
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\[(\d{1,3})\]/g, '<span style="color:var(--ac);font-size:11px">[$1]</span>');
      if (h) return `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`;
      if (/^>\s?/.test(t)) return `<blockquote>${inline(t.replace(/^>\s?/gm, ''))}</blockquote>`;
      if (/^\s*[-*+]\s+/.test(t)) return `<ul>${t.split('\n').map((l) => `<li>${inline(l.replace(/^\s*[-*+]\s+/, ''))}</li>`).join('')}</ul>`;
      return `<p>${inline(t).replace(/\n/g, '<br>')}</p>`;
    })
    .join('');
}

// ---------- 第 4 步：配图 ----------

function viewIllustrate(box) {
  const p = S.p;
  const ill = p.illustrations;

  box.append(el('div', { class: 'card' },
    el('h3', {}, '章节配图'),
    el('p', { class: 'desc' }, '按章节检索新闻报道页和官网页面，抓取页面里的原图并校验尺寸可用性，优先权威来源。点击缩略图即可换图；实在找不到原图时才回退 AI 生成示意图。'),
    el('label', { style: 'display:flex;align-items:center;gap:7px;margin:0' },
      el('input', { type: 'checkbox', id: 'illVerify', style: 'width:auto' }),
      el('span', {}, '用视觉模型逐张核对是否贴题（更准，但明显更慢）'),
    ),
    el('div', { class: 'acts' },
      el('button', {
        class: `btn ${ill ? '' : 'primary'}`, disabled: S.busy,
        onclick: () => run(async (onP) => {
          const verify = $('#illVerify')?.checked;
          const d = await sse(`/projects/${p.id}/illustrate`, { verify }, onP);
          S.p = d.project;
          await loadProjects();
        }),
      }, ill ? '重新找图' : '开始找图'),
      ill ? el('button', { class: 'btn primary', onclick: () => { S.step = 4; render(); } }, '下一步：排版 →') : null,
    ),
  ));

  if (!ill) return;

  const note = degradedNote(ill);
  if (note) box.append(note);

  for (const sec of ill.sections) {
    const card = el('div', { class: 'ill' },
      el('div', { class: 'ill-hd' }, el('h4', {}, sec.heading),
        el('span', { class: 'desc', style: 'margin:0' }, `${sec.candidates.length} 个候选`)),
      el('div', { class: 'ill-q' }, `检索词：${sec.query}`),
    );

    if (!sec.candidates.length) {
      card.append(el('div', { class: 'note err', style: 'margin:0' }, sec.error || '未找到配图'));
    } else {
      const grid = el('div', { class: 'cands' });
      for (const c of sec.candidates) {
        grid.append(el('div', {
          class: `cand${sec.chosenId === c.id ? ' on' : ''}`,
          onclick: () => chooseImage(sec.sectionId, sec.chosenId === c.id ? null : c.id),
        },
          el('img', { src: c.imageUrl, alt: c.caption || '', loading: 'lazy', onerror: (e) => (e.target.style.opacity = '.25') }),
          el('div', { class: 'info' },
            el('div', { class: 'cap' }, c.caption || c.pageTitle || '（无图注）'),
            el('div', { class: 'bot' },
              el('span', { class: `k ${c.kind === 'generated' ? 'gen' : 'org'}` }, c.kind === 'generated' ? 'AI 生成' : '原图'),
              el('span', {}, c.width ? `${c.width}×${c.height}` : c.siteName || ''),
              c.visionFit != null ? el('span', { title: c.visionReason || '' }, `贴合 ${c.visionFit}`) : null,
              c.pageUrl ? el('a', { href: c.pageUrl, target: '_blank', rel: 'noreferrer', title: '查看来源页', onclick: (e) => e.stopPropagation() }, '来源↗')
                : el('a', { href: '#', title: '放大', onclick: (e) => { e.preventDefault(); e.stopPropagation(); lightbox(c.imageUrl); } }, '放大'),
            ),
          ),
        ));
      }
      card.append(grid);
    }
    box.append(card);
  }
}

async function chooseImage(sectionId, candidateId) {
  try {
    const d = await api(`/projects/${S.p.id}/illustrate/${sectionId}/choose`, {
      method: 'PUT', body: { candidateId },
    });
    S.p = d.project;
    renderPanel();
  } catch (e) { toast(e.message, true); }
}

// ---------- 第 5 步：排版 ----------

function viewLayout(box) {
  const p = S.p;
  const themes = S.health?.themes || [{ key: 'clean', label: '简洁白' }];

  const doLayout = async () => {
    try {
      const d = await api(`/projects/${p.id}/layout`, {
        method: 'POST',
        body: {
          options: {
            theme: $('#lyTheme').value,
            insertAt: $('#lyPos').value,
            showCredits: $('#lyCredit').checked,
            showSources: $('#lySources').checked,
          },
        },
      });
      S.p = d.project;
      await loadProjects();
      render();
      toast('排版已更新');
    } catch (e) { toast(e.message, true); }
  };

  box.append(el('div', { class: 'card' },
    el('h3', {}, '排版'),
    el('p', { class: 'desc' }, '把正文、选定配图、图片来源和参考资料合成最终稿，可直接预览和导出。'),
    el('div', { class: 'row' },
      el('div', {}, el('label', {}, '主题'),
        el('select', { id: 'lyTheme' }, themes.map((t) =>
          el('option', { value: t.key, selected: (p.layout?.theme || 'clean') === t.key }, t.label))),
      ),
      el('div', { class: 'grow' }, el('label', {}, '配图位置'),
        el('select', { id: 'lyPos' },
          el('option', { value: 'after-first-paragraph' }, '首段之后（推荐）'),
          el('option', { value: 'after-heading' }, '紧跟小标题'),
        ),
      ),
    ),
    el('label', { style: 'display:flex;align-items:center;gap:7px' },
      el('input', { type: 'checkbox', id: 'lyCredit', checked: true, style: 'width:auto' }), el('span', {}, '显示图片来源署名')),
    el('label', { style: 'display:flex;align-items:center;gap:7px;margin-top:6px' },
      el('input', { type: 'checkbox', id: 'lySources', checked: true, style: 'width:auto' }), el('span', {}, '文末附参考资料列表')),
    el('div', { class: 'acts' },
      el('button', { class: `btn ${p.layout ? '' : 'primary'}`, onclick: doLayout }, p.layout ? '重新排版' : '开始排版'),
      p.layout ? el('button', { class: 'btn primary', onclick: () => { S.step = 5; render(); } }, '下一步：生成封面 →') : null,
      p.layout ? el('button', { class: 'btn', onclick: () => { navigator.clipboard.writeText(p.layout.markdown); toast('完整 Markdown 已复制'); } }, '复制 Markdown') : null,
    ),
  ));

  if (!p.layout) return;

  box.append(el('div', { class: 'card' },
    el('h3', {}, '预览'),
    el('p', { class: 'desc' }, `${p.layout.words} 字 · ${p.layout.imageCount} 张配图${p.cover?.chosenId ? ' · 含封面' : ''}`),
    el('iframe', { class: 'frame', src: `/api/projects/${p.id}/preview`, sandbox: 'allow-same-origin allow-popups' }),
  ));
}

// ---------- 第 6 步：封面 ----------

function viewCover(box) {
  const p = S.p;
  const cv = p.cover;
  const styles = S.health?.coverStyles || [{ key: 'editorial', label: '杂志插画' }];
  const matCount = (p.illustrations?.sections || []).filter((s) => {
    const c = (s.candidates || []).find((x) => x.id === s.chosenId);
    return c?.kind === 'original';
  }).length;

  box.append(el('div', { class: 'card' },
    el('h3', {}, '封面生成'),
    el('p', { class: 'desc' }, '先让文本模型读完正文、提炼画面创意，再把创意连同文中的真实配图素材一起交给图片模型出图 —— 封面主体和配色会真正贴合内容，而不是只看标题臆想。'),
    el('div', { class: 'row' },
      el('div', { class: 'grow' }, el('label', {}, '风格'),
        el('select', { id: 'cvStyle' }, styles.map((s) =>
          el('option', { value: s.key, selected: (cv?.style || 'editorial') === s.key }, s.label))),
      ),
      el('div', {}, el('label', {}, '出图数量'),
        el('select', { id: 'cvCount' }, [1, 2, 3, 4].map((n) => el('option', { value: n, selected: n === 2 }, `${n} 张`))),
      ),
      el('div', {}, el('label', {}, '尺寸'),
        el('select', { id: 'cvSize' },
          el('option', { value: '2048x1152' }, '16:9'),
          el('option', { value: '1536x1152' }, '4:3'),
          el('option', { value: '1440x1920' }, '3:4 竖版'),
        ),
      ),
    ),
    el('label', {}, '额外要求'),
    el('input', { id: 'cvExtra', placeholder: '例如：以冷色调为主，画面中心留白' }),
    el('label', { style: 'display:flex;align-items:center;gap:7px' },
      el('input', { type: 'checkbox', id: 'cvMat', checked: matCount > 0, disabled: matCount === 0, style: 'width:auto' }),
      el('span', {}, matCount > 0 ? `用文中 ${matCount} 张真实配图作参考素材` : '文中暂无真实原图可作素材'),
    ),
    el('div', { class: 'acts' },
      el('button', {
        class: `btn ${cv ? '' : 'primary'}`, disabled: S.busy,
        onclick: () => run(async (onP) => {
          const d = await sse(`/projects/${p.id}/cover`, {
            options: {
              style: $('#cvStyle').value,
              count: Number($('#cvCount').value),
              size: $('#cvSize').value,
              extra: $('#cvExtra').value,
              useMaterials: $('#cvMat').checked,
            },
          }, onP);
          S.p = d.project;
          await loadProjects();
        }),
      }, cv ? '重新生成封面' : '生成封面'),
      cv?.chosenId ? el('button', { class: 'btn', onclick: () => { S.step = 4; render(); } }, '← 回到排版看成稿') : null,
    ),
  ));

  if (!cv) return;

  if (cv.error) box.append(el('div', { class: 'note err' }, cv.error));

  if (cv.brief) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, '封面创意'),
      el('div', { class: 'brief' },
        ...[['创意', cv.brief.concept], ['主体', cv.brief.subject], ['构图', cv.brief.scene], ['色调', cv.brief.palette], ['氛围', cv.brief.mood]]
          .filter(([, v]) => v)
          .map(([k, v]) => el('div', {}, el('b', {}, k), v)),
      ),
      cv.materials?.length ? el('div', {},
        el('label', {}, `参考素材（${cv.materials.length} 张，来自文中真实配图）`),
        el('div', { class: 'mats' }, cv.materials.map((m) => el('img', { src: m, onclick: () => lightbox(m) }))),
      ) : null,
    ));
  }

  const ok = cv.variants.filter((v) => v.imageUrl);
  if (ok.length) {
    box.append(el('div', { class: 'card' },
      el('h3', {}, '选择封面'),
      el('p', { class: 'desc' }, '点击选用，排版预览会立即带上封面。'),
      el('div', { class: 'covers' }, ok.map((v) =>
        el('div', { class: `cv${cv.chosenId === v.id ? ' on' : ''}`, onclick: () => chooseCover(v.id) },
          el('img', { src: v.imageUrl, alt: '封面' }),
          el('div', { class: 'info' },
            el('span', {}, cv.chosenId === v.id ? '✓ 已选用' : '点击选用'),
            el('span', { class: 'spacer' }),
            el('span', {}, v.size || ''),
            el('a', { href: '#', onclick: (e) => { e.preventDefault(); e.stopPropagation(); lightbox(v.imageUrl); } }, '放大'),
          ),
        ),
      )),
    ));
  }

  const failed = cv.variants.filter((v) => v.error);
  if (failed.length) {
    box.append(el('div', { class: 'note err' }, `${failed.length} 张生成失败：${failed[0].error}`));
  }
}

async function chooseCover(variantId) {
  try {
    const d = await api(`/projects/${S.p.id}/cover/choose`, { method: 'PUT', body: { variantId } });
    S.p = d.project;
    render();
    toast('封面已选用');
  } catch (e) { toast(e.message, true); }
}

// ---------- 新建 / 删除 ----------

function openModal() {
  $('#modal').hidden = false;
  $('#mTopic').focus();
}
$('#newBtn').onclick = openModal;
$('#newBtn2').onclick = openModal;
$('#mCancel').onclick = () => ($('#modal').hidden = true);
$('#modal').onclick = (e) => { if (e.target.id === 'modal') $('#modal').hidden = true; };

$('#mOk').onclick = async () => {
  const topic = $('#mTopic').value.trim();
  if (!topic) return toast('请先填写选题', true);
  try {
    const d = await api('/projects', {
      method: 'POST',
      body: {
        topic,
        notes: $('#mNotes').value,
        requirements: { words: Number($('#mWords').value) || 2000, style: $('#mStyle').value },
      },
    });
    $('#modal').hidden = true;
    $('#mTopic').value = '';
    $('#mNotes').value = '';
    await loadProjects();
    S.p = d.project;
    S.draft = null;
    S.step = 0;
    render();
  } catch (e) { toast(e.message, true); }
};

$('#delBtn').onclick = async () => {
  if (!S.p || !confirm(`确定删除「${S.p.outline?.title || S.p.topic}」？该项目的所有产物都会丢失。`)) return;
  try {
    await api(`/projects/${S.p.id}`, { method: 'DELETE' });
    S.p = null;
    S.draft = null;
    await loadProjects();
    render();
    toast('已删除');
  } catch (e) { toast(e.message, true); }
};

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { $('#modal').hidden = true; $('#lightbox').hidden = true; }
});

boot();
