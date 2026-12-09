// utils/util.js —— 工具函数

/** 格式化时间为相对/简短显示 */
function formatTime(isoStr) {
  if (!isoStr) return ''
  const d = new Date(isoStr)
  if (isNaN(d.getTime())) return isoStr
  const now = new Date()
  const diff = now - d
  const min = 60 * 1000, hour = 60 * min, day = 24 * hour

  if (diff < min) return '刚刚'
  if (diff < hour) return Math.floor(diff / min) + ' 分钟前'
  if (diff < day) return Math.floor(diff / hour) + ' 小时前'
  if (diff < 7 * day) return Math.floor(diff / day) + ' 天前'

  const pad = n => (n < 10 ? '0' : '') + n
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** 剥离 Markdown 标记，仅用于列表摘要；详情页正文用 wemark 组件完整渲染 */
function stripMarkdown(text) {
  return String(text || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s{0,3}>\s?/gm, '')
    .replace(/^\s{0,3}(?:[-*+•]|\d+\.)\s+/gm, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/__([^_]+)__/g, '$1')
    .replace(/(?:\*|_)([^*_]+)(?:\*|_)/g, '$1')
    .replace(/~~([^~]+)~~/g, '$1')
    .replace(/^\s*\|?[\s:|-]+\|\s*$/gm, ' ')
    .replace(/\|/g, ' ')
    .replace(/^\s*[-=*_]{3,}\s*$/gm, ' ')
}

/** 截取摘要（先去掉 Markdown 符号，避免列表里露出 ** 和 -） */
function excerpt(text, max = 80) {
  if (!text) return ''
  const clean = stripMarkdown(text).replace(/\s+/g, ' ').trim()
  return clean.length > max ? clean.slice(0, max) + '…' : clean
}

module.exports = { formatTime, excerpt, stripMarkdown }
