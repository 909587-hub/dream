<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ degraded?: boolean; note?: string | null }>()

interface Segment {
  text: string
  url?: string
}

const visible = computed(() => Boolean(props.degraded || props.note))
const parts = computed<Segment[]>(() => {
  const text = props.note || '当前使用占位数据'
  const out: Segment[] = []
  const re = /(https?:\/\/[^\s，。；]+)/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) })
    out.push({ text: m[1], url: m[1] })
    last = m.index + m[1].length
  }
  if (last < text.length) out.push({ text: text.slice(last) })
  return out
})
</script>

<template>
  <div v-if="visible" class="note warn" data-testid="degraded-note">
    <template v-for="(p, i) in parts" :key="i">
      <a v-if="p.url" :href="p.url" target="_blank" rel="noreferrer">{{ p.text }}</a>
      <template v-else>{{ p.text }}</template>
    </template>
  </div>
</template>
