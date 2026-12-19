<script setup>
/* 个人中心（#scr-me）：me-grid 双列（≤1100 单列，base.css 已处理）
   - 顶部身份卡（只读：姓名 + 用户名）
   - 成长摘要 hero（getGrowth：等级徽章 / 知识分 / 进度 / 勋章解锁数 / 入口按钮）
   - API 密钥卡（KeyGenModal 新建 + 吊销 confirmDanger）
   - MCP 接入指南卡（3 meta 格 + 10 个 kb_* 工具 chip + 三客户端 vtabs 配置 CodeBlock）
   - 聊天演示卡（静态 3 组气泡） */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { listKeys, revokeKey } from '../api/keys'
import { getGrowth } from '../api/growth'
import { copyText, fmtDate, relativeTime } from '../utils/format'
import { confirmDanger } from '../utils/confirm'
import { useAuthStore } from '../stores/auth'
import Icon from '../components/Icon.vue'
import CodeBlock from '../components/CodeBlock.vue'
import KeyGenModal from '../components/KeyGenModal.vue'

const router = useRouter()
const auth = useAuthStore()

/* ---------- 身份卡（只读） ---------- */
const avatarChar = computed(() => [...(auth.displayName || '')][0] || '用')

/* ---------- 成长摘要（getGrowth） ---------- */
const growth = ref(null)
const growthLoading = ref(true)

onMounted(async () => {
  try {
    growth.value = await getGrowth()
  } catch (e) {
    /* 已 toast */
  } finally {
    growthLoading.value = false
  }
})

const unlockedCount = computed(() => (growth.value?.medals || []).filter((m) => m.unlocked).length)
const medalTotal = computed(() => (growth.value?.medals || []).length)
const recentMedalNames = computed(() => (growth.value?.recent_medals || []).map((m) => m.name).join('、'))

/* 进度：points / next.min_points；满级（next=null）100% */
const progressPct = computed(() => {
  const g = growth.value
  if (!g) return 0
  if (!g.next) return 100
  const target = Number(g.next.min_points) || 1
  return Math.min(100, Math.round((Number(g.points) || 0) / target * 1000) / 10)
})
const pointsText = computed(() => Number(growth.value?.points || 0).toLocaleString('en-US'))
const nextGapText = computed(() => {
  const g = growth.value
  if (!g?.next) return '已达最高等级'
  const gap = Math.max(0, Number(g.next.min_points) - Number(g.points || 0))
  return `距 L${g.next.no} ${g.next.name} 还差 ${gap.toLocaleString('en-US')} 分`
})

/* 规则提示行：取前 3 条拼「行为 +N 分」 */
const rulesHint = computed(() => {
  const rules = growth.value?.rules || []
  return rules
    .slice(0, 3)
    .map((r) => `${r.action} +${r.points} 分`)
    .join(' · ')
})

/* ---------- API 密钥 ---------- */
const keysLoading = ref(true)
const keys = ref([])
const keyModal = ref(false)
const revokingId = ref(null)

async function loadKeys() {
  keysLoading.value = true
  try {
    const res = await listKeys()
    keys.value = res?.items || (Array.isArray(res) ? res : [])
  } catch (e) {
    /* 已 toast */
  } finally {
    keysLoading.value = false
  }
}
onMounted(loadKeys)

async function askRevoke(k) {
  const ok = await confirmDanger('吊销密钥', `确定吊销密钥「${k.name}」吗？使用该密钥的 Agent 将立即失去访问权限。`)
  if (!ok) return
  if (revokingId.value != null) return
  revokingId.value = k.id
  try {
    await revokeKey(k.id)
    message.warning(`密钥「${k.name}」已吊销`)
    loadKeys()
  } catch (e) {
    /* 已 toast */
  } finally {
    revokingId.value = null
  }
}

/* ---------- MCP 接入指南 ---------- */
const MCP_URL = `${location.origin}/mcp`

const MCP_TOOLS = [
  'kb_search',
  'kb_add_document',
  'kb_save_conversation',
  'kb_get_document',
  'kb_list_documents',
  'kb_update_document',
  'kb_delete_document',
  'kb_contribute_document',
  'kb_revoke_contribution',
  'kb_stats'
]

function clientCode() {
  return [
    '{',
    '  "mcpServers": {',
    '    "personal-kb": {',
    '      "type": "http",',
    `      "url": "${MCP_URL}",`,
    '      "headers": {',
    '        "Authorization": "Bearer <你的密钥>"',
    '      }',
    '    }',
    '  }',
    '}'
  ].join('\n')
}

