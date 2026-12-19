<script setup>
/* 登录页（原型 #scr-login）：左品牌绿渐变区 + 右登录卡。
   演示 pane 可在一组演示身份间切换后一键进入。 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { demoLogin, getDemoAccounts } from '../api/auth'
import { useAuthStore } from '../stores/auth'
import Icon from '../components/Icon.vue'
import logoUrl from '../assets/kb-logo.png'

const router = useRouter()
const auth = useAuthStore()

const demoLoading = ref(false)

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

onMounted(loadDemoAccounts)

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
          <div class="sub">选择一个演示身份，开始你的知识管理</div>
        </div>

        <!-- 演示 pane：登录前只出现演示账号的姓名与岗位（演示身份选择器是用户同意的例外，范围仅限于此，
             没有头像 / 身份卡）。胶囊数据来自 GET /auth/demo/accounts，失败则不渲染、按默认账号登录 -->
        <div class="lc-pane on">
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

        <div class="login-foot">PersonalKB · 个人与团队知识库</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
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
