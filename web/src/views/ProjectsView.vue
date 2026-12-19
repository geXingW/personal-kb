<script setup>
/* 项目协作（#scr-projects）：项目卡网格
   - 卡片：名称 + 归属徽章 + 描述 2 行 + 文档/成员/本周新增 + 成员头像堆叠 + 相对更新时间
   - 列表接口无成员明细 → 首屏渲染后按并发上限 3 逐卡 getProject 惰性拉 members 渲染头像；失败降级占位
   - 点击卡片 → ProjectDrawer（三 Tab 文档/成员/设置，@changed 后刷新列表与该卡成员） */
import { reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import { createProject, getProject, listProjects } from '../api/projects'
import { relativeTime } from '../utils/format'
import Icon from '../components/Icon.vue'
import EmptyState from '../components/EmptyState.vue'
import ProjectDrawer from '../components/ProjectDrawer.vue'

const projects = ref([])
const loading = ref(false)
const loaded = ref(false)

const membersMap = reactive({}) // project_id -> members 数组（惰性拉取缓存）

async function load() {
  loading.value = true
  try {
    const data = await listProjects()
    projects.value = data?.items || data || []
    loaded.value = true
    queueMemberFetch()
  } catch (e) {
    /* 已 toast */
    loaded.value = true
  } finally {
    loading.value = false
  }
}

/* ---------- 惰性拉成员（并发上限 3 的简单队列） ---------- */
const MEMBER_GRADS = ['g2', 'g3', 'g4', 'g5']

function memberInitial(m) {
  return [...(m.display_name || m.username || '')][0] || '?'
}
function memberGrad(m) {
  const n = String(m.user_id ?? m.username ?? m.display_name ?? '')
  return MEMBER_GRADS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % MEMBER_GRADS.length]
}

let fetching = false
const memberQueue = []

function queueMemberFetch(onlyId = null) {
  if (onlyId != null) {
    delete membersMap[onlyId]
    memberQueue.push(onlyId)
  } else {
    projects.value.forEach((p) => {
      if (!(p.id in membersMap)) memberQueue.push(p.id)
    })
  }
  pumpMemberQueue()
}

async function pumpMemberQueue() {
  if (fetching) return
  fetching = true
  try {
    while (memberQueue.length) {
      const id = memberQueue.shift()
      if (id in membersMap) continue
      try {
        const detail = await getProject(id)
        membersMap[id] = (detail?.members || []).slice(0, 5)
      } catch (e) {
        /* 已 toast；标记为空数组走占位降级 */
        membersMap[id] = null
      }
    }
  } finally {
    fetching = false
  }
}

/* 头像堆叠：已拉到 → 前 5 个真实头像；未拉到/失败 → member_count 个占位（最多 5）+ N+ */
function stackOf(p) {
  const loadedMembers = membersMap[p.id]
  if (loadedMembers) {
    return { list: loadedMembers, grads: true, more: Math.max(0, (p.member_count ?? 0) - loadedMembers.length) }
  }
  const n = Math.min(5, Number(p.member_count ?? 0) || 0)
  return { list: Array.from({ length: n }, (_, i) => i), grads: false, more: Math.max(0, (p.member_count ?? 0) - n) }
}

/* ---------- 新建项目 ---------- */
const createVisible = ref(false)
const createSaving = ref(false)
const createFormRef = ref(null)
const createForm = ref({ name: '', description: '' })
const createRules = {
  name: [
    { required: true, message: '请输入项目名称', trigger: 'blur' },
    { min: 1, max: 64, message: '项目名称长度需为 1-64 字', trigger: 'blur' }
  ]
}

function openCreate() {
  createForm.value = { name: '', description: '' }
  createVisible.value = true
  createFormRef.value?.clearValidate()
}

async function submitCreate() {
  try {
    await createFormRef.value.validate()
  } catch {
    return
  }
  if (createSaving.value) return
  createSaving.value = true
  try {
    const p = await createProject({
      name: createForm.value.name.trim(),
      description: createForm.value.description.trim() || undefined
    })
    message.success(`项目「${p.name}」已创建`)
    createVisible.value = false
    load()
  } catch (e) {
    /* 已 toast */
  } finally {
    createSaving.value = false
  }
}

