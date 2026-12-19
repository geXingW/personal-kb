<script setup>
/* 登录页（原型 #scr-login）：左品牌绿渐变区 + 右登录卡。
   钉钉跳转/回调逻辑自 v1 原样移植：sessionStorage state 防 CSRF + route.query.authCode 换 token。
   演示 pane 优先（默认标签），可在一组演示身份间切换后一键进入。 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { demoLogin, getDemoAccounts, getDingtalkConfig, dingtalkLogin } from '../api/auth'
import { useAuthStore } from '../stores/auth'
import Icon from '../components/Icon.vue'
import logoUrl from '../assets/kb-logo.png'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const demoLoading = ref(false)
const activeTab = ref('demo') // demo | ding；默认落在演示 pane，钉钉未启用时仅展示演示 pane

// ---- 演示身份选择（登录前只出现演示账号的姓名与岗位，不含头像 / 身份卡）----
const demoAccounts = ref([]) // [{username, display_name, post, role}]；为空时不渲染胶囊
const selectedDemo = ref('') // 选中的 username；为空则不带 username 登录 → 服务端默认账号

async function loadDemoAccounts() {
  try {
    const data = await getDemoAccounts()
    const list = Array.isArray(data?.accounts) ? data.accounts.filter((a) => a && a.username) : []
    demoAccounts.value = list
    // 默认选中接口给的 default；它不可用（未预置 / 已禁用）时退到第一个可用账号
    const preferred = list.some((a) => a.username === data?.default) ? data.default : list[0]?.username
    selectedDemo.value = preferred || ''
  } catch {
    /* 名册拉取失败：不展示胶囊，selectedDemo 保持空 → 按默认账号登录（即原有行为） */
  }
}

// ---- 钉钉扫码登录（未配置时后端返回 enabled=false，入口直接隐藏）----
const DINGTALK_STATE_KEY = 'kb_dingtalk_state'
const dingtalkEnabled = ref(false)
const dingtalkClientId = ref('')
const dingtalkLoading = ref(false)

const dingPaneOn = computed(() => dingtalkEnabled.value && activeTab.value === 'ding')
const demoPaneOn = computed(() => !dingtalkEnabled.value || activeTab.value === 'demo')

function randomState() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID()
  const bytes = new Uint8Array(16)
  window.crypto?.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/* 真实跳转语义附在扫码区：点击二维码区域即发起钉钉 OAuth */
function goDingtalk() {
  if (dingtalkLoading.value) return
  // state 存 sessionStorage：回调时校验，防串号/CSRF（authCode 本身一次性）
  const state = randomState()
  sessionStorage.setItem(DINGTALK_STATE_KEY, state)
  const redirectUri = encodeURIComponent(`${window.location.origin}/login`)
  window.location.href =
    `https://login.dingtalk.com/oauth2/auth?redirect_uri=${redirectUri}` +
    `&client_id=${dingtalkClientId.value}&response_type=code&scope=openid` +
    `&state=${state}&prompt=consent`
}

async function handleDingtalkCallback() {
  const authCode = route.query.authCode
  if (!authCode) return
  const saved = sessionStorage.getItem(DINGTALK_STATE_KEY)
  sessionStorage.removeItem(DINGTALK_STATE_KEY)
  if (!saved || route.query.state !== saved) {
    router.replace({ query: {} })
    message.error('登录状态校验失败，请重新扫码')
    return
  }
  dingtalkLoading.value = true
  try {
    const data = await dingtalkLogin(String(authCode))
    auth.setAuth(data.token, data.user)
    message.success(`欢迎回来，${auth.displayName}`)
    router.push('/search')
  } catch (e) {
    /* 错误已由拦截器统一 toast；清掉 query 让用户可重试或改用演示账号 */
    router.replace({ query: {} })
  } finally {
    dingtalkLoading.value = false
  }
}

