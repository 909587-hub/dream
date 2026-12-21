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
  busy: false, // 当前打开项目的运行状态（S.tasks 的镜像）
  progress: null,
  tasks: {}, // 每个项目各自的任务进度：pid -> progress，项目之间互不干扰
  draft: null, // 大纲编辑草稿
  editingSection: null, // 正在编辑的正文小节 id
  editingText: null,
  topicSug: { industry: '', loading: false, data: null, error: '' }, // 首页选题推荐
};

const INDUSTRIES = [
  '人工智能', '半导体', '新能源汽车', '消费电子', '互联网', '航空航天',
  '生物医药', '金融财经', '能源电力', '房地产', '智能制造', '文化娱乐',
  '游戏', '美妆', '食品饮料', '旅游', '教育', '农业', '体育', '汽车',
];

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
    const err = new Error(d.error || `HTTP ${res.status}`);
    if (d.running) err.running = true;
    throw err;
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

/** 把 S.busy / S.progress 同步成"当前打开项目"的状态 */
function syncBusy() {
  const t = S.p?.id ? S.tasks[S.p.id] : null;
  S.busy = Boolean(t);
  S.progress = t || null;
}

function projectLabel(id) {
  return S.projects.find((x) => x.id === id)?.title || '后台项目';
}

/** 跑一个长任务：按项目隔离 busy 状态、进度、报错 */
async function run(fn) {
  const pid = S.p?.id;
  if (!pid || S.tasks[pid]) return;
  S.tasks[pid] = { message: '正在启动…' };
  syncBusy();
  renderProjectList();
  renderPanel();
  let resumed = false;
  try {
    await fn((p) => {
      S.tasks[pid] = p || { message: '处理中…' };
      if (S.p?.id === pid) {
        S.progress = S.tasks[pid];
        renderProgress();
      }
    });
  } catch (e) {
    if (e.running) {
      // 已有后台任务在跑（比如另一个标签页或刷新前启动的），接上进度
      resumed = true;
      if (S.p?.id === pid) toast('该项目已有任务在运行，已接上进度');
      await resumeTask(pid);
    } else {
      toast(S.p?.id === pid ? e.message : `${projectLabel(pid)}：${e.message}`, true);
    }
  } finally {
    if (!resumed) {
      delete S.tasks[pid];
      if (S.p?.id === pid) {
        syncBusy();
        render();
      } else {
        renderProjectList(); // 后台项目跑完，只刷新侧栏
      }
    }
  }
}

// ---------- 后台任务续接 ----------

const taskTimers = new Map(); // pid -> interval
const TASK_STEP = { research: 0, outline: 1, content: 2, review: 2, illustrate: 3, cover: 5 };

async function resumeTask(id) {
  if (taskTimers.has(id)) return;
  let task;
  try {
    task = (await api(`/projects/${id}/task`)).task;
  } catch { return; }
  if (!task) {
    delete S.tasks[id];
    if (S.p?.id === id) { syncBusy(); render(); }
    return;
  }

  S.tasks[id] = task.progress || { message: '任务在后台运行中…' };
  renderProjectList();
  if (S.p?.id === id) {
    if (TASK_STEP[task.kind] !== undefined) S.step = TASK_STEP[task.kind];
    syncBusy();
    render();
  }

  const timer = setInterval(async () => {
    let t;
    try {
      t = (await api(`/projects/${id}/task`)).task;
    } catch { /* 网络抖动，下次再试 */ return; }
    if (t) {
      S.tasks[id] = t.progress || S.tasks[id] || { message: '任务在后台运行中…' };
      if (S.p?.id === id) {
        S.progress = S.tasks[id];
        renderProgress();
      }
      return;
    }
    clearInterval(timer);
    taskTimers.delete(id);
    delete S.tasks[id];
    let project = null;
    try {
      project = (await api(`/projects/${id}`)).project;
      await loadProjects();
    } catch { /* 忽略 */ }
    if (S.p?.id === id) {
      if (project) S.p = project;
      syncBusy();
      render();
      toast('后台任务已完成');
    } else {
      renderProjectList();
    }
  }, 1500);
  taskTimers.set(id, timer);
}