/* ---------- 项目详情抽屉 ---------- */
const drawerVisible = ref(false)
const drawerId = ref(null)

function openProject(p) {
  drawerId.value = p.id
  drawerVisible.value = true
}

/* 抽屉内增删成员 / 改信息 / 解散 → 刷新列表，并重拉该项目的成员头像 */
function onDrawerChanged() {
  if (drawerId.value != null) queueMemberFetch(drawerId.value)
  load()
}

load()
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>项目协作</h3>
        <p>按项目归集文档 · 成员间定向共享</p>
      </div>
      <div class="head-actions">
        <button class="btn primary" @click="openCreate"><Icon name="plus" :size="14" />新建项目</button>
      </div>
    </div>

    <!-- 骨架 -->
    <div v-if="loading && !projects.length" class="grid-projects">
      <div v-for="i in 3" :key="i" class="card proj-card sk-card">
        <div class="sk sk-title" style="width: 45%"></div>
        <div class="sk sk-line"></div>
        <div class="sk sk-line" style="width: 68%"></div>
        <div class="sk sk-line" style="width: 52%; margin-top: auto"></div>
      </div>
    </div>

    <!-- 项目网格 -->
    <div v-else-if="projects.length" class="grid-projects">
      <div
        v-for="p in projects"
        :key="p.id"
        class="card hoverable proj-card"
        @click="openProject(p)"
      >
        <div class="pr-head">
          <h5>{{ p.name }}</h5>
          <span class="badge" :class="p.is_owner ? 'brand' : 'blue'">{{ p.is_owner ? '我创建' : '成员' }}</span>
        </div>
        <div class="pr-desc">{{ p.description || '暂无描述' }}</div>
        <div class="pr-stats">
          <div class="pr-stat"><b>{{ p.doc_count ?? 0 }}</b><span>文档</span></div>
          <div class="pr-stat"><b>{{ p.member_count ?? 0 }}</b><span>成员</span></div>
          <div class="pr-stat"><b>{{ p.week_new ?? 0 }}</b><span>本周新增</span></div>
        </div>
        <div class="pr-foot">
          <div class="members-stack">
            <template v-for="(m, i) in stackOf(p).list" :key="p.id + '-' + i">
              <div v-if="stackOf(p).grads" class="avatar xs" :class="memberGrad(m)">{{ memberInitial(m) }}</div>
              <div v-else class="avatar xs members-ph">·</div>
            </template>
            <div v-if="stackOf(p).more > 0" class="more">{{ stackOf(p).more }}+</div>
          </div>
          <span class="faint" style="font-size: 11.5px">更新于 {{ relativeTime(p.updated_at || p.created_at) }}</span>
        </div>
      </div>
    </div>

    <!-- 空态 -->
    <div v-else-if="loaded" class="card">
      <EmptyState
        icon="folder"
        title="暂无项目"
        desc="新建一个项目试试，和成员定向共享文档"
        action-text="新建项目"
        @action="openCreate"
      />
    </div>

    <!-- 新建项目 -->
    <a-modal
      v-model:open="createVisible"
      title="新建项目"
      :width="480"
      :mask-closable="false"
      :footer="null"
    >
      <a-form ref="createFormRef" layout="vertical" :model="createForm" :rules="createRules">
        <a-form-item label="项目名称" name="name">
          <a-input v-model:value="createForm.name" placeholder="例如：发布流程改造" :maxlength="64" show-count @press-enter="submitCreate" />
        </a-form-item>
        <a-form-item label="项目描述（选填）">
          <a-textarea
            v-model:value="createForm.description"
            placeholder="一句话说明项目目标与范围"
            :rows="3"
            :maxlength="500"
            show-count
          />
        </a-form-item>
      </a-form>
      <div class="modal-foot" style="padding: 0; border: none">
        <button class="btn" :disabled="createSaving" @click="createVisible = false">取消</button>
        <button class="btn primary" :disabled="createSaving" @click="submitCreate">
          {{ createSaving ? '创建中…' : '创建' }}
        </button>
      </div>
    </a-modal>

    <ProjectDrawer v-model="drawerVisible" :project-id="drawerId" @changed="onDrawerChanged" />
  </section>
</template>

<style scoped>
.sk-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 200px;
}
.members-ph {
  background: var(--fill);
  color: var(--faint);
}
</style>
