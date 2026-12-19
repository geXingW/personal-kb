/* 格式化与通用小工具 */

export const srcLabel = {
  manual: '手动录入',
  upload: '文件上传',
  agent: 'Agent 写入'
}

export const eventLabel = {
  register: '注册',
  login: '登录',
  doc_create: '新建文档',
  doc_update: '更新文档',
  doc_delete: '删除文档',
  contribute: '贡献到共享库',
  revoke: '撤回贡献',
  key_create: '生成密钥',
  key_revoke: '吊销密钥',
  upload: '上传文件',
  search: '检索',
  project_create: '创建项目',
  project_dissolve: '解散项目',
  member_add: '添加成员',
  member_remove: '移除/退出成员',
  doc_share: '分享到项目',
  doc_unshare: '取消项目分享',
  like: '点赞',
  unlike: '取消点赞'
}

/* v2 标签取色：品牌绿系 + 语义色系循环 */
export const TAG_COLORS = ['#4C8130', '#2563EB', '#7C3AED', '#D97706', '#0891B2', '#DC2626', '#389E0D', '#6B21A8']

export function tagColor(t) {
  return TAG_COLORS[[...String(t)].reduce((a, c) => a + c.charCodeAt(0), 0) % TAG_COLORS.length]
}

/* 来源徽章（v2 由 SourceBadge 的 badge 类承载配色；此表保留给图表/旧调用方按 source 取色） */
export const SRC_META = {
  manual: { c: '#4C8130', bg: '#EBF3E7' },
  upload: { c: '#2563EB', bg: '#EDF4FE' },
  agent: { c: '#7C3AED', bg: '#F4F0FE' }
}

function pad(n) {
  return String(n).padStart(2, '0')
}

/** ISO/时间字符串 -> 'YYYY-MM-DD HH:mm'（本地时区） */
export function fmtTime(iso) {
  if (!iso) return '—'
  const d = new Date(String(iso).replace(' ', 'T'))
  if (isNaN(d.getTime())) return String(iso)
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes())
}

/** ISO/时间字符串 -> 'YYYY-MM-DD'（本地时区） */
export function fmtDate(iso) {
  if (!iso) return '—'
  const d = new Date(String(iso).replace(' ', 'T'))
  if (isNaN(d.getTime())) return String(iso)
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate())
}

/** ISO/时间字符串 -> 相对时间：刚刚 / N 分钟前 / N 小时前 / 昨天 HH:mm / MM-DD HH:mm / YYYY-MM-DD */
export function relativeTime(iso) {
  if (!iso) return '—'
  const d = new Date(String(iso).replace(' ', 'T'))
  if (isNaN(d.getTime())) return String(iso)
  const now = new Date()
  const diff = now.getTime() - d.getTime()
  const hhmm = pad(d.getHours()) + ':' + pad(d.getMinutes())
  if (diff >= 0 && diff < 60 * 1000) return '刚刚'
  if (diff >= 0 && diff < 60 * 60 * 1000) return Math.floor(diff / (60 * 1000)) + ' 分钟前'
  if (d.toDateString() === now.toDateString()) return Math.floor(diff / (60 * 60 * 1000)) + ' 小时前'
  const yest = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1)
  if (d.toDateString() === yest.toDateString()) return '昨天 ' + hhmm
  if (d.getFullYear() === now.getFullYear()) return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + hhmm
  return fmtDate(iso)
}

/** 字节数 -> 人类可读（B / KB / MB，保留一位小数） */
export function fmtSize(bytes) {
  const n = Number(bytes)
  if (!isFinite(n) || n < 0) return '—'
  if (n < 1024) return n + ' B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB'
  return (n / 1024 / 1024).toFixed(1) + ' MB'
}