function renderProgress() {
  const box = $('#progBox');
  if (!box || !S.progress) return;
  const p = S.progress;
  const n = p.total ? ` (${(p.index ?? 0) + 1}/${p.total})` : '';
  box.querySelector('.msg').textContent = (p.message || '处理中…') + n;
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
  renderProjectList();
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

// ---------- 模型管理 ----------

const MM = { view: null, modelCache: {}, newProv: null };

async function openModels() {
  try {
    MM.view = await api('/models');
  } catch (e) {
    return toast(`读取模型配置失败：${e.message}`, true);
  }
  $('#mmModal').hidden = false;
  renderModels();
}

function applyHealthRoles(roles) {
  if (!S.health || !roles) return;
  S.health.roles = roles;
  renderHealth();
}

function modelOptions(provider) {
  return MM.modelCache[provider] || [];
}

function renderModels() {
  const box = $('#mmBody');
  box.innerHTML = '';
  const v = MM.view;
  if (!v) return;
  const providers = Object.values(v.providers);

  // 角色：切换供应商 / 模型
  box.append(el('div', { class: 'mm-h' }, '角色 → 供应商 / 模型'));
  for (const r of v.roles) {
    const provSel = el('select', { class: 'mm-prov' },
      ...providers.map((p) => el('option', {
        value: p.name,
        ...(p.name === r.provider ? { selected: 'selected' } : {}),
      }, `${p.label}（${p.name}）`)),
    );

    const dlId = `mm-dl-${r.name}`;
    const dl = el('datalist', { id: dlId });
    const fillDl = (prov) => {
      dl.innerHTML = '';
      for (const m of modelOptions(prov)) dl.append(el('option', { value: m }));
    };
    fillDl(r.provider);
    provSel.addEventListener('change', () => fillDl(provSel.value));

    const modelInput = el('input', { value: r.model, list: dlId, placeholder: '模型 ID' });

    const saveBtn = el('button', { class: 'btn sm' }, '保存');
    saveBtn.addEventListener('click', async () => {
      saveBtn.disabled = true;
      try {
        const d = await api(`/models/roles/${r.name}`, {
          method: 'PUT',
          body: { provider: provSel.value, model: modelInput.value.trim() },
        });
        MM.view = d.models;
        applyHealthRoles(d.roles);
        renderModels();
        toast(`已切换 ${r.label}：${provSel.value} / ${modelInput.value.trim()}`);
      } catch (e) {
        toast(e.message, true);
        saveBtn.disabled = false;
      }
    });

    box.append(el('div', { class: 'mm-role', title: r.reason || '' },
      el('div', { class: 'mm-rl' },
        el('b', {}, r.label),
        el('span', { class: 'mm-rk' }, `${r.name}${r.api ? ` · ${r.api}` : ''}`),
      ),
      provSel,
      modelInput,
      dl,
      el('span', { class: `st ${r.ready ? 'ok' : 'no'} mm-st` }, r.ready ? '✓' : '✗'),
      saveBtn,
    ));
  }

  // 供应商：地址、类型、密钥、连通性
  box.append(el('div', { class: 'mm-h' }, '供应商'));
  for (const p of providers) {
    const usedBy = v.roles.filter((r) => r.provider === p.name).map((r) => r.label || r.name);

    const labelIn = el('input', { value: p.label, placeholder: '显示名称' });
    const kindSel = el('select', {},
      ...v.kinds.map((k) => el('option', { value: k, ...(k === p.kind ? { selected: 'selected' } : {}) }, k === 'anthropic' ? 'anthropic（Messages API）' : 'openai（OpenAI 兼容）')));
    const urlIn = el('input', { value: p.baseUrl, placeholder: 'https://…/v1' });
    const keyIn = el('input', { type: 'password', placeholder: p.apiKeySet ? '已配置，留空保持不变' : '粘贴 API Key（写入 .env）', autocomplete: 'off' });
    const keySt = p.apiKeySet
      ? (p.apiKeySource === 'env' ? `密钥来自环境变量 ${p.apiKeyEnv}` : '密钥写在本仓库配置文件里（建议重新填入，迁移到 .env）')
      : '尚未配置密钥';

    const resBox = el('div', { class: 'mm-res' });
    const saveBtn = el('button', { class: 'btn sm primary' }, '保存');
    const testBtn = el('button', { class: 'btn sm' }, '测试连接');
    const delBtn = el('button', { class: 'btn sm danger' }, '删除');
    if (usedBy.length) {
      delBtn.disabled = true;
      delBtn.title = `被 ${usedBy.join('、')} 使用中，先切换角色再删除`;
    }

    saveBtn.addEventListener('click', async () => {
      saveBtn.disabled = true;
      try {
        const d = await api(`/models/providers/${p.name}`, {
          method: 'PUT',
          body: {
            label: labelIn.value.trim(),
            kind: kindSel.value,
            baseUrl: urlIn.value.trim(),
            apiKey: keyIn.value.trim(),
          },
        });
        MM.view = d.models;
        applyHealthRoles(d.roles);
        renderModels();
        toast(`已保存供应商 ${p.name}`);
      } catch (e) {
        toast(e.message, true);
        saveBtn.disabled = false;
      }
    });

    testBtn.addEventListener('click', async () => {
      testBtn.disabled = true;
      resBox.className = 'mm-res';
      resBox.textContent = '正在连接…';
      try {
        const d = await api(`/models/providers/${p.name}/test`, { method: 'POST' });
        if (d.ok) {
          if (d.models?.length) MM.modelCache[p.name] = d.models;
          resBox.className = 'mm-res ok';
          resBox.textContent = `连接正常，返回 ${d.count ?? d.models?.length ?? 0} 个模型${d.models?.length ? `（如 ${d.models.slice(0, 3).join('、')}）` : ''}`;
        } else {
          resBox.className = 'mm-res err';
          resBox.textContent = `连接失败：${d.error || '未知错误'}`;
        }
      } catch (e) {
        resBox.className = 'mm-res err';
        resBox.textContent = `连接失败：${e.message}`;
      }
      testBtn.disabled = false;
    });

    delBtn.addEventListener('click', async () => {
      if (!confirm(`确定删除供应商「${p.label}」？`)) return;
      try {
        const d = await api(`/models/providers/${p.name}`, { method: 'DELETE' });
        MM.view = d.models;
        delete MM.modelCache[p.name];
        applyHealthRoles(d.roles);
        renderModels();
        toast(`已删除供应商 ${p.name}`);
      } catch (e) {
        toast(e.message, true);
      }
    });

    box.append(el('div', { class: 'mm-pc' },
      el('div', { class: 'mm-pc-hd' },
        el('b', {}, p.label),
        el('span', { class: 'mm-rk' }, p.name),
        el('span', { class: `mm-key ${p.apiKeySet ? 'ok' : 'no'}` }, keySt),
      ),
      el('div', { class: 'mm-grid' },
        el('label', {}, '显示名称', labelIn),
        el('label', {}, '接口类型', kindSel),
        el('label', { class: 'wide' }, 'Base URL', urlIn),
        el('label', { class: 'wide' }, 'API Key', keyIn),
      ),
      el('div', { class: 'mm-acts' }, saveBtn, testBtn, el('span', { class: 'spacer' }), delBtn),
      resBox,
    ));
  }

  // 新增供应商
  const np = MM.newProv || (MM.newProv = { name: '', label: '', kind: 'openai', baseUrl: '', apiKey: '' });
  const npName = el('input', { value: np.name, placeholder: '如 deepseek' });
  const npLabel = el('input', { value: np.label, placeholder: '显示名称' });
  const npKind = el('select', {},
    ...v.kinds.map((k) => el('option', { value: k, ...(k === np.kind ? { selected: 'selected' } : {}) }, k === 'anthropic' ? 'anthropic' : 'openai')));
  const npUrl = el('input', { value: np.baseUrl, placeholder: 'https://api.example.com/v1' });
  const npKey = el('input', { type: 'password', value: np.apiKey, placeholder: 'API Key（写入 .env）', autocomplete: 'off' });
  for (const [inp, key] of [[npName, 'name'], [npLabel, 'label'], [npUrl, 'baseUrl'], [npKey, 'apiKey']]) {
    inp.addEventListener('input', () => { np[key] = inp.value; });
  }
  npKind.addEventListener('change', () => { np.kind = npKind.value; });
  const addBtn = el('button', { class: 'btn sm primary' }, '添加供应商');
  addBtn.addEventListener('click', async () => {
    if (!npName.value.trim()) return toast('请填写供应商标识', true);
    addBtn.disabled = true;
    try {
      const d = await api(`/models/providers/${npName.value.trim().toLowerCase()}`, {
        method: 'PUT',
        body: { label: npLabel.value.trim(), kind: npKind.value, baseUrl: npUrl.value.trim(), apiKey: npKey.value.trim() },
      });
      MM.view = d.models;
      MM.newProv = null;
      applyHealthRoles(d.roles);
      renderModels();
      toast('已添加供应商');
    } catch (e) {
      toast(e.message, true);
      addBtn.disabled = false;
    }
  });
  box.append(el('div', { class: 'mm-pc mm-new' },
    el('div', { class: 'mm-pc-hd' }, el('b', {}, '新增供应商')),
    el('div', { class: 'mm-grid' },
      el('label', {}, '标识', npName),
      el('label', {}, '显示名称', npLabel),
      el('label', {}, '接口类型', npKind),
      el('label', { class: 'wide' }, 'Base URL', npUrl),
      el('label', { class: 'wide' }, 'API Key', npKey),
    ),
    el('div', { class: 'mm-acts' }, addBtn),
  ));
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
          S.tasks[p.id] ? el('span', { class: 'busy', title: S.tasks[p.id].message || '生成中' }, '生成中') : null,
        ),
      ),
    );
  }
}