onMounted(async () => {
  // 从钉钉授权页回跳时回到钉钉 pane：默认标签已是演示账号，不切回去的话
  // 授权失败后用户看不到入口，得手动切标签才能重试
  if (route.query.authCode) activeTab.value = 'ding'
  loadDemoAccounts() // 与钉钉配置并行，不阻塞回调处理
  try {
    const cfg = await getDingtalkConfig()
    dingtalkEnabled.value = !!cfg.enabled
    dingtalkClientId.value = cfg.client_id || ''
  } catch {
    /* 拉取失败不展示入口，不影响演示账号登录 */
  }
  handleDingtalkCallback()
})

async function handleDemoLogin() {
  if (demoLoading.value) return
  demoLoading.value = true
  try {
    const data = await demoLogin(selectedDemo.value) // 未选中（名册未就绪 / 失败）→ 不带 username，走默认账号
    auth.setAuth(data.token, data.user)
    message.success(`欢迎回来，${auth.displayName}`)
    router.push('/search')
  } catch (e) {
    /* 错误已由拦截器统一 toast（如演示账号未初始化） */
  } finally {
    demoLoading.value = false
  }
}
</script>

<template>
  <div class="login-split">
    <!-- 左：品牌区（≤960px 由 base.css 隐藏） -->
    <div class="login-brand">
      <div class="lb-inner">
        <div class="lb-logo">
          <div class="logo-plate lg"><img :src="logoUrl" alt="PersonalKB" /></div>
          <div class="lb-name">PersonalKB<span>个人知识库</span></div>
        </div>
        <div class="lb-slogan">让沉淀的知识<br />真正被用起来</div>
        <p class="lb-sub">文档、经验、对话，一处沉淀；智能检索 + AI 问答，随取随用。属于你和团队的第二大脑。</p>
        <div class="lb-feats">
          <div class="lb-feat"><Icon name="search" :size="15" />混合语义检索</div>
          <div class="lb-feat"><Icon name="users" :size="15" />团队共享协作</div>
          <div class="lb-feat"><Icon name="zap" :size="15" />MCP · AI 直连</div>
        </div>
      </div>
      <svg class="lb-waves" viewBox="0 0 900 120" fill="none" preserveAspectRatio="none">
        <g stroke="rgba(255,255,255,.5)" stroke-width="2" stroke-linecap="round">
          <line x1="20" y1="70" x2="20" y2="118" /><line x1="60" y1="45" x2="60" y2="118" /><line x1="100" y1="80" x2="100" y2="118" />
          <line x1="140" y1="30" x2="140" y2="118" /><line x1="180" y1="60" x2="180" y2="118" /><line x1="220" y1="50" x2="220" y2="118" />
          <line x1="260" y1="85" x2="260" y2="118" /><line x1="300" y1="35" x2="300" y2="118" /><line x1="340" y1="65" x2="340" y2="118" />
          <line x1="380" y1="25" x2="380" y2="118" /><line x1="420" y1="70" x2="420" y2="118" /><line x1="460" y1="45" x2="460" y2="118" />
          <line x1="500" y1="75" x2="500" y2="118" /><line x1="540" y1="30" x2="540" y2="118" /><line x1="580" y1="60" x2="580" y2="118" />
          <line x1="620" y1="40" x2="620" y2="118" /><line x1="660" y1="80" x2="660" y2="118" /><line x1="700" y1="35" x2="700" y2="118" />
          <line x1="740" y1="65" x2="740" y2="118" /><line x1="780" y1="50" x2="780" y2="118" /><line x1="820" y1="75" x2="820" y2="118" /><line x1="860" y1="45" x2="860" y2="118" />
        </g>
      </svg>
    </div>

    <!-- 右：登录卡 -->
    <div class="login-panel">
      <div class="login-card">
        <div class="lc-head">
          <h1>欢迎使用 PersonalKB</h1>
          <div class="sub">选择一种方式登录，开始你的知识管理</div>
        </div>

        <div v-if="dingtalkEnabled" class="lc-tabs">
          <button class="lc-tab" :class="{ on: activeTab === 'demo' }" @click="activeTab = 'demo'">演示账号</button>
          <button class="lc-tab" :class="{ on: activeTab === 'ding' }" @click="activeTab = 'ding'">钉钉扫码</button>
        </div>

        <!-- 演示 pane：登录前只出现演示账号的姓名与岗位（演示身份选择器是用户同意的例外，范围仅限于此，
             没有头像 / 身份卡）。胶囊数据来自 GET /auth/demo/accounts，失败则不渲染、按默认账号登录 -->
        <div class="lc-pane" :class="{ on: demoPaneOn }">
          <div class="lc-demo">
            <p>演示模式已预置示例文档与检索数据，无需注册即可体验全部功能</p>
            <div v-if="demoAccounts.length" class="lc-pick">
              <div class="lc-pick-label">{{ demoAccounts.length > 1 ? '选择演示身份' : '演示身份' }}</div>
              <div class="lc-pills" role="radiogroup" aria-label="选择演示身份">
                <button
                  v-for="a in demoAccounts"
                  :key="a.username"
                  type="button"
                  class="lc-pill"
                  :class="{ on: a.username === selectedDemo }"
                  role="radio"
                  :aria-checked="a.username === selectedDemo"
                  :title="a.post ? `${a.display_name} · ${a.post}` : a.display_name"
                  :disabled="demoLoading"
                  @click="selectedDemo = a.username"
                >
                  <span class="lc-pill-name">{{ a.display_name || a.username }}</span>
                  <span v-if="a.post" class="lc-pill-post">· {{ a.post }}</span>
                </button>
              </div>
            </div>
          </div>
          <button class="btn primary lg block" :disabled="demoLoading" @click="handleDemoLogin">
            {{ demoLoading ? '正在进入演示…' : '一键进入演示' }}
          </button>
        </div>

        <!-- 钉钉 pane：点击二维码区域发起真实 OAuth 跳转（授权页由钉钉展示真实二维码） -->
        <div v-if="dingtalkEnabled" class="lc-pane" :class="{ on: dingPaneOn }">
          <div class="lc-qr qr-click" :title="dingtalkLoading ? '登录确认中…' : '点击扫码区发起钉钉授权'" @click="goDingtalk">
            <div class="qr-frame" :class="{ busy: dingtalkLoading }">
              <svg viewBox="0 0 29 29" shape-rendering="crispEdges" fill="#1B221C">
                <rect x="0" y="0" width="7" height="7" /><rect x="1" y="1" width="5" height="5" fill="#fff" /><rect x="2" y="2" width="3" height="3" />
                <rect x="22" y="0" width="7" height="7" /><rect x="23" y="1" width="5" height="5" fill="#fff" /><rect x="24" y="2" width="3" height="3" />
                <rect x="0" y="22" width="7" height="7" /><rect x="1" y="23" width="5" height="5" fill="#fff" /><rect x="2" y="24" width="3" height="3" />
                <rect x="9" y="0" width="1" height="1" /><rect x="12" y="1" width="2" height="1" /><rect x="16" y="0" width="1" height="2" />
                <rect x="10" y="2" width="1" height="2" /><rect x="13" y="3" width="1" height="1" /><rect x="17" y="3" width="2" height="1" />
                <rect x="9" y="5" width="2" height="1" /><rect x="14" y="5" width="1" height="2" /><rect x="18" y="6" width="1" height="1" />
                <rect x="0" y="9" width="2" height="1" /><rect x="3" y="10" width="1" height="2" /><rect x="5" y="9" width="1" height="1" />
                <rect x="7" y="11" width="2" height="1" /><rect x="10" y="9" width="1" height="3" /><rect x="12" y="10" width="2" height="2" />
                <rect x="15" y="9" width="1" height="1" /><rect x="17" y="10" width="2" height="2" /><rect x="20" y="9" width="1" height="1" />
                <rect x="23" y="10" width="2" height="1" /><rect x="26" y="9" width="1" height="2" /><rect x="28" y="10" width="1" height="1" />
                <rect x="1" y="13" width="1" height="2" /><rect x="4" y="14" width="2" height="1" /><rect x="7" y="13" width="1" height="1" />
                <rect x="9" y="14" width="1" height="2" /><rect x="11" y="13" width="2" height="1" /><rect x="14" y="14" width="1" height="1" />
                <rect x="16" y="13" width="1" height="2" /><rect x="19" y="14" width="2" height="1" /><rect x="22" y="13" width="1" height="1" />
                <rect x="25" y="14" width="2" height="1" /><rect x="0" y="16" width="1" height="1" /><rect x="3" y="17" width="1" height="1" />
                <rect x="6" y="16" width="2" height="1" /><rect x="10" y="17" width="1" height="1" /><rect x="13" y="16" width="1" height="2" />
                <rect x="15" y="17" width="2" height="1" /><rect x="18" y="16" width="1" height="1" /><rect x="21" y="17" width="1" height="1" />
                <rect x="24" y="16" width="2" height="1" /><rect x="27" y="17" width="1" height="1" />
                <rect x="9" y="20" width="1" height="1" /><rect x="11" y="21" width="2" height="1" /><rect x="15" y="20" width="1" height="1" />
                <rect x="17" y="21" width="1" height="2" /><rect x="20" y="20" width="2" height="1" /><rect x="24" y="21" width="1" height="1" />
                <rect x="9" y="24" width="2" height="1" /><rect x="12" y="25" width="1" height="2" /><rect x="14" y="24" width="1" height="1" />
                <rect x="16" y="25" width="2" height="1" /><rect x="19" y="24" width="1" height="1" /><rect x="22" y="25" width="1" height="1" />
                <rect x="25" y="24" width="1" height="2" /><rect x="27" y="26" width="1" height="1" />
              </svg>
            </div>
            <div class="qr-info">
              <h4>钉钉扫码登录</h4>
              <p>点击此区域打开钉钉授权页 → 手机钉钉扫码<br />确认后自动登录，首次扫码自动创建账号</p>
              <span v-if="dingtalkLoading" class="qr-brand"><Icon name="clock" :size="12" />扫码确认中，请稍候…</span>
              <span v-else class="qr-brand"><Icon name="check" :size="12" />企业内部应用 · 点击二维码开始</span>
            </div>
          </div>
        </div>

        <div class="login-foot">PersonalKB · 个人与团队知识库</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 扫码区整体可点击发起授权 */
