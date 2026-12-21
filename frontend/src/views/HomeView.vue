<script setup lang="ts">
import { computed } from 'vue'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'

const projects = useProjectsStore()
const ui = useUiStore()
const recent = computed(() => projects.list.slice(0, 6))
</script>

<template>
  <div class="empty" data-testid="home-empty">
    <h2>从一个选题开始</h2>
    <p>搜集资料 → 生成大纲 → 撰写正文 → 章节配图 → 排版 → 封面</p>
    <button class="btn primary" data-testid="home-new-topic" @click="ui.openNewTopic()">
      + 新建选题
    </button>

    <div v-if="recent.length" class="home-recent">
      <div class="side-title">最近的项目</div>
      <router-link
        v-for="p in recent"
        :key="p.id"
        class="home-recent-item"
        :to="{ name: 'workbench', params: { id: p.id } }"
      >
        <span class="t">{{ p.title || p.topic }}</span>
        <span class="m">{{ p.step }}/6</span>
      </router-link>
    </div>
  </div>
</template>