async function openProject(id) {
  try {
    S.p = (await api(`/projects/${id}`)).project;
    S.draft = null;
    S.editingSection = null;
    S.editingText = null;
    S.step = firstUnfinished(S.p);
    syncBusy(); // 切项目时立刻切到该项目自己的任务状态
    render();
    await resumeTask(id); // 刷新前有任务在跑的话，接上进度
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
  if (!has) {
    renderRec();
    return;
  }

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
    el('span', { class: 'msg' }, S.progress?.message || '处理中…'),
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
          if (S.p?.id === p.id) { S.p = d.project; S.step = 1; }
          await loadProjects();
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
          if (S.p?.id === p.id) {
            S.p = d.project;
            S.draft = structuredClone(S.p.outline);
          }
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
          if (S.p?.id !== p.id) return;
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
          if (S.p?.id !== p.id) return;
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
          if (S.p?.id === p.id) S.p = d.project;
          await loadProjects();
        }),
      }, p.article ? '重新生成正文' : '生成正文'),
      p.article ? el('button', { class: 'btn primary', onclick: () => { S.step = 3; render(); } }, '下一步：找配图 →') : null,
      p.article ? el('button', { class: 'btn', onclick: () => { navigator.clipboard.writeText(p.article.markdown); toast('正文 Markdown 已复制'); } }, '复制 Markdown') : null,
    ),
  ));

  if (!p.article) return;

  box.append(reviewCard(p));

  for (const s of p.article.sections) {
    const editing = S.editingSection === s.id;
    const card = el('div', { class: 'card' });

    if (editing) {
      const ta = el('textarea', { rows: 16, style: 'font-size:13px;line-height:1.8' }, S.editingText ?? s.markdown);
      ta.addEventListener('input', () => { S.editingText = ta.value; });
      card.append(
        el('div', { class: 'acts', style: 'margin:0 0 10px' },
          el('span', { class: 'desc', style: 'margin:0' }, `编辑：${s.heading}`),
          el('span', { class: 'spacer' }),
          el('button', {
            class: 'btn primary sm', disabled: S.busy,
            onclick: async () => {
              try {
                const d = await api(`/projects/${p.id}/content/${s.id}`, { method: 'PUT', body: { markdown: S.editingText ?? s.markdown } });
                if (S.p?.id !== p.id) return;
                S.p = d.project;
                S.editingSection = null; S.editingText = null;
                await loadProjects();
                render();
                toast('已保存；下游的配图、排版、封面需要重做');
              } catch (e) { toast(e.message, true); }
            },
          }, '保存本节'),
          el('button', { class: 'btn sm', onclick: () => { S.editingSection = null; S.editingText = null; renderPanel(); } }, '取消'),
        ),
        ta,
      );
    } else {
      card.append(
        el('div', { class: 'article', html: mdToHtml(s.markdown) + `<div class="wordtag">${s.words} 字</div>` }),
        el('div', { class: 'acts', style: 'margin:8px 0 0' },
          el('button', { class: 'btn sm', onclick: () => { S.editingSection = s.id; S.editingText = s.markdown; renderPanel(); } }, '编辑本节'),
        ),
      );
    }
    box.append(card);
  }
}