/** 取正文首段做摘要（与原型 firstPara 一致） */
export function firstPara(content) {
  const c = String(content || '')
  const p = c
    .split(/\n+/)
    .map((s) => s.replace(/^[#>\s\-\*\d.]+/, '').trim())
    .filter((s) => s.length > 8)
  return p[0] || c.slice(0, 60)
}

/* 成对的强调标记（*x* / **x** / _x_ / __x__），首尾标记必须一模一样（反向引用）。
   起始标记必须在行首或空白 / 开括号 / 标点之后，结束标记后面必须是行尾或空白 / 标点 / 汉字
   ——与 Markdown 的判定一致，这样 2 * 3、kb_*、snake_case、单价*数量 这类正文里的 * 和 _
   不会被当成标记删掉。不用后行断言，兼容旧 Safari */
const EMPHASIS_PAIR =
  /(^|[\s(（\[【“"'‘，。：:；;、！!？？])([*_]{1,3})([^*_\s][^*_]*?)\2(?=$|[\s.,;:!?，。；：！？)）\]】”"'’\u4e00-\u9fff])/g

/* 表格分隔行（|---|:---:|、--- | --- 等）：只由 - : | 空格组成，且同时含 - 和 | */
const isTableRule = (t) => /^[-:| ]+$/.test(t) && t.includes('-') && t.includes('|')

/** 卡片摘要净化：把带 Markdown 标记的摘要还原成一行纯文本，只用于展示（不改接口数据）。
 *
 * 接口的 summary 是正文前 120 字的原文，标题 / 加粗 / 列表 / 表格等标记会原样带出来；
 * 它还按字数硬截断，标记可能只剩左半边（如 "**来源"），所以每一步都得容忍不成对的标记。
 * 覆盖：ATX 标题 #、加粗 / 斜体、行内代码与围栏 `、引用 >、有序 / 无序列表符号、
 * 表格竖线与分隔行、分隔线、链接 / 图片语法（只留文字）；最后压缩空白。
 * 不做反斜杠反转义：正则、Windows 路径里的 "\." "\*" 会被误伤，而文档里手写转义极少。
 */
export function stripMd(s) {
  const raws = String(s || '').split(/\r\n?|\n/)
  const hasTable = raws.some((r) => isTableRule(r.trim()))
  const lines = []
  for (const raw of raws) {
    let l = raw.trim()
    if (!l) continue
    // 1) 围栏代码块的围栏行（``` / ~~~）本身没有信息量
    if (/^(`{3,}|~{3,})/.test(l)) continue
    // 2) 行首标记：引用 >、列表符号（- * + 与 1. / 1)）、ATX 标题 #（连同闭合用的尾部 #）。
    //    列表符号后必须跟空白，"-5℃"、"3.5 版本" 这类正文不受影响
    l = l
      .replace(/^(>\s?)+/, '')
      .replace(/^[-*+]\s+/, '')
      .replace(/^\d{1,9}[.)]\s+/, '')
      .replace(/^#{1,6}\s+/, '')
      .replace(/\s+#+$/, '')
    // 3) 表格：竖线换成空格。行首带 | 或一行里有两个以上 | 的是表格行；摘要里另有分隔行时，
    //    只带一个 | 的行也算（两列表格常不写首尾竖线）。"cat x | grep y" 这类正文管道符保留
    const pipes = (l.match(/\|/g) || []).length
    if (/^\|/.test(l) || pipes >= 2 || (pipes === 1 && hasTable)) l = l.replace(/\|/g, ' ')
    // 4) 只剩 - = * _ : | # 空格的行是表格分隔行（|---|:---:|）或分隔线，没有信息量，整行丢弃
    if (/^[-=*_:|#\s]+$/.test(l)) continue
    // 5) 行内：图片 / 链接只留文字（第二条处理被截断、右括号缺失的写法）→ 反引号 → 成对强调
    l = l
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/!?\[([^\]]*)\]\([^\s)]*$/, '$1')
      .replace(/`+/g, '')
      .replace(EMPHASIS_PAIR, '$1$3')
      .replace(/\*\*/g, '') // 嵌套、紧贴后文或被截断而落单的 ** 一律去掉（正文里几乎不会正当出现）
      .replace(/\s+/g, ' ')
      .trim()
    if (l) lines.push(l)
  }
  // 行与行用「；」衔接；上一行已以句读 / 冒号收尾时不再叠加（英文句号后补一个空格）
  return lines
    .join('；')
    .replace(/([.!?])；/g, '$1 ')
    .replace(/([。！？；：:])；/g, '$1')
}

/** 复制文本：clipboard API 优先，execCommand 兜底；返回是否成功 */
export async function copyText(text) {
  const s = String(text == null ? '' : text)
  const fallback = () => {
    try {
      const ta = document.createElement('textarea')
      ta.value = s
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(ta)
      return ok
    } catch {
      return false
    }
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(s)
      return true
    } catch {
      return fallback()
    }
  }
  return fallback()
}
