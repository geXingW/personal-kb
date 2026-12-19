<script setup>
/* 分享弹窗（v2 antdv 实现，逻辑承接 v1 ShareDialog）：仅文档 owner 由调用方打开。
   - 「贡献到团队共享库」switch：切换即生效（contribute/revoke），失败回滚
   - 「分享到项目」checkbox 列表：保存时对差集调 shareDocument/unshareDocument
   - 成功后 emit('updated')，由调用方刷新列表/详情 */
import { computed, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { listProjects } from '../api/projects'
import { contributeDocument, revokeContribution, shareDocument, unshareDocument } from '../api/documents'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  doc: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue', 'updated'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const projects = ref([])
const loading = ref(false)
const selected = ref([]) // 勾选中的项目 id 集合
const publicOn = ref(false) // 贡献到团队共享库
const switching = ref(false)
const saving = ref(false)

watch(
  () => props.modelValue,
  (open) => {
    if (open && props.doc) init()
  }
)

async function init() {
  publicOn.value = !!props.doc.contributed
  selected.value = (props.doc.shared_projects || []).map((p) => p.id)
  loading.value = true
  try {
    const data = await listProjects()
    projects.value = data?.items || []
  } catch (e) {
    /* 已 toast */
    projects.value = []
  } finally {
    loading.value = false
  }
}

/* 共享库开关：切换即生效，失败回滚 */
async function onPublicSwitch(val) {
  const d = props.doc
  if (!d || switching.value) return
  switching.value = true
  try {
    if (val) {
      await contributeDocument(d.id)
      message.success(`已将《${d.title}》贡献到团队共享库，全员可见`)
    } else {
      await revokeContribution(d.id)
      message.info(`已取消《${d.title}》的团队共享`)
    }
    emit('updated')
  } catch (e) {
    /* 已 toast（如 already_contributed / not_contributed） */
    publicOn.value = !val
  } finally {
    switching.value = false
  }
}

/* 项目分享：diff 保存 */
async function save() {
  const d = props.doc
  if (!d || saving.value) return
  const before = new Set((d.shared_projects || []).map((p) => p.id))
  const after = new Set(selected.value)
  const toAdd = [...after].filter((id) => !before.has(id))
  const toRemove = [...before].filter((id) => !after.has(id))
  if (!toAdd.length && !toRemove.length) {
    visible.value = false
    return
  }
  saving.value = true
  let ok = true
  try {
    for (const pid of toAdd) await shareDocument(d.id, pid)
    for (const pid of toRemove) await unshareDocument(d.id, pid)
  } catch (e) {
    /* 已 toast；部分成功以服务端最新状态为准，关闭后由调用方刷新兜底 */
    ok = false
  } finally {
    saving.value = false
  }
  if (ok) message.success(`《${d.title}》的项目分享已更新`)
  emit('updated')
  visible.value = false
}
</script>

<template>
  <a-modal
    v-model:open="visible"
    title="分享文档"
    :width="520"
    :mask-closable="false"
    :closable="!saving"
  >
    <template v-if="doc">
      <div class="share-switch">
        <div style="min-width: 0">
          <div class="share-switch-title">贡献到团队共享库</div>
          <div class="muted" style="font-size: 12px">发布到团队共享库，全员可见、可检索（引用式共享，随时可撤回）</div>
        </div>
        <a-switch v-model:checked="publicOn" :disabled="switching" @change="onPublicSwitch" />
      </div>

      <div class="f-label" style="margin: 16px 0 8px; font-weight: 600; font-size: 13px">分享到项目（仅项目成员可见）</div>
      <a-spin :spinning="loading">
        <div style="min-height: 64px">
          <template v-if="projects.length">
            <a-checkbox-group v-model:value="selected" style="width: 100%">
              <label v-for="p in projects" :key="p.id" class="share-item">
                <a-checkbox :value="p.id">
                  <span style="font-weight: 500">{{ p.name }}</span>
                  <span class="muted" style="font-size: 12px; margin-left: 6px">
                    {{ p.is_owner ? '我创建' : '我加入' }} · {{ p.member_count ?? 0 }} 名成员 · {{ p.doc_count ?? 0 }} 篇文档
                  </span>
                </a-checkbox>
              </label>
            </a-checkbox-group>
          </template>
          <div v-else-if="!loading" class="empty" style="padding: 20px">
            <h5>你还未加入任何项目</h5>
          </div>
        </div>
      </a-spin>
    </template>

    <template #footer>
      <div class="modal-foot" style="padding: 0; border: none">
        <button class="btn" :disabled="saving" @click="visible = false">取消</button>
        <button class="btn primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存' }}</button>
      </div>
    </template>
  </a-modal>
</template>

<style scoped>
.share-switch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  background: var(--fill);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
}
.share-switch-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 2px;
}
.share-item {
  display: flex;
  align-items: center;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  margin-bottom: 8px;
  cursor: pointer;
  transition: all 0.15s;
}
.share-item:hover {
  border-color: var(--p300);
  background: var(--p50);
}
</style>
