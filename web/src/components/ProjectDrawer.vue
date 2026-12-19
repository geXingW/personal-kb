<script setup>
/* 项目详情抽屉（v2）：vtabs 三 Tab
   - 项目文档：文档/分享人/分享时间/移出（unshareDocument）
   - 成员：成员表 + UserPicker 添加 + 移除（owner 且非自己）+ 退出项目（非 owner）
   - 设置：名称/描述 a-form 校验保存 + 解散项目（owner，danger confirm）
   内部自行 getProject / listProjectDocuments；变更后 emit changed 通知父级刷新列表 */
import { computed, reactive, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import {
  addProjectMembers,
  dissolveProject,
  getProject,
  leaveProject,
  listProjectDocuments,
  removeProjectMember,
  updateProject
} from '../api/projects'
import { unshareDocument } from '../api/documents'
import { fmtDate, relativeTime } from '../utils/format'
import { confirmDanger } from '../utils/confirm'
import { useAuthStore } from '../stores/auth'
import Icon from './Icon.vue'
import UserPicker from './UserPicker.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  projectId: { type: [String, Number], default: null }
})
const emit = defineEmits(['update:modelValue', 'changed'])

const auth = useAuthStore()
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const loading = ref(false)
const tab = ref('docs')
const project = ref(null)
const docs = ref([])
const docKeyword = ref('')
const removingDocId = ref(null)
const removingUserId = ref(null)
const addingMembers = ref(false)
const picked = ref([])
const formRef = ref(null)
const settingForm = reactive({ name: '', description: '' })
const saving = ref(false)

const isOwner = computed(() => !!project.value?.is_owner)
const members = computed(() => project.value?.members || [])
const filteredDocs = computed(() => {
  const kw = docKeyword.value.trim().toLowerCase()
  if (!kw) return docs.value
  return docs.value.filter(
    (d) =>
      (d.title || '').toLowerCase().includes(kw) || (d.shared_by_name || '').toLowerCase().includes(kw)
  )
})

const settingRules = {
  name: [
    { required: true, message: '请输入项目名称', trigger: 'blur' },
    { min: 1, max: 64, message: '项目名称长度需为 1-64 字', trigger: 'blur' }
  ]
}

watch(
  () => [props.modelValue, props.projectId],
  ([open]) => {
    if (open && props.projectId) {
      tab.value = 'docs'
      loadAll()
    }
  }
)

async function loadAll() {
  loading.value = true
  try {
    const [p, d] = await Promise.all([getProject(props.projectId), listProjectDocuments(props.projectId)])
    project.value = p
    docs.value = d?.items || []
    settingForm.name = p?.name || ''
    settingForm.description = p?.description || ''
    formRef.value?.clearValidate()
  } catch (e) {
    /* 已 toast */
    visible.value = false
  } finally {
    loading.value = false
  }
}

async function reloadProject() {
  try {
    project.value = await getProject(props.projectId)
    settingForm.name = project.value?.name || ''
    settingForm.description = project.value?.description || ''
  } catch (e) {
    /* 已 toast */
  }
}

async function reloadDocs() {
  try {
    const d = await listProjectDocuments(props.projectId)
    docs.value = d?.items || []
  } catch (e) {
    /* 已 toast */
  }
}

/* ---- Tab 1：项目文档 ---- */
async function onRemoveDoc(doc) {
  if (removingDocId.value) return
  const ok = await confirmDanger('移出项目', `确定将《${doc.title}》移出本项目吗？文档本身不会被删除。`)
  if (!ok) return
  removingDocId.value = doc.id
  try {
    await unshareDocument(doc.id, props.projectId)
    message.success(`已将《${doc.title}》移出项目`)
    await reloadDocs()
    emit('changed')
  } catch (e) {
    /* 已 toast */
  } finally {
    removingDocId.value = null
  }
}

/* ---- Tab 2：成员 ---- */
async function onAddMembers() {
  if (!picked.value.length) {
    message.warning('请先搜索并选择要添加的成员')
    return
  }
  if (addingMembers.value) return
  addingMembers.value = true
  try {
    const res = await addProjectMembers(props.projectId, picked.value)
    message.success(`已添加 ${res?.added ?? picked.value.length} 名成员`)
    picked.value = []
    await reloadProject()
    emit('changed')
  } catch (e) {
    /* 已 toast */
  } finally {
    addingMembers.value = false
  }
}

