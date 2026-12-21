// 项目持久化：一个项目一个 JSON 文件，存 data/projects/。
// 每步产物都落盘，刷新页面、重启服务都不丢，也方便回退重做某一步。

import { readFileSync, writeFileSync, readdirSync, existsSync, mkdirSync, renameSync, unlinkSync } from 'node:fs';
import { join } from 'node:path';
import { ROOT } from './config.js';

const DIR = join(ROOT, 'data/projects');

export const STEPS = ['research', 'outline', 'content', 'illustrate', 'layout', 'cover'];

function ensure() {
  mkdirSync(DIR, { recursive: true });
}

function pathOf(id) {
  if (!/^[a-z0-9-]+$/i.test(id)) throw new Error('非法项目 ID');
  return join(DIR, `${id}.json`);
}

export function createProject({ topic, notes = '', requirements = {} }) {
  ensure();
  const t = String(topic || '').trim();
  if (!t) throw new Error('选题不能为空');

  const id = `p${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36).padStart(2, '0')}`;
  const now = new Date().toISOString();
  const project = {
    id,
    topic: t,
    notes: String(notes || ''),
    requirements: {
      words: Number(requirements.words) || 2000,
      style: String(requirements.style || '专业、克制、有信息密度'),
      extra: String(requirements.extra || ''),
    },
    createdAt: now,
    updatedAt: now,
    step: 0,
    research: null,
    outline: null,
    article: null,
    illustrations: null,
    layout: null,
    cover: null,
    review: null, // 正文评审（参考）：规则检查 + 评审模型打分
  };
  save(project);
  return project;
}

export function load(id) {
  const p = pathOf(id);
  if (!existsSync(p)) throw new Error(`项目 ${id} 不存在`);
  return JSON.parse(readFileSync(p, 'utf8'));
}

export function save(project) {
  ensure();
  project.updatedAt = new Date().toISOString();
  project.step = STEPS.filter((k) => project[STEP_FIELD[k]]).length;
  // 先写临时文件再改名，避免中途崩溃留下半截 JSON
  const tmp = `${pathOf(project.id)}.tmp`;
  writeFileSync(tmp, JSON.stringify(project, null, 2));
  renameSync(tmp, pathOf(project.id));
  return project;
}

const STEP_FIELD = {
  research: 'research',
  outline: 'outline',
  content: 'article',
  illustrate: 'illustrations',
  layout: 'layout',
  cover: 'cover',
};

export function listProjects() {
  ensure();
  return readdirSync(DIR)
    .filter((f) => f.endsWith('.json'))
    .map((f) => {
      try {
        const p = JSON.parse(readFileSync(join(DIR, f), 'utf8'));
        return {
          id: p.id,
          topic: p.topic,
          title: p.outline?.title || p.article?.title || '',
          step: p.step || 0,
          words: p.article?.words || 0,
          hasCover: Boolean(p.cover?.chosenId),
          updatedAt: p.updatedAt,
        };
      } catch {
        return null;
      }
    })
    .filter(Boolean)
    .sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)));
}

export function removeProject(id) {
  const p = pathOf(id);
  if (existsSync(p)) unlinkSync(p);
}

/** 改了上游某步，下游产物就失效了，清掉以免拿旧数据排版 */
export function invalidateFrom(project, step) {
  const order = STEPS.indexOf(step);
  if (order < 0) return project;
  for (const s of STEPS.slice(order + 1)) project[STEP_FIELD[s]] = null;
  // 正文或其上游变了，基于旧正文的评审也失效
  if (order <= STEPS.indexOf('content')) project.review = null;
  return project;
}
