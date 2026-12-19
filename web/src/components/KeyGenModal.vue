<script setup>
/* 生成密钥模态（v2，两步）：命名 → 生成后明文 CodeBlock 仅一次展示（复制走 CodeBlock 自带按钮） */
import { computed, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { createKey } from '../api/keys'
import CodeBlock from './CodeBlock.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'created'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const step = ref(1)
const name = ref('')
const generating = ref(false)
const keyData = ref(null)

watch(visible, (open) => {
  if (open) {
    step.value = 1
    name.value = ''
    generating.value = false
    keyData.value = null
  }
})

async function generate() {
  const n = name.value.trim()
  if (!n) {
    message.warning('请输入密钥名称')
    return
  }
  if ([...n].length > 64) {
    message.warning('密钥名称不能超过 64 字')
    return
  }
  if (generating.value) return
  generating.value = true
  try {
    keyData.value = await createKey(n)
    step.value = 2
  } catch (e) {
    /* 已 toast */
  } finally {
    generating.value = false
  }
}

function finish() {
  message.success(`新密钥「${keyData.value?.name || name.value}」已生成，请妥善保存`)
  visible.value = false
  emit('created', keyData.value)
}
</script>

<template>
  <a-modal
    v-model:open="visible"
    title="生成新密钥"
    :width="460"
    :mask-closable="false"
    :keyboard="step !== 2"
    :closable="step !== 2 || !generating"
    :footer="null"
  >
    <!-- 第一步：命名 -->
    <div v-if="step === 1">
      <div class="f-label" style="margin: 0 0 8px; font-size: 13px; font-weight: 600">密钥名称</div>
      <a-input
        v-model:value="name"
        placeholder="例如：Claude Desktop"
        :maxlength="64"
        @press-enter="generate"
      />
      <div class="muted" style="font-size: 12px; margin-top: 8px">
        生成后明文仅显示一次，请立即复制保存到你的 Agent / MCP 客户端
      </div>
      <div style="display: flex; justify-content: flex-end; gap: 10px; margin-top: 18px">
        <button class="btn" @click="visible = false">取消</button>
        <button class="btn primary" :disabled="generating" @click="generate">
          {{ generating ? '生成中…' : '生成密钥' }}
        </button>
      </div>
    </div>

    <!-- 第二步：明文仅一次展示 -->
    <div v-else>
      <a-alert
        type="warning"
        show-icon
        message="该密钥明文仅显示一次，关闭后无法再次查看，请立即复制保存"
        style="margin-bottom: 14px"
      />
      <CodeBlock :code="keyData?.key || ''" lang="text" />
      <div style="display: flex; justify-content: flex-end; margin-top: 18px">
        <button class="btn" @click="finish">我已保存，完成</button>
      </div>
    </div>
  </a-modal>
</template>
