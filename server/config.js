// 统一配置加载：.env + config/models.json
// 流水线只通过 role 名字拿模型，不认具体厂商和型号。

import { readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

function loadEnv() {
  const file = join(ROOT, '.env');
  if (!existsSync(file)) return;
  for (const raw of readFileSync(file, 'utf8').split('\n')) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const eq = line.indexOf('=');
    if (eq < 0) continue;
    const key = line.slice(0, eq).trim();
    let val = line.slice(eq + 1).trim();
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
      val = val.slice(1, -1);
    }
    if (!(key in process.env)) process.env[key] = val;
  }
}
loadEnv();

const CONFIG_FILE = join(ROOT, 'config/models.json');

function loadConfigFile() {
  return JSON.parse(readFileSync(CONFIG_FILE, 'utf8'));
}

// 导出的是同一个对象引用：模型管理里改完配置后原地 reload，各处 import 的 config 立刻生效
export const config = loadConfigFile();

export function reloadConfig() {
  const fresh = loadConfigFile();
  for (const k of Object.keys(config)) delete config[k];
  Object.assign(config, fresh);
  return config;
}

// 环境变量名（全大写/下划线等）去 process.env 取；旧配置里把密钥明文写在 apiKeyEnv 的，按字面值用
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
export function providerApiKey(provider) {
  const raw = provider?.apiKeyEnv;
  if (!raw) return undefined;
  return ENV_NAME.test(raw) ? process.env[raw] : raw;
}

/** 解析某个角色 -> { provider, baseUrl, apiKey, model, ... } */
export function resolveRole(roleName) {
  const role = config.roles[roleName];
  if (!role) throw new Error(`未知角色 "${roleName}"，请检查 config/models.json 的 roles`);

  const provider = config.providers[role.provider];
  if (!provider) throw new Error(`角色 "${roleName}" 指向未知 provider "${role.provider}"`);

  const baseUrl =
    (provider.baseUrlEnv && process.env[provider.baseUrlEnv]) || provider.baseUrl;
  const apiKey = providerApiKey(provider);

  return {
    roleName,
    label: role.label || roleName,
    providerName: role.provider,
    providerKind: provider.kind || 'openai',
    baseUrl: (baseUrl || '').replace(/\/+$/, ''),
    apiKey,
    model: role.model,
    api: role.api || 'chat',
    tools: role.tools || [],
    temperature: role.temperature,
    maxOutputTokens: role.maxOutputTokens,
    size: role.size,
    watermark: role.watermark,
  };
}

/** 启动自检：哪些角色凭证齐全 */
export function auditRoles() {
  return Object.keys(config.roles).map((name) => {
    try {
      const r = resolveRole(name);
      return {
        role: name,
        label: r.label,
        provider: r.providerName,
        model: r.model,
        ready: Boolean(r.baseUrl && r.apiKey),
        reason: !r.apiKey
          ? `缺少环境变量 ${config.providers[r.providerName].apiKeyEnv}`
          : !r.baseUrl
            ? '缺少 baseUrl'
            : '',
      };
    } catch (e) {
      return { role: name, ready: false, reason: e.message };
    }
  });
}