const CLIENTS = [
  { key: 'generic', label: '通用 MCP 客户端', hint: '在支持 MCP 的 AI 客户端里新建 HTTP 类型的 MCP 服务并粘贴以下内容；密钥在上方「API 密钥」中创建。' },
  { key: 'claude', label: 'Claude Desktop', hint: 'Claude Desktop → 设置 → 开发者 → 编辑配置文件（claude_desktop_config.json）。' },
  { key: 'cursor', label: 'Cursor', hint: 'Cursor → 设置 → MCP → 添加新的全局 MCP 服务器（~/.cursor/mcp.json）。' }
]
const activeClient = ref('generic')
const activeConf = computed(() => CLIENTS.find((c) => c.key === activeClient.value) || CLIENTS[0])

const addrCopied = ref(false)
let addrTimer = null

async function copyAddr() {
  const ok = await copyText(MCP_URL)
  if (ok) {
    addrCopied.value = true
    clearTimeout(addrTimer)
    addrTimer = setTimeout(() => (addrCopied.value = false), 1800)
  } else {
    message.error('复制失败，请手动选择文本复制')
  }
}

/* ---------- 聊天演示（静态） ---------- */
const CHAT_DEMO = [
  {
    user: '把当前对话存入我的知识库',
    tool: 'kb_save_conversation',
    args: 'title="GLM-4 对话存档" · tags=["Agent"] · 语义分块 → 14 chunks'
  },
  {
    user: '从知识库里找向量检索的资料',
    tool: 'kb_search',
    args: 'query="向量检索" · scope=all · top_k=5 · 混合召回 RRF 融合 · 236ms'
  },
  {
    user: '把这篇笔记贡献给团队共享',
    tool: 'kb_contribute_document',
    args: 'doc_id=d3 · 引用式发布，撤回即失效'
  }
]
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>个人中心</h3>
        <p>API 密钥与 Agent 接入配置</p>
      </div>
    </div>

    <div class="me-grid">
      <!-- 身份卡：只读，仅姓名与用户名 -->
      <div class="card card-pad span2 identity">
        <div class="avatar id-avatar">{{ avatarChar }}</div>
        <div>
          <b class="id-name">{{ auth.displayName || '—' }}</b>
          <div class="id-no">
            <span class="id-label">用户名</span>
            <span class="mono">{{ auth.user?.username || '—' }}</span>
          </div>
        </div>
      </div>

      <!-- 成长摘要 hero -->
      <div v-if="growthLoading" class="card span2" style="padding: 22px 24px">
        <div class="sk sk-title" style="width: 30%"></div>
        <div class="sk sk-line" style="width: 88%; margin-top: 12px"></div>
        <div class="sk sk-line" style="width: 55%"></div>
      </div>
      <div v-else-if="growth" class="card grow-hero span2">
        <div class="grow-level">
          <div class="grow-lv-badge">
            <b>L{{ growth.level?.no ?? 1 }}</b>
            <span>{{ growth.level?.name || '' }}</span>
          </div>
          <div>
            <div style="font-size: 16px; font-weight: 700">我的成长</div>
            <div class="muted" style="font-size: 12.5px; margin-top: 2px">
              已解锁 <b style="color: var(--p600)">{{ unlockedCount }}</b> / {{ medalTotal }} 枚勋章<template v-if="recentMedalNames"> · 最近：{{ recentMedalNames }}</template>
            </div>
          </div>
        </div>
        <div class="grow-progress">
          <div style="display: flex; justify-content: space-between; font-size: 12.5px">
            <span class="muted">
              当前等级 <b style="color: var(--ink)">L{{ growth.level?.no }} {{ growth.level?.name }}</b>
            </span>
            <b class="mono" style="color: var(--p600)">
              {{ pointsText }}<template v-if="growth.next"> / {{ Number(growth.next.min_points).toLocaleString('en-US') }}</template>
            </b>
          </div>
          <div class="gp-track">
            <div class="gp-fill" :style="{ width: progressPct + '%' }"></div>
          </div>
          <div class="gp-meta">
            <span>{{ nextGapText }} · 知识分 {{ pointsText }}</span>
            <span>{{ rulesHint }}</span>
          </div>
        </div>
        <button class="btn" @click="router.push('/growth')">
          查看我的知识农场<Icon name="chevron-r" :size="13" />
        </button>
      </div>

      <!-- 左列：API 密钥 + 聊天演示 -->
      <div class="me-col">
        <div class="card">
          <div class="card-head">
            <h4>
              <Icon name="key" :size="15" />API 密钥
              <span class="sub">供 Agent / MCP 接入鉴权</span>
            </h4>
            <button class="btn sm primary" @click="keyModal = true">
              <Icon name="plus" :size="13" />新建密钥
            </button>
          </div>
          <div v-if="keysLoading" style="padding: 18px 22px">
            <div v-for="i in 3" :key="i" class="sk sk-line" style="margin: 14px 0"></div>
          </div>
          <div v-else-if="keys.length" class="tbl-wrap" style="padding: 6px 10px 10px">
            <table class="tbl">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>Key 前缀</th>
                  <th>创建时间</th>
                  <th>最近使用</th>
                  <th>状态</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="k in keys" :key="k.id">
                  <td><b style="font-size: 13px">{{ k.name }}</b></td>
                  <td class="mono">{{ k.key_prefix }}…</td>
                  <td class="muted">{{ fmtDate(k.created_at) }}</td>
                  <td class="muted">{{ k.last_used_at ? relativeTime(k.last_used_at) : '—' }}</td>
                  <td>
                    <span v-if="k.revoked_at == null" class="badge green">
                      <Icon name="check" :size="11" />生效中
                    </span>
                    <span v-else class="badge gray">已吊销</span>
                  </td>
                  <td>
                    <div class="cell-actions">
                      <button
                        v-if="k.revoked_at == null"
                        class="row-btn danger"
                        title="吊销"
                        :disabled="revokingId === k.id"
                        @click="askRevoke(k)"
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
          <div v-else class="empty" style="padding: 36px 20px">
            <h5>暂无 API 密钥</h5>
            <p>点击右上角「新建密钥」，为你的 Agent 生成接入凭证</p>
          </div>
        </div>

        <!-- 聊天演示 -->
        <div class="card">
          <div class="card-head">
            <h4>
              <Icon name="bot" :size="15" />对话示例
              <span class="sub">在支持 MCP 的 AI 客户端里即可这样操作你的知识库</span>
            </h4>
          </div>
          <div style="padding: 16px 18px">
            <div class="chat-demo">
              <template v-for="(c, i) in CHAT_DEMO" :key="i">
                <div class="msg-user">{{ c.user }}</div>
                <div class="msg-tool">
                  <div class="t-line1">调用工具 <span class="t-name">{{ c.tool }}</span> ✓</div>
                  <div class="t-args">{{ c.args }}</div>
                </div>
              </template>
            </div>
          </div>
        </div>
      </div>

      <!-- 右列：MCP 接入指南 -->
      <div class="card">
        <div class="card-head">
          <h4>
            <Icon name="zap" :size="15" />MCP 接入指南
            <span class="sub">让 AI Agent 直连你的知识库</span>
          </h4>
        </div>
        <div style="padding: 18px 22px">
          <div class="mcp-meta">
            <div class="meta-cell">
              <span>服务地址</span>
              <div class="addr-row">
                <b class="mono" style="font-size: 12px">{{ MCP_URL }}</b>
                <button class="row-btn" :title="addrCopied ? '已复制' : '复制'" @click="copyAddr">
                  <Icon :name="addrCopied ? 'check' : 'copy'" :size="13" />
                </button>
              </div>
            </div>
            <div class="meta-cell">
              <span>认证方式</span>
              <b class="mono" style="font-size: 12px">Bearer kb_sk_…</b>
              <div class="faint" style="font-size: 11px; margin-top: 3px">密钥在左侧「API 密钥」中创建</div>
            </div>
            <div class="meta-cell">
              <span>可用工具</span>
              <b>{{ MCP_TOOLS.length }} 个（kb_*）</b>
            </div>
          </div>

          <div class="tool-chips">
            <span v-for="t in MCP_TOOLS" :key="t" class="tag chip mono">{{ t }}</span>
          </div>

          <div class="muted" style="font-size: 12px; margin-bottom: 10px">
            Agent 端配置 —— 选择客户端查看对应配置，粘贴后填入你的 API 密钥：
          </div>
          <div class="vtabs" style="margin-bottom: 14px">
            <button
              v-for="c in CLIENTS"
              :key="c.key"
              class="vtab"
              :class="{ on: activeClient === c.key }"
              @click="activeClient = c.key"
            >
              {{ c.label }}
            </button>
          </div>
          <CodeBlock :code="clientCode()" lang="json" />
          <div class="muted" style="font-size: 11.5px; margin-top: 8px">{{ activeConf.hint }}</div>
        </div>
      </div>
    </div>

    <KeyGenModal v-model="keyModal" @created="loadKeys" />
  </section>
</template>

<style scoped>
.me-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  align-items: start;
}
.me-grid .span2 {
  grid-column: 1 / -1;
}
.me-col {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.identity {
  display: flex;
  align-items: center;
  gap: 14px;
}
.id-avatar {
  width: 46px;
  height: 46px;
  font-size: 17px;
}
.id-name {
  display: block;
  font-size: 16px;
  line-height: 1.3;
}
.id-no {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 3px;
  font-size: 13px;
}
.id-no .id-label {
  font-size: 12px;
  color: var(--faint);
}
.mcp-meta {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-bottom: 12px;
}
.mcp-meta .meta-cell {
  border: 1px solid var(--line);
  border-radius: var(--radius);
}
.addr-row {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.addr-row b {
  word-break: break-all;
  min-width: 0;
}
.tool-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 16px;
}
.tool-chips .tag {
  font-size: 11.5px;
}
</style>