async function onRemoveMember(m) {
  if (removingUserId.value) return
  const ok = await confirmDanger('移除成员', `确定将 ${m.display_name || m.username} 移出项目吗？`)
  if (!ok) return
  removingUserId.value = m.user_id
  try {
    await removeProjectMember(props.projectId, m.user_id)
    message.success(`已移除 ${m.display_name || m.username}`)
    await reloadProject()
    emit('changed')
  } catch (e) {
    /* 已 toast */
  } finally {
    removingUserId.value = null
  }
}

async function onLeave() {
  const ok = await confirmDanger('退出项目', `确定退出「${project.value?.name || ''}」吗？退出后将无法访问项目文档。`)
  if (!ok) return
  try {
    await leaveProject(props.projectId)
    message.success('已退出项目')
    visible.value = false
    emit('changed')
  } catch (e) {
    /* 已 toast */
  }
}

/* ---- Tab 3：设置 ---- */
async function onSaveSetting() {
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  if (saving.value) return
  saving.value = true
  try {
    await updateProject(props.projectId, {
      name: settingForm.name.trim(),
      description: settingForm.description.trim()
    })
    message.success('项目信息已更新')
    await reloadProject()
    emit('changed')
  } catch (e) {
    /* 已 toast */
  } finally {
    saving.value = false
  }
}

async function onDissolve() {
  const ok = await confirmDanger(
    '解散项目',
    `确定解散「${project.value?.name || ''}」吗？项目内的分享引用将一并失效，该操作不可恢复。`
  )
  if (!ok) return
  try {
    await dissolveProject(props.projectId)
    message.success('项目已解散')
    visible.value = false
    emit('changed')
  } catch (e) {
    /* 已 toast */
  }
}

function memberInitial(m) {
  return [...(m.display_name || m.username || '')][0] || '?'
}
const MEMBER_GRADS = ['g2', 'g3', 'g4', 'g5']
function memberGrad(m) {
  const n = String(m.user_id ?? m.username ?? '')
  return MEMBER_GRADS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % MEMBER_GRADS.length]
}
function docSharedAt(d) {
  return d.shared_at ? relativeTime(d.shared_at) : d.updated_at ? fmtDate(d.updated_at) : '—'
}
</script>

