/* SVG 图表（自设计原型移植并做参数化；v2 换绿色主题）
   - 网格/坐标/中心文案使用 tokens.css 的 CSS 变量（SVG 属性支持 fill/stroke="var(--x)"）
   - series 未传 color 时按 CHART_SERIES 循环取色（品牌绿 + 语义色） */

/** v2 默认系列色（CSS 变量，随主题） */
export const CHART_SERIES = ['var(--p500)', 'var(--info)', 'var(--warn)', 'var(--purple)']

function seriesColor(s, i) {
  return (s && s.color) || CHART_SERIES[i % CHART_SERIES.length]
}

/* 渐变 id 唯一化：同页多图避免 <defs> id 冲突 */
let gradSeq = 0

/**
 * 折线图。series=[{name,color?,data:[number]}]，labels=[string]
 * 首条系列下方叠加 p400→透明 渐变面积。返回 <svg class="chart-svg"> 字符串。
 */
export function lineChartSVG(series, labels) {
  const W = 680
  const H = 232
  const L = 40
  const R = 12
  const T = 12
  const B = 28
  const iw = W - L - R
  const ih = H - T - B
  const n = (labels || []).length
  if (!n || n < 2) return ''
  const max = Math.max(1, ...series.flatMap((s) => s.data || []))
  const step = max > 200 ? 50 : max > 80 ? 20 : max > 30 ? 10 : 5
  const ym = Math.max(step, Math.ceil(max / step) * step)
  const X = (i) => L + (iw * i) / (n - 1)
  const Y = (v) => T + ih * (1 - v / ym)
  let g = ''
  for (let k = 0; k <= 3; k++) {
    const y = T + (ih * k) / 3
    const val = Math.round(ym * (1 - k / 3))
    g +=
      '<line x1="' + L + '" y1="' + y + '" x2="' + (W - R) + '" y2="' + y + '" stroke="var(--chart-grid)"/>' +
      '<text x="' + (L - 6) + '" y="' + (y + 4) + '" text-anchor="end" font-size="10" fill="var(--faint)">' + val + '</text>'
  }
  const ticks = [...new Set([0, Math.round((n - 1) * 0.25), Math.round((n - 1) * 0.5), Math.round((n - 1) * 0.75), n - 1])]
  ticks.forEach((i) => {
    g += '<text x="' + X(i) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="var(--faint)">' + labels[i] + '</text>'
  })
  /* 渐变面积：仅铺在第一条系列下，避免多系列叠脏 */
  const gid = 'pkGrad' + ++gradSeq
  let area = ''
  const first = series[0]
  if (first && (first.data || []).length) {
    const pts = first.data || []
    const base = (T + ih).toFixed(1)
    let d = 'M ' + X(0).toFixed(1) + ' ' + Y(pts[0]).toFixed(1)
    for (let i = 1; i < pts.length; i++) d += ' L ' + X(i).toFixed(1) + ' ' + Y(pts[i]).toFixed(1)
    d += ' L ' + X(pts.length - 1).toFixed(1) + ' ' + base + ' L ' + X(0).toFixed(1) + ' ' + base + ' Z'
    area =
      '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="var(--p400)" stop-opacity=".22"/>' +
      '<stop offset="100%" stop-color="var(--p400)" stop-opacity="0"/>' +
      '</linearGradient></defs>' +
      '<path d="' + d + '" fill="url(#' + gid + ')" stroke="none"/>'
  }
  const lines = series
    .map((s, i) => {
      const c = seriesColor(s, i)
      const pts = (s.data || []).map((v, j) => X(j).toFixed(1) + ',' + Y(v).toFixed(1)).join(' ')
      const dots = (s.data || [])
        .map((v, j) => '<circle cx="' + X(j).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="1.8" fill="' + c + '"/>')
        .join('')
      return (
        '<polyline points="' + pts + '" fill="none" stroke="' + c + '" stroke-width="2" stroke-linejoin="round"/>' + dots
      )
    })
    .join('')
  return '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '">' + g + area + lines + '</svg>'
}

/** 折线图图例：series=[{name,color?}]，返回 .legend 内部 HTML */
export function legendHtml(series) {
  return series
    .map((s, i) => '<span class="lg"><i style="background:' + seriesColor(s, i) + '"></i>' + s.name + '</span>')
    .join('')
}

/**
 * 环形图。parts=[{name,val,color?}]（val 为数量，自动归一化），center={num,label}
 * 返回 <svg class="donut-svg"> 字符串。
 */
export function donutSVG(parts, center) {
  const total = parts.reduce((a, p) => a + (p.val || 0), 0)
  const r = 62
  const cx = 80
  const cy = 80
  const sw = 20
  const C = 2 * Math.PI * r
  let acc = 0
  const segs = parts
    .map((p, i) => {
      const len = total > 0 ? (C * (p.val || 0)) / total : 0
      const gap = 3
      const s =
        '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="' + seriesColor(p, i) +
        '" stroke-width="' + sw + '" stroke-dasharray="' + Math.max(0, len - gap) + ' ' + C +
        '" stroke-dashoffset="' + -acc + '" transform="rotate(-90 ' + cx + ' ' + cy + ')"/>'
      acc += len
      return s
    })
    .join('')
  const num = center && center.num != null ? center.num : ''
  const label = center && center.label != null ? center.label : ''
  return (
    '<svg class="donut-svg" viewBox="0 0 160 160">' + segs +
    '<text x="80" y="76" text-anchor="middle" font-size="24" font-weight="700" fill="var(--ink)">' + num + '</text>' +
    '<text x="80" y="97" text-anchor="middle" font-size="11" fill="var(--muted)">' + label + '</text></svg>'
  )
}

/** 环形图图例（.dl-row 列表），pct 由 val 占总数自动计算 */
export function donutLegendHtml(parts) {
  const total = parts.reduce((a, p) => a + (p.val || 0), 0)
  return parts
    .map((p, i) => {
      const c = seriesColor(p, i)
      const pct = total > 0 ? Math.round(((p.val || 0) / total) * 100) : 0
      return (
        '<div class="dl-row"><i style="width:10px;height:10px;border-radius:2px;background:' + c +
        ';display:inline-block"></i>' + p.name + '<span class="pct" style="color:' + c + '">' + pct + '%</span></div>'
      )
    })
    .join('')
}
