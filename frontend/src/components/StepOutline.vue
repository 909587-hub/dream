<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import OutlineSectionEditor from './OutlineSectionEditor.vue'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { Outline, Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'content'] }>()
const projects = useProjectsStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()

/** 深拷贝大纲草稿：props 上的对象是 Vue 响应式代理，structuredClone 无法克隆代理对象 */
function cloneOutline(o: Outline | null): Outline | null {
  return o ? (JSON.parse(JSON.stringify(o)) as Outline) : null
}

const draft = ref<Outline | null>(cloneOutline(props.project.outline))
const saving = ref(false)

watch(
  () => [props.project.id, props.project.outline] as const,
  () => {
    draft.value = cloneOutline(props.project.outline)
  },
)

const totalWords = computed(() =>
  (draft.value?.sections || []).reduce((a, s) => a + (Number(s.wordBudget) || 0), 0),
)

async function generate(): Promise<void> {
  if (job.busyFor(props.project.id)) return
  await runStep('outline')
}

function resetDraft(): void {
  draft.value = cloneOutline(props.project.outline)
  ui.notify('已还原为上次保存的大纲')
}

function addSection(): void {
  if (!draft.value) return
  draft.value.sections.push({
    id: `s${Date.now()}`,
    heading: '新章节',
    summary: '',
    points: [],
    sourceIndexes: [],
    imageHint: '',
    wordBudget: 400,
  })
}

function moveSection(index: number, delta: number): void {
  const list = draft.value?.sections
  if (!list) return
  const j = index + delta
  if (j < 0 || j >= list.length) return
  const a = list[index]
  const b = list[j]
  if (!a || !b) return
  list[index] = b
  list[j] = a
}

function removeSection(index: number): void {
  const list = draft.value?.sections
  if (!list || list.length <= 1) return
  list.splice(index, 1)
}

async function save(next: boolean): Promise<void> {
  if (!draft.value || saving.value) return
  saving.value = true
  try {
    await projects.saveOutline(draft.value)
    draft.value = cloneOutline(props.project.outline)
    ui.notify('大纲已保存')
    if (next) emit('go', 'content')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <aside class="card step-actions" aria-label="大纲操作栏">
    <h3>大纲</h3>
    <p class="desc">
      大纲完全可编辑：改标题、调顺序、增删章节、写配图提示。确认无误后保存，再进入正文生成。
    </p>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.outline }]"
        data-testid="run-outline"
        :disabled="job.busyFor(project.id)"
        @click="generate"
      >
        {{ project.outline ? '重新生成大纲' : '生成大纲' }}
      </button>
      <button v-if="project.outline" class="btn" data-testid="reset-outline" @click="resetDraft">
        放弃修改
      </button>
    </div>
    <div v-if="draft" class="acts">
      <button class="btn" data-testid="add-section" @click="addSection">+ 添加章节</button>
      <button class="btn" data-testid="save-outline" :disabled="saving" @click="save(false)">
        仅保存
      </button>
      <button class="btn primary" data-testid="save-outline-next"
        :disabled="job.busyFor(project.id) || saving" @click="save(true)">
        保存并进入正文 →
      </button>
    </div>
  </aside>

  <div v-if="project.research?.brief?.theme" class="card">
    <h3>创作主线</h3>
    <p>{{ project.research.brief.theme }}</p>
    <p class="desc">{{ project.research.brief.question }} {{ project.research.brief.thesis }}</p>
  </div>
  <template v-if="draft">
    <div class="card">
      <h3>文章信息</h3>
      <label>标题</label>
      <input v-model="draft.title" data-testid="outline-title" />
      <div v-if="draft.titleCandidates?.length" class="title-candidates">
        <span class="desc">标题候选（点击替换）：</span>
        <button
          v-for="(c, i) in draft.titleCandidates"
          :key="i"
          type="button"
          class="btn"
          data-testid="title-candidate"
          :class="{ primary: c === draft.title }"
          @click="draft.title = c"
        >
          {{ c }}
        </button>
      </div>
      <label>导语 / 副标题</label>
      <input v-model="draft.subtitle" />
      <label>结尾提问（可选，正文结尾会留给读者）</label>
      <input
        v-model="draft.endingQuestion"
        data-testid="outline-ending-question"
        placeholder="一个与读者处境相关、能引发评论的具体问题"
      />
      <div class="row">
        <div class="grow">
          <label>核心角度</label>
          <textarea v-model="draft.angle" rows="3"></textarea>
        </div>
        <div class="grow">
          <label>目标读者</label>
          <input v-model="draft.audience" />
        </div>
      </div>
      <div class="row">
        <div>
          <label>目标字数</label>
          <input v-model.number="draft.targetWords" type="number" />
        </div>
      </div>
    </div>

    <div class="card">
      <h3>章节（{{ draft.sections.length }}）</h3>
      <p class="desc">
        点击章节标题右侧的 ✎ 展开编辑。配图提示会直接用于后续检索原图，写得越具体越好。
      </p>
      <OutlineSectionEditor
        v-for="(s, i) in draft.sections"
        :key="s.id"
        :section="s"
        :index="i"
        :total="draft.sections.length"
        @move-up="moveSection(i, -1)"
        @move-down="moveSection(i, 1)"
        @remove="removeSection(i)"
      />
      <div class="acts">
        <span class="spacer"></span>
        <span class="desc" style="margin: 0">合计约 {{ totalWords }} 字</span>
      </div>
    </div>

  </template>
</template>
