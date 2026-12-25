<script setup lang="ts">
import { computed, ref } from 'vue'
import { authors, defaultAuthor, emptyAuthor, saveAuthors } from '../utils/authors'
import { preferences, savePreferences } from '../utils/preferences'
import { useUiStore } from '../stores/ui'
import type { Author } from '../types/project'

const ui = useUiStore()
const draft = ref<Author | null>(null)
const index = ref(-1)
const defaultName = computed(() => defaultAuthor().name)
function setDefault(name: string): void {
  if (preferences.value.author === name) return
  try {
    savePreferences({ ...preferences.value, author: name })
    ui.notify(`已将「${name}」设为默认角色`)
  } catch {
    ui.notify('保存失败，请检查浏览器存储权限', true)
  }
}
function edit(position: number): void {
  index.value = position
  draft.value = { ...(authors.value[position] ?? emptyAuthor) }
}
function persist(values: Author[]): void {
  try {
    saveAuthors(values)
    draft.value = null
    ui.notify('创作角色已更新')
  } catch {
    ui.notify('保存失败，请检查浏览器存储权限', true)
  }
}
function save(): void {
  const author = draft.value
  if (!author) return
  if (!author.name || authors.value.some((item, pos) => pos !== index.value && item.name === author.name)) {
    ui.notify('请输入不重复的角色名称', true)
    return
  }
  const previous = index.value >= 0 ? authors.value[index.value]?.name : ''
  const wasDefault = !!previous && previous === defaultName.value
  const values = [...authors.value]
  values[index.value < 0 ? values.length : index.value] = { ...author }
  persist(values)
  if (wasDefault && previous !== author.name) {
    try {
      savePreferences({ ...preferences.value, author: author.name })
    } catch {
      // 默认角色偏好写不进去时，下次打开会回退到第一个角色
    }
  }
}
function remove(position: number): void {
  if (authors.value.length <= 1) return
  const target = authors.value[position]
  if (!target || !window.confirm('删除此角色模板？已有项目保留原角色。')) return
  const wasDefault = target.name === defaultName.value
  const remaining = authors.value.filter((_, pos) => pos !== position)
  persist(remaining)
  if (wasDefault) {
    try {
      savePreferences({ ...preferences.value, author: remaining[0]?.name ?? '' })
    } catch {
      // 忽略存储异常，默认角色会回退到列表第一个
    }
  }
}
</script>

<template>
  <section class="card">
    <h3>创作角色</h3>
    <p class="desc">模板保存在此浏览器。选中的单选项就是默认角色，生成选题、大纲和正文时都会按它注入提示词；修改默认角色或模板后，下次生成即生效。</p>
    <form v-if="draft" @submit.prevent="save">
      <label>角色名称<input v-model.trim="draft.name" required maxlength="80" /></label>
      <label>身份背景<input v-model="draft.background" maxlength="1000" /></label>
      <label>语言风格<input v-model="draft.style" maxlength="500" /></label>
      <label>目标读者<input v-model="draft.audience" maxlength="500" /></label>
      <label>写作习惯<textarea v-model="draft.habits" maxlength="1000" rows="2"></textarea></label>
      <label>禁止事项<textarea v-model="draft.avoid" maxlength="1000" rows="2"></textarea></label>
      <label>自定义提示词<textarea v-model="draft.prompt" maxlength="3000" rows="3"></textarea></label>
      <label>文风样例<textarea
        v-model="draft.samples"
        maxlength="2000"
        rows="3"
        placeholder="粘贴一段你喜欢的文字，模型只学它的语言风格，不照抄内容"
      ></textarea></label>
      <div class="acts">
        <button class="btn primary">保存角色</button>
        <button class="btn" type="button" @click="draft = null">取消</button>
      </div>
    </form>
    <template v-else>
      <div
        v-for="(author, pos) in authors"
        :key="author.name"
        :class="['role-row', { on: author.name === defaultName }]"
        :data-testid="`role-row-${pos}`"
      >
        <label class="role-choice" :title="`将「${author.name}」设为默认角色`">
          <input
            type="radio"
            name="default-author"
            :checked="author.name === defaultName"
            :aria-label="`将「${author.name}」设为默认角色`"
            :data-testid="`role-default-${pos}`"
            @change="setDefault(author.name)"
          />
          <span class="role-copy">
            <b>{{ author.name }}</b>
            <small>{{ author.style || '未填写语言风格' }}</small>
          </span>
        </label>
        <span v-if="author.name === defaultName" class="tag">默认角色</span>
        <div class="role-acts">
          <button class="btn sm" type="button" @click="edit(pos)">编辑</button>
          <button class="btn sm danger" type="button" :disabled="authors.length === 1" @click="remove(pos)">删除</button>
        </div>
      </div>
      <div class="acts"><button class="btn" type="button" @click="edit(-1)">+ 新建角色</button></div>
    </template>
  </section>
</template>
