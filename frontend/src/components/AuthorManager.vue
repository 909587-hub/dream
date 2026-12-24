<script setup lang="ts">
import { ref } from 'vue'
import { authors, emptyAuthor, saveAuthors } from '../utils/authors'
import { useUiStore } from '../stores/ui'
import type { Author } from '../types/project'

const ui = useUiStore()
const draft = ref<Author | null>(null)
const index = ref(-1)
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
  const values = [...authors.value]
  values[index.value < 0 ? values.length : index.value] = { ...author }
  persist(values)
}
function remove(position: number): void {
  if (authors.value.length <= 1) return
  if (window.confirm('删除此角色模板？已有项目保留原角色。')) {
    persist(authors.value.filter((_, pos) => pos !== position))
  }
}
</script>

<template>
  <section class="card">
    <h3>创作角色</h3>
    <p class="desc">模板保存在此浏览器。选定后随项目保存，后续修改模板不会改变旧稿。</p>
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
      <div v-for="(author, pos) in authors" :key="author.name" class="acts">
        <b>{{ author.name }}</b><span class="spacer">{{ author.style }}</span>
        <span v-if="pos === 0">默认角色</span>
        <button v-else class="btn sm" @click="persist([author, ...authors.filter(item => item !== author)])">设为默认</button>
        <button class="btn sm" @click="edit(pos)">编辑</button>
        <button class="btn sm danger" :disabled="authors.length === 1" @click="remove(pos)">删除</button>
      </div>
      <div class="acts"><button class="btn" @click="edit(-1)">+ 新建角色</button></div>
    </template>
  </section>
</template>