// 正文评审（参考）：规则检查 + 独立评审模型打分
function reviewCard(p) {
  const r = p.review;
  const card = el('div', { class: 'card' },
    el('h3', {}, '评审（参考）'),
    el('p', { class: 'desc' }, '规则检查是确定性的；打分由独立评审模型给出，只用来横向比较提示词效果，不作权威结论。'),
    el('div', { class: 'acts', style: 'margin-top:10px' },
      el('button', {
        class: 'btn sm', disabled: S.busy,
        onclick: () => run(async (onP) => {
          const d = await sse(`/projects/${p.id}/review`, {}, onP);
          if (S.p?.id === p.id) S.p = d.project;
          await loadProjects();
        }),
      }, r ? '重新评审' : '评审打分（参考）'),
    ),
  );
  if (!r) return card;

  const j = r.judge;
  if (j) {
    card.append(
      el('div', { class: 'rv-head' },
        el('span', { class: 'rv-score' }, String(j.overall)),
        el('span', { class: 'rv-total' }, '/ 5'),
        el('span', { class: 'rv-model' }, r.model ? `${r.model.provider} / ${r.model.model}` : ''),
      ),
      j.summary ? el('p', { class: 'desc', style: 'margin:6px 0 0' }, j.summary) : null,
      el('div', { class: 'rv-dims' }, j.dimensions.map((d) =>
        el('div', { class: 'rv-dim' },
          el('span', { class: 'rv-lbl' }, d.label),
          el('span', { class: 'rv-bar' }, el('i', { style: `width:${d.score * 20}%` })),
          el('b', {}, `${d.score}/5`),
          d.reason ? el('span', { class: 'rv-reason' }, d.reason) : null,
        ),
      )),
    );
    if (j.strengths?.length) {
      card.append(
        el('label', { style: 'margin-top:14px' }, '写得好的地方'),
        el('ul', { class: 'facts' }, j.strengths.map((x) => el('li', {}, x))),
      );
    }
    if (j.issues?.length) {
      card.append(
        el('label', { style: 'margin-top:14px' }, '问题与修改建议'),
        el('div', { class: 'rv-issues' }, j.issues.map((x) =>
          el('div', { class: 'rv-issue' },
            x.quote ? el('div', { class: 'rv-quote' }, `「${x.quote}」`) : null,
            x.problem ? el('div', {}, x.problem) : null,
            x.suggestion ? el('div', { class: 'rv-sug' }, `建议：${x.suggestion}`) : null,
          ),
        )),
      );
    }
  } else if (r.judgeError) {
    card.append(el('div', { class: 'note warn' }, `评审模型未出分：${r.judgeError}`));
  }

  if (r.rules?.items?.length) {
    card.append(
      el('label', { style: 'margin-top:14px' }, `规则检查（${r.rules.warns} 项提醒）`),
      el('div', { class: 'rv-rules' }, r.rules.items.map((it) =>
        el('div', { class: `rv-rule ${it.level}` },
          el('span', { class: 'rv-ic' }, it.level === 'ok' ? '✓' : '!'),
          el('div', {},
            el('div', { class: 'rv-rt' }, `${it.label}${it.count ? `（${it.count}）` : ''}`),
            it.detail ? el('div', { class: 'rv-rd' }, it.detail) : null,
            it.examples?.length ? el('ul', { class: 'rv-ex' }, it.examples.map((e) => el('li', {}, e))) : null,
          ),
        ),
      )),
    );
  }

  card.append(el('div', { class: 'hint', style: 'margin-top:10px' }, r.note || '仅供参考'));
  return card;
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
          if (S.p?.id === p.id) S.p = d.project;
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
    const pid = S.p.id;
    const d = await api(`/projects/${pid}/illustrate/${sectionId}/choose`, {
      method: 'PUT', body: { candidateId },
    });
    if (S.p?.id !== pid) return;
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
      if (S.p?.id !== p.id) { await loadProjects(); return; }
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
    el('label', {}, '封面标题（会印在封面上）'),
    el('input', { id: 'cvTitle', value: cv?.coverText?.title || p.article?.title || p.outline?.title || '', placeholder: '留空则用文章标题' }),
    el('label', {}, '内容摘要（会印在封面上）'),
    el('textarea', { id: 'cvSummary', rows: 2, placeholder: '留空则由模型根据正文自动提炼' }, cv?.coverText?.summary || cv?.brief?.summary || p.article?.subtitle || ''),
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
              title: $('#cvTitle').value.trim(),
              summary: $('#cvSummary').value.trim(),
              extra: $('#cvExtra').value,
              useMaterials: $('#cvMat').checked,
            },
          }, onP);
          if (S.p?.id === p.id) S.p = d.project;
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
        ...[['封面标题', cv.coverText?.title || cv.brief.title], ['封面摘要', cv.coverText?.summary || cv.brief.summary], ['创意', cv.brief.concept], ['主体', cv.brief.subject], ['构图', cv.brief.scene], ['色调', cv.brief.palette], ['氛围', cv.brief.mood]]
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
    const pid = S.p.id;
    const d = await api(`/projects/${pid}/cover/choose`, { method: 'PUT', body: { variantId } });
    if (S.p?.id !== pid) return;
    S.p = d.project;
    render();
    toast('封面已选用');
  } catch (e) { toast(e.message, true); }
}