.qr-click {
  cursor: pointer;
  transition: border-color 0.16s, box-shadow 0.16s;
}
.qr-click:hover {
  border-color: var(--p400);
  box-shadow: var(--shadow-2);
}
.qr-frame.busy {
  opacity: 0.55;
}

/* 演示身份胶囊（单选）：选中态只换配色、不改字重，切换时胶囊宽度不变，不会引起跳动 */
.lc-pick {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px dashed var(--line-strong);
}
.lc-pick-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
  margin-bottom: 8px;
}
/* 等宽网格：放得下几列排几列（登录卡宽度下为 2 列），窄到一列 140px 都放不下时自动退为单列，不会溢出 */
.lc-pills {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 8px;
}
.lc-pill {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  gap: 5px; /* 「姓名」与「· 岗位」之间留白 */
  min-width: 0;
  padding: 5px 12px;
  border-radius: 99px;
  border: 1px solid var(--line-strong);
  background: var(--card);
  font-size: 12.5px;
  color: var(--ink-2);
  white-space: nowrap;
  transition: border-color 0.16s, background 0.16s, color 0.16s;
}
.lc-pill:hover {
  border-color: var(--p400);
  color: var(--p600);
}
.lc-pill.on,
.lc-pill.on:hover {
  background: var(--p100);
  border-color: var(--p300);
  color: var(--p700);
}
.lc-pill:disabled {
  cursor: not-allowed;
}
.lc-pill-name {
  flex-shrink: 0;
}
/* 岗位最长 64 字：放不下时在胶囊内省略，不撑破登录卡。未选中态用 muted（faint 在胶囊里偏淡，不利于挑身份） */
.lc-pill-post {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--muted);
}
.lc-pill.on .lc-pill-post {
  color: var(--p600);
}
</style>
