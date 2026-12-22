<script setup lang="ts">
import { authors } from '../utils/authors'
import type { Author } from '../types/project'

const author = defineModel<Author>({ required: true })
</script>

<template>
  <label>创作角色
    <select v-model="author" data-testid="author-picker">
      <option v-if="!authors.some(item => Object.entries(author).every(([key, value]) => item[key as keyof Author] === value))" :value="author">{{ author.name }}（项目已保存）</option>
      <option v-for="item in authors" :key="item.name" :value="item">{{ item.name }}</option>
    </select>
  </label>
  <p v-if="author" class="desc">{{ [author.style, author.audience].filter(Boolean).join(' · ') }}</p>
</template>