// ---------- 首页：选题推荐 ----------

function renderRec() {
  const box = $('#homeRec');
  if (!box) return;
  const st = S.topicSug;
  box.innerHTML = '';

  box.append(el('div', { class: 'card' },
    el('datalist', { id: 'industryList' }, INDUSTRIES.map((n) => el('option', { value: n }))),
    el('h3', {}, '选题推荐'),
    el('p', { class: 'desc' }, '选一个行业，实时搜索官网、社交平台和权威新闻的最新动态，推荐值得写的选题。'),
    el('div', { class: 'rec-bar' },
      el('input', {
        id: 'recIndustry', list: 'industryList', value: st.industry,
        placeholder: '选择或输入一个行业，例如：人工智能',
        onkeydown: (e) => { if (e.key === 'Enter') suggestTopics(); },
      }),
      el('button', { class: 'btn primary', disabled: st.loading, onclick: suggestTopics },
        st.loading ? '正在搜索…' : '搜索最新动态'),
    ),
  ));

  if (st.loading) {
    box.append(el('div', { class: 'card' },
      el('div', { class: 'prog', style: 'margin:0' },
        el('span', { class: 'spin' }),
        el('span', {}, `正在实时搜索「${st.industry}」的最新动态…`),
      ),
    ));
    return;
  }
  if (st.error) {
    box.append(el('div', { class: 'note err' }, st.error));
    return;
  }
  const d = st.data;
  if (!d) return;
  if (d.degraded || d.note) box.append(degradedNote(d));
  if (!d.topics?.length) {
    box.append(el('div', { class: 'note' }, '没有找到可推荐的选题，换个行业或关键词试试。'));
    return;
  }

  box.append(el('div', { class: 'card' },
    el('h3', {}, `${d.industry} · 最新选题推荐`),
    el('p', { class: 'desc' }, `基于 ${d.sources?.length || 0} 条实时检索资料（权威新闻 / 官方网站 / 社交平台）生成，点击「用这个选题」可带入新建。`),
    el('div', { class: 'rec-list' }, d.topics.map((t) => {
      const srcs = (t.sourceIndexes || []).map((i) => d.sources[i]).filter(Boolean);
      return el('div', { class: 'rec-item' },
        el('div', { class: 'rec-hd' },
          el('div', { class: 'rec-title' }, t.title),
          el('button', { class: 'btn sm', onclick: () => useTopic(t, d) }, '用这个选题 →'),
        ),
        t.angle ? el('div', { class: 'rec-angle' }, `切入角度：${t.angle}`) : null,
        t.reason ? el('div', { class: 'rec-reason' }, t.reason) : null,
        t.keywords?.length
          ? el('div', { class: 'tags' }, t.keywords.map((k) => el('span', { class: 'tag' }, k)))
          : null,
        srcs.length
          ? el('div', { class: 'rec-srcs' }, srcs.map((s) =>
              el('div', { class: 'rec-src' },
                el('span', { class: 'cat' }, s.category || '来源'),
                el('a', { href: s.url, target: '_blank', rel: 'noreferrer' }, s.title || s.url),
                el('span', { class: 'meta' }, `${s.site || ''}${s.date ? ` · ${s.date}` : ''}`),
              ),
            ))
          : null,
      );
    })),
  ));
}

