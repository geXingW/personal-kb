/* Markdown 渲染：marked 解析 + DOMPurify 消毒。
   - 代码块替换为 .codeblock 深底容器（base.css 已有样式，语言 class 保留）
   - 导出 renderMarkdown(text) -> sanitized HTML；旧调用方 mdToHtml 为其别名 */
import { marked } from 'marked'
import DOMPurify from 'dompurify'

export function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}

/* 代码块 → <div class="codeblock"><code class="language-x">…</code></div>
   兼容 marked 新旧 renderer 签名：code(token) / code(text, lang) */
marked.use({
  renderer: {
    code(arg, maybeLang) {
      const isToken = arg && typeof arg === 'object'
      const text = isToken ? arg.text : arg
      const lang = isToken ? arg.lang : maybeLang
      const cls = lang ? ' class="language-' + String(lang).replace(/\s+/g, '') + '"' : ''
      return '<div class="codeblock"><code' + cls + '>' + escapeHtml(text == null ? '' : text) + '</code></div>'
    }
  }
})

/** Markdown -> 消毒后的 HTML 字符串 */
export function renderMarkdown(md) {
  const raw = marked.parse(String(md == null ? '' : md))
  return DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } })
}

/* 旧导出名兼容（DocDetailDialog / DocEditorDialog 等 v1 调用方） */
export const mdToHtml = renderMarkdown
