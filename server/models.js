// 模型管理：在界面上切换角色所用供应商/模型，维护供应商（baseUrl、密钥、类型）。
// 落盘规则：供应商与角色写 config/models.json；密钥只写 .env（chmod 600），配置里只留环境变量名。
// 任何接口返回都不带密钥原文。

import { readFileSync, writeFileSync, existsSync, chmodSync, renameSync } from 'node:fs';
import { join } from 'node:path';
import { ROOT, config, reloadConfig, auditRoles, providerApiKey } from './config.js';

const CONFIG_FILE = join(ROOT, 'config/models.json');
const ENV_FILE = join(ROOT, '.env');
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
export const PROVIDER_KINDS = ['openai', 'anthropic'];
export const ROLE_APIS = ['chat', 'responses', 'images', 'messages'];

const isEnvName = (s) => ENV_NAME.test(String(s || ''));

function saveConfig(next) {
  const tmp = `${CONFIG_FILE}.tmp`;
  writeFileSync(tmp, `${JSON.stringify(next, null, 2)}\n`);
  renameSync(tmp, CONFIG_FILE);
  reloadConfig();
}

function writeEnvVar(name, value) {
  if (/[\r\n]/.test(value)) throw new Error('密钥格式不合法');
  let lines = existsSync(ENV_FILE) ? readFileSync(ENV_FILE, 'utf8').split('\n') : [];
  if (lines.length && lines[lines.length - 1] === '') lines.pop();
  let found = false;
  lines = lines.map((raw) => {
    const eq = raw.indexOf('=');
    if (eq > 0 && raw.slice(0, eq).trim() === name) {
      found = true;
      return `${name}=${value}`;
    }
    return raw;
  });
  if (!found) lines.push(`${name}=${value}`);
  writeFileSync(ENV_FILE, `${lines.join('\n')}\n`, { mode: 0o600 });
  try { chmodSync(ENV_FILE, 0o600); } catch { /* 忽略权限设置失败 */ }
  process.env[name] = value;
}

/** 给界面的脱敏视图 */
export function providerView(name, provider) {
  const env = String(provider.apiKeyEnv || '');
  const envName = isEnvName(env) ? env : '';
  const hasKey = Boolean(env && (envName ? process.env[envName] : true));
  return {
    name,
    label: provider.label || name,
    kind: provider.kind || 'openai',
    baseUrl: provider.baseUrl || '',
    apiKeyEnv: envName,
    apiKeySet: hasKey,
    // 'env' = 密钥在环境变量/'.env'；'config' = 旧配置里密钥明文写在 models.json
    apiKeySource: hasKey ? (envName ? 'env' : 'config') : '',
  };
}

export function getModelsView() {
  const audit = Object.fromEntries(auditRoles().map((a) => [a.role, a]));
  return {
    roles: Object.entries(config.roles).map(([name, role]) => ({
      name,
      label: role.label || name,
      provider: role.provider,
      model: role.model || '',
      api: role.api || 'chat',
      temperature: role.temperature ?? null,
      maxOutputTokens: role.maxOutputTokens ?? null,
      ready: Boolean(audit[name]?.ready),
      reason: audit[name]?.reason || '',
    })),
    providers: Object.fromEntries(
      Object.entries(config.providers).map(([n, p]) => [n, providerView(n, p)]),
    ),
    kinds: PROVIDER_KINDS,
    apis: ROLE_APIS,
  };
}

/** 切换某个角色的供应商 / 模型 / 参数 */
export function updateRole(name, patch = {}) {
  const role = config.roles[name];
  if (!role) throw new Error(`未知角色 ${name}`);

  const providerName = String(patch.provider ?? role.provider ?? '').trim();
  if (!config.providers[providerName]) throw new Error(`未知供应商 ${providerName || '（空）'}`);

  const model = String(patch.model ?? role.model ?? '').trim();
  if (!model) throw new Error('模型名不能为空');

  const nextRole = { ...role, provider: providerName, model };

  if (patch.api !== undefined && patch.api !== '') {
    const api = String(patch.api);
    if (!ROLE_APIS.includes(api)) throw new Error(`调用方式只支持 ${ROLE_APIS.join(' / ')}`);
    nextRole.api = api;
  }

  if (patch.temperature !== undefined && patch.temperature !== null && patch.temperature !== '') {
    const t = Number(patch.temperature);
    if (!Number.isFinite(t) || t < 0 || t > 2) throw new Error('temperature 需在 0 ~ 2 之间');
    nextRole.temperature = t;
  }

  saveConfig({ ...config, roles: { ...config.roles, [name]: nextRole } });
  return getModelsView();
}