async function suggestTopics() {
  const industry = ($('#recIndustry')?.value || S.topicSug.industry || '').trim();
  if (!industry) return toast('请先选择或输入一个行业', true);
  if (S.topicSug.loading) return;
  S.topicSug = { industry, loading: true, data: null, error: '' };
  renderRec();
  try {
    const d = await api('/topics/suggest', { method: 'POST', body: { industry } });
    S.topicSug.data = d;
  } catch (e) {
    S.topicSug.error = e.message;
  }
  S.topicSug.loading = false;
  renderRec();
}

function useTopic(topic, data) {
  const srcs = (topic.sourceIndexes || []).map((i) => data.sources?.[i]).filter(Boolean);
  $('#mTopic').value = topic.title;
  $('#mNotes').value = [
    topic.angle ? `切入角度：${topic.angle}` : '',
    topic.reason ? `选题理由：${topic.reason}` : '',
    srcs.length ? `参考来源：\n${srcs.map((s) => `- ${s.title} ${s.url}`).join('\n')}` : '',
  ].filter(Boolean).join('\n');
  openModal();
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
$('#modelsBtn').onclick = openModels;
$('#mmClose').onclick = () => ($('#mmModal').hidden = true);
$('#mmModal').onclick = (e) => { if (e.target.id === 'mmModal') $('#mmModal').hidden = true; };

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
    syncBusy();
    render();
  } catch (e) { toast(e.message, true); }
};

$('#delBtn').onclick = async () => {
  if (!S.p || !confirm(`确定删除「${S.p.outline?.title || S.p.topic}」？该项目的所有产物都会丢失。`)) return;
  try {
    const pid = S.p.id;
    await api(`/projects/${pid}`, { method: 'DELETE' });
    if (taskTimers.has(pid)) { clearInterval(taskTimers.get(pid)); taskTimers.delete(pid); }
    delete S.tasks[pid];
    if (S.p?.id === pid) S.p = null;
    S.draft = null;
    syncBusy();
    await loadProjects();
    render();
    toast('已删除');
  } catch (e) { toast(e.message, true); }
};

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { $('#modal').hidden = true; $('#mmModal').hidden = true; $('#lightbox').hidden = true; }
});

boot();