<template>
  <a-drawer
    v-model:open="visible"
    placement="right"
    width="min(760px, 94vw)"
    :closable="false"
    :styles="{ body: { padding: 0, display: 'flex', flexDirection: 'column' } }"
    class="proj-detail-drawer"
  >
    <div v-if="project" class="drawer-head">
      <div>
        <h3>{{ project.name }}</h3>
        <div class="muted" style="font-size: 12.5px; margin-top: 6px">
          {{ project.description || '暂无描述' }} · 创建于 {{ fmtDate(project.created_at) }}
        </div>
      </div>
      <button class="icon-btn" title="关闭" @click="visible = false"><Icon name="x" :size="16" /></button>
    </div>

    <div class="drawer-body">
      <a-spin :spinning="loading" style="width: 100%">
        <div class="vtabs">
          <button class="vtab" :class="{ on: tab === 'docs' }" @click="tab = 'docs'">
            项目文档（{{ docs.length }}）
          </button>
          <button class="vtab" :class="{ on: tab === 'members' }" @click="tab = 'members'">
            成员（{{ members.length }}）
          </button>
          <button class="vtab" :class="{ on: tab === 'setting' }" @click="tab = 'setting'">设置</button>
        </div>

        <!-- Tab 1：项目文档 -->
        <div v-show="tab === 'docs'" class="card">
          <div class="toolbar">
            <div class="search-input" style="max-width: 260px">
              <Icon name="search" :size="15" />
              <input v-model="docKeyword" class="input" placeholder="搜索项目内文档" />
            </div>
          </div>
          <div class="tbl-wrap">
            <table class="tbl">
              <thead>
                <tr><th>文档</th><th>分享人</th><th>分享时间</th><th></th></tr>
              </thead>
              <tbody>
                <tr v-for="d in filteredDocs" :key="d.id">
                  <td><div class="doc-title">{{ d.title }}</div></td>
                  <td><span class="muted">{{ d.shared_by_name || d.owner_name || '—' }}</span></td>
                  <td class="muted">{{ docSharedAt(d) }}</td>
                  <td>
                    <div class="cell-actions">
                      <button
                        class="row-btn danger"
                        title="移出项目"
                        :disabled="removingDocId === d.id"
                        @click="onRemoveDoc(d)"
                      >
                        <Icon name="x" :size="14" />
                      </button>
                    </div>
                  </td>
                </tr>
                <tr v-if="!filteredDocs.length">
                  <td colspan="4">
                    <div class="empty" style="padding: 32px 16px">
                      <div class="em-ico" style="width: 52px; height: 52px; border-radius: 14px; margin-bottom: 10px">
                        <Icon name="folder" :size="22" />
                      </div>
                      <h5 style="margin-bottom: 4px">{{ docs.length ? '没有匹配的文档' : '项目内暂无文档' }}</h5>
                      <p style="margin-bottom: 0">{{ docs.length ? '' : '在「我的知识库」中可将文档分享到本项目' }}</p>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- Tab 2：成员 -->
        <div v-show="tab === 'members'">
          <div class="card" style="margin-bottom: 14px">
            <div class="toolbar">
              <div style="flex: 1; min-width: 220px; max-width: 420px">
                <UserPicker v-model="picked" placeholder="输入姓名 / 用户名搜索成员" />
              </div>
              <button class="btn sm primary" :disabled="addingMembers" @click="onAddMembers">
                <Icon name="plus" :size="13" />{{ addingMembers ? '添加中…' : '添加成员' }}
              </button>
            </div>
          </div>
          <div class="card">
            <div class="tbl-wrap">
              <table class="tbl">
                <thead>
                  <tr><th>成员</th><th>岗位</th><th>加入时间</th><th>角色</th><th></th></tr>
                </thead>
                <tbody>
                  <tr v-for="m in members" :key="m.user_id">
                    <td>
                      <div style="display: flex; align-items: center; gap: 9px">
                        <div class="avatar sm" :class="memberGrad(m)">{{ memberInitial(m) }}</div>
                        <b style="font-size: 13px">{{ m.display_name || m.username }}</b>
                        <span class="faint" style="font-size: 11.5px">{{ m.username }}</span>
                      </div>
                    </td>
                    <td class="muted">{{ m.post || '—' }}</td>
                    <td class="muted">{{ fmtDate(m.joined_at) }}</td>
                    <td><span class="badge" :class="m.is_owner ? 'brand' : 'gray'">{{ m.is_owner ? '创建人' : '成员' }}</span></td>
                    <td>
                      <div class="cell-actions">
                        <button
                          v-if="isOwner && !m.is_owner"
                          class="row-btn danger"
                          title="移除成员"
                          :disabled="removingUserId === m.user_id"
                          @click="onRemoveMember(m)"
                        >
                          <Icon name="x" :size="14" />
                        </button>
                        <span v-else class="faint" style="font-size: 11.5px">—</span>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- Tab 3：设置 -->
        <div v-show="tab === 'setting'" class="card">
          <div style="padding: 20px 22px">
            <a-form ref="formRef" layout="vertical" :model="settingForm" :rules="settingRules">
              <a-form-item label="项目名称" name="name">
                <a-input v-model:value="settingForm.name" placeholder="请输入项目名称" :maxlength="64" show-count />
              </a-form-item>
              <a-form-item label="项目描述">
                <a-textarea
                  v-model:value="settingForm.description"
                  placeholder="一句话说明项目目标与范围（可选）"
                  :rows="3"
                  :maxlength="200"
                />
              </a-form-item>
            </a-form>
            <div style="display: flex; align-items: center; gap: 10px; margin-top: 4px">
              <button class="btn primary" :disabled="saving" @click="onSaveSetting">
                {{ saving ? '保存中…' : '保存修改' }}
              </button>
              <button
                v-if="isOwner"
                class="btn danger"
                style="margin-left: auto"
                @click="onDissolve"
              >
                <Icon name="trash" :size="14" />解散项目
              </button>
            </div>
          </div>
        </div>
      </a-spin>
    </div>

    <div v-if="project && !isOwner" class="drawer-foot">
      <button class="btn ghost" style="color: var(--danger)" @click="onLeave">
        <Icon name="logout" :size="14" />退出项目
      </button>
      <div class="spacer"></div>
      <button class="btn" @click="visible = false">关闭</button>
    </div>
  </a-drawer>
</template>
