<script setup lang="ts">
import type { SkillCall, SkillPreview } from '../types/project'

defineProps<{ snapshot: SkillPreview }>()

const FIELD_LABELS: Record<string, string> = {
  genre: '体裁',
  theme: '真正主题',
  hook: '切入点',
  question: '核心问题',
  thesis: '文章主线判断',
  audience: '目标读者',
  avoid: '避免方向',
  counter: '反方观点',
  takeaway: '读者收获',
  title: '标题',
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function fieldLabel(key: string): string {
  return FIELD_LABELS[key] || key
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '（无）'
  if (typeof value === 'string') return value || '（空）'
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function scalarText(value: unknown): string {
  if (value === null || value === undefined) return '（无）'
  if (typeof value === 'string') return value || '（空）'
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return formatValue(value)
}

function kindLabel(call: SkillCall): string {
  if (call.kind === 'search') return '搜索'
  if (call.kind === 'vision') return '视觉模型'
  if (call.kind === 'image') return '生图模型'
  return '文本模型'
}

function chainText(call: SkillCall): string {
  return (call.chain || []).map((c) => c.label || c.key).join(' → ') || '未配置'
}

function hasParams(call: SkillCall): boolean {
  return (
    call.temperature != null ||
    call.maxOutputTokens != null ||
    Boolean(call.size) ||
    Boolean(call.outputFormat)
  )
}
</script>

<template>
  <div class="skill-snapshot">
    <div v-if="snapshot.warnings.length" class="skill-warnings" data-testid="skill-warnings">
      <p v-for="(w, i) in snapshot.warnings" :key="i" class="note warn">{{ w }}</p>
    </div>

    <div class="skill-block" data-testid="skill-inputs">
      <h4>本步读取的输入 <span class="skill-count">{{ snapshot.inputs.length }}</span></h4>
      <details
        v-for="item in snapshot.inputs"
        :key="item.key"
        class="skill-item"
        :data-testid="`skill-input-${item.key}`"
      >
        <summary>
          <b>{{ item.label }}</b>
          <span class="skill-source">{{ item.source }}</span>
          <span v-if="item.present && item.summary" class="skill-input-summary">{{ item.summary }}</span>
          <span class="tag" :class="item.present ? 'ok' : item.required ? 'warn' : ''">
            {{ item.present ? '已提供' : item.required ? '缺少（必填）' : '未提供（可选）' }}
          </span>
        </summary>
        <p v-if="item.note" class="desc skill-note">{{ item.note }}</p>
        <dl v-if="isRecord(item.value)" class="skill-kv">
          <template v-for="(value, key) in item.value" :key="key">
            <dt>{{ fieldLabel(String(key)) }}</dt>
            <dd>{{ scalarText(value) }}</dd>
          </template>
        </dl>
        <pre v-else class="skill-pre">{{ formatValue(item.value) }}</pre>
      </details>
    </div>

    <div class="skill-block" data-testid="skill-outputs">
      <h4>将产出 <span class="skill-count">{{ snapshot.outputs.length }}</span></h4>
      <ul class="skill-output-list">
        <li v-for="o in snapshot.outputs" :key="o.key">
          <b>{{ o.label || o.key }}</b>
          <span v-if="o.description" class="skill-output-desc">{{ o.description }}</span>
        </li>
      </ul>
    </div>

    <div class="skill-block" data-testid="skill-calls">
      <div class="skill-block-head">
        <h4>将使用的模型与搜索 <span class="skill-count">{{ snapshot.calls.length }}</span></h4>
        <span v-if="snapshot.calls.length" class="desc skill-block-hint">提示词默认折叠，需要核对时展开</span>
      </div>
      <p v-if="!snapshot.calls.length" class="desc">本步不调用模型，也不发起网络请求。</p>
      <div
        v-for="(call, idx) in snapshot.calls"
        :key="call.key"
        class="skill-call"
        :data-testid="`skill-call-${call.key}`"
      >
        <div class="skill-call-head">
          <b>{{ idx + 1 }}. {{ call.label }}</b>
          <span class="skill-kind">{{ kindLabel(call) }}</span>
          <template v-if="call.kind === 'search'">
            <span class="skill-source">链路：{{ chainText(call) }} · top {{ call.limit }} · {{ call.intent }}</span>
          </template>
          <template v-else>
            <span class="skill-source">{{ call.roleLabel || call.role }} · {{ call.provider }} / {{ call.model }}</span>
            <span class="tag" :class="call.ready ? 'ok' : 'warn'">
              {{ call.ready ? '就绪' : call.reason || '未就绪' }}
            </span>
          </template>
        </div>
        <p v-if="call.note" class="desc skill-note">{{ call.note }}</p>
        <template v-if="call.kind === 'search'">
          <p class="skill-query">检索内容：{{ call.query }}</p>
        </template>
        <template v-else>
          <details v-if="hasParams(call)" class="skill-prompt">
            <summary>调用参数</summary>
            <div class="skill-meta">
              <span v-if="call.temperature != null" class="tag">temperature {{ call.temperature }}</span>
              <span v-if="call.maxOutputTokens != null" class="tag">max tokens {{ call.maxOutputTokens }}</span>
              <span v-if="call.size" class="tag">尺寸 {{ call.size }}</span>
              <span v-if="call.outputFormat" class="tag">输出 {{ call.outputFormat }}</span>
            </div>
          </details>
          <details v-if="call.system" class="skill-prompt">
            <summary>系统提示词（{{ call.system.length }} 字）</summary>
            <pre class="skill-pre">{{ call.system }}</pre>
          </details>
          <details class="skill-prompt">
            <summary>提交给模型的内容（{{ (call.prompt || '').length }} 字）</summary>
            <pre class="skill-pre">{{ call.prompt }}</pre>
          </details>
          <div v-if="call.outputFields?.length" class="skill-fields">
            <span class="skill-fields-label">期望返回：</span>
            <span v-for="f in call.outputFields" :key="f.key" class="tag">{{ f.label || f.key }}</span>
          </div>
        </template>
      </div>
    </div>

    <div v-if="snapshot.notes.length" class="skill-notes" data-testid="skill-notes">
      <p v-for="(n, i) in snapshot.notes" :key="i" class="desc">{{ n }}</p>
    </div>
  </div>
</template>

<style scoped>
.skill-snapshot {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.skill-warnings .note {
  margin-bottom: 6px;
}
.skill-block h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 650;
  color: var(--fg);
}
.skill-block-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
}
.skill-block-head h4 {
  margin-bottom: 8px;
}
.skill-block-hint {
  margin: 0 0 8px;
  font-size: 11.5px;
}
.skill-count {
  font-size: 11px;
  font-weight: 600;
  color: var(--faint);
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 0 6px;
  line-height: 17px;
}
.skill-item,
.skill-call {
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--panel);
  padding: 8px 10px;
  margin-bottom: 8px;
}
.skill-item summary,
.skill-prompt summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
}
.skill-prompt summary {
  display: list-item;
  color: var(--sub);
  margin: 6px 0 4px;
}
.skill-source {
  font-size: 11.5px;
  color: var(--faint);
}
.skill-kind {
  font-size: 11px;
  color: var(--sub);
  background: var(--bg);
  border-radius: 20px;
  padding: 1px 7px;
}
.skill-input-summary {
  font-size: 12px;
  color: var(--sub);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.skill-note {
  margin: 6px 0;
}
.skill-pre {
  margin: 8px 0 0;
  padding: 10px 12px;
  border-radius: var(--r-sm);
  background: var(--bg);
  border: 1px solid var(--line);
  font: 12px/1.6 var(--mono);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 320px;
  overflow: auto;
  color: var(--fg);
}
.skill-kv {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 6px 12px;
  margin: 8px 0 0;
  padding: 10px 12px;
  border-radius: var(--r-sm);
  background: var(--bg);
  border: 1px solid var(--line);
  font-size: 12.5px;
  line-height: 1.6;
}
.skill-kv dt {
  color: var(--faint);
  white-space: nowrap;
}
.skill-kv dd {
  margin: 0;
  color: var(--fg);
  overflow-wrap: anywhere;
}
.skill-call-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
}
.skill-query {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--sub);
}
.skill-meta,
.skill-fields {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.skill-fields-label {
  font-size: 11.5px;
  color: var(--faint);
}
.skill-output-list {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12.5px;
}
.skill-output-desc {
  color: var(--sub);
  font-size: 12px;
  margin-left: 6px;
}
.skill-notes .desc {
  margin: 0 0 4px;
}
.tag.ok {
  color: var(--ok);
  border-color: color-mix(in srgb, var(--ok) 30%, transparent);
  background: color-mix(in srgb, var(--ok) 8%, transparent);
}
.tag.warn {
  color: var(--warn);
  border-color: color-mix(in srgb, var(--warn) 30%, transparent);
  background: color-mix(in srgb, var(--warn) 8%, transparent);
}
</style>
