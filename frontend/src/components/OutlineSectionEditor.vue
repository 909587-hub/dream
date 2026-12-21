<script setup lang="ts">
import { computed, ref } from 'vue'
import type { OutlineSection } from '../types/project'

const props = defineProps<{ section: OutlineSection; index: number; total: number }>()
const emit = defineEmits<{ 'move-up': []; 'move-down': []; remove: [] }>()

const open = ref(false)

const pointsText = computed({
  get: () => (props.section.points || []).join('\n'),
  set: (v: string) => {
    props.section.points = v
      .split('\n')
      .map((x) => x.trim())
      .filter(Boolean)
  },
})

const indexesText = computed({
  get: () => (props.section.sourceIndexes || []).join(','),
  set: (v: string) => {
    props.section.sourceIndexes = v
      .split(/[,，\s]+/)
      .map((x) => x.trim())
      .filter(Boolean)
      .map(Number)
      .filter((n) => Number.isFinite(n))
  },
})
</script>

<template>
  <div :class="['sec', { open }]" :data-testid="`outline-section-${index}`">
    <div class="sec-hd">
      <span class="n">{{ index + 1 }}</span>
      <input v-model="section.heading" :placeholder="`第 ${index + 1} 节标题`" />
      <div class="ops">
        <button class="iconbtn" type="button" title="展开 / 收起" @click="open = !open">✎</button>
        <button
          class="iconbtn"
          type="button"
          title="上移"
          :disabled="index === 0"
          @click="emit('move-up')"
        >
          ↑
        </button>
        <button
          class="iconbtn"
          type="button"
          title="下移"
          :disabled="index === total - 1"
          @click="emit('move-down')"
        >
          ↓
        </button>
        <button
          class="iconbtn"
          type="button"
          title="删除"
          :disabled="total <= 1"
          @click="emit('remove')"
        >
          ×
        </button>
      </div>
    </div>
    <div class="sec-fold">{{ section.summary || '（未填写本节要点）' }}</div>
    <div class="sec-body">
      <label>本节要讲清楚什么</label>
      <textarea v-model="section.summary" rows="2"></textarea>
      <label>要点（每行一条）</label>
      <textarea v-model="pointsText" rows="3"></textarea>
      <label>配图提示（用于检索原图，越具体越好）</label>
      <input v-model="section.imageHint" placeholder="例如：黄仁勋在 GTC 发布会舞台上手持新芯片" />
      <div class="row">
        <div>
          <label>建议字数</label>
          <input v-model.number="section.wordBudget" type="number" />
        </div>
        <div class="grow">
          <label>引用资料编号（逗号分隔）</label>
          <input v-model="indexesText" placeholder="0,2,5" />
        </div>
      </div>
    </div>
  </div>
</template>