function defaultKeyEnv(name) {
  return `PROVIDER_${name.toUpperCase().replace(/[^A-Z0-9]/g, '_')}_API_KEY`;
}

/** 新增或修改供应商。apiKey 留空表示保持原有密钥不变。 */
export function saveProvider(name, patch = {}) {
  const key = String(name || '').trim().toLowerCase();
  if (!/^[a-z][a-z0-9_-]{0,31}$/.test(key)) {
    throw new Error('供应商标识需小写字母开头，只含小写字母、数字、-、_，最长 32 位');
  }

  const existing = config.providers[key];
  const baseUrl = String(patch.baseUrl ?? existing?.baseUrl ?? '').trim().replace(/\/+$/, '');
  if (!/^https?:\/\/[^\s/]+/.test(baseUrl)) throw new Error('baseUrl 需以 http:// 或 https:// 开头');

  const kind = String(patch.kind ?? existing?.kind ?? 'openai');
  if (!PROVIDER_KINDS.includes(kind)) throw new Error(`kind 只支持 ${PROVIDER_KINDS.join(' / ')}`);

  const label = String(patch.label ?? existing?.label ?? key).trim() || key;

  const provider = { ...(existing || {}), label, kind, baseUrl };

  const newKey = String(patch.apiKey || '').trim();
  if (newKey) {
    const envName = isEnvName(existing?.apiKeyEnv) ? existing.apiKeyEnv : defaultKeyEnv(key);
    writeEnvVar(envName, newKey);
    provider.apiKeyEnv = envName;
  } else if (!provider.apiKeyEnv) {
    provider.apiKeyEnv = defaultKeyEnv(key);
  }

  saveConfig({ ...config, providers: { ...config.providers, [key]: provider } });
  return getModelsView();
}

export function deleteProvider(name) {
  if (!config.providers[name]) throw new Error('供应商不存在');
  const used = Object.entries(config.roles).filter(([, r]) => r.provider === name).map(([n]) => n);
  if (used.length) throw new Error(`角色 ${used.join('、')} 还在用该供应商，请先切到其他供应商`);

  const providers = { ...config.providers };
  delete providers[name];
  saveConfig({ ...config, providers });
  return getModelsView();
}

/** 测试供应商连通性：拉一次模型列表（不产生生成费用） */
export async function testProvider(name) {
  const provider = config.providers[name];
  if (!provider) throw new Error('供应商不存在');

  const baseUrl = ((provider.baseUrlEnv && process.env[provider.baseUrlEnv]) || provider.baseUrl || '')
    .replace(/\/+$/, '');
  const apiKey = providerApiKey(provider);
  if (!baseUrl) return { ok: false, error: '缺少 baseUrl' };
  if (!apiKey) return { ok: false, error: `缺少密钥（${isEnvName(provider.apiKeyEnv) ? `环境变量 ${provider.apiKeyEnv}` : '尚未配置'}）` };

  const kind = provider.kind || 'openai';
  const url = kind === 'anthropic' ? `${baseUrl}/v1/models` : `${baseUrl}/models`;
  const headers = kind === 'anthropic'
    ? { 'x-api-key': apiKey, 'anthropic-version': '2023-06-01' }
    : { Authorization: `Bearer ${apiKey}` };

  try {
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(15000) });
    const text = await res.text();
    if (!res.ok) {
      return { ok: false, status: res.status, error: `HTTP ${res.status}：${text.slice(0, 200)}` };
    }
    let data;
    try { data = JSON.parse(text); } catch { data = null; }
    const list = Array.isArray(data?.data) ? data.data : Array.isArray(data?.models) ? data.models : [];
    const models = list.map((m) => m?.id || m?.name || m?.model || '').filter(Boolean);
    return { ok: true, status: res.status, count: models.length, models: models.slice(0, 200) };
  } catch (e) {
    return { ok: false, error: e.message || String(e) };
  }
}
