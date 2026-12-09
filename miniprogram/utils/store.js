// utils/store.js —— 本地演示数据层
// 返回结构与自托管后端完全一致（docs/API.md），因此可以无需服务器就跑通所有页面。
const STORAGE_KEY = 'ai_inbox_demo_messages_v1'

function ago(hours) {
  return new Date(Date.now() - hours * 3600 * 1000).toISOString()
}

function seed() {
  const rows = [
    {
      title: '财经速览 · 早间档',
      content: '隔夜外盘：美股三大指数集体收涨，科技板块领涨；美元指数小幅回落，十年期美债收益率下行。\n国内方面：央行公开市场净投放，短端资金面转松。\n关注今日公布的 PMI 数据与北向资金流向，宏观主线仍围绕「流动性宽松 + 盈利修复」展开。',
      source: 'finance-agent',
      url: 'https://example.com/morning-brief',
      tags: ['财经', '晨报', '宏观'],
      extra: { priority: 'high' },
      is_read: false,
      is_starred: true,
      hours: 0.5,
    },
    {
      title: 'AI 周报：本周大模型动态',
      content: '本周多家厂商发布新版推理模型，长上下文与工具调用能力继续提升。\n开源侧，端侧小模型的量化方案趋于成熟；工程侧，Agent 编排与可观测性成为新的关注点。',
      source: 'news-agent',
      url: 'https://example.com/ai-weekly',
      tags: ['AI', '周报'],
      extra: {},
      is_read: false,
      is_starred: false,
      // 演示用：这一条已经在知识库里，方便预览同步状态标签
      is_knowledge: true,
      kb_sync_status: 'synced',
      kb_vault: '知识库',
      kb_file_path: '知识库/AI与工程/示例.md',
      hours: 2,
    },
    {
      title: '服务巡检：接口响应时间升高',
      content: '健康检查发现 /api/inbox 的 P95 响应时间连续 10 分钟超过 800ms。\n已自动记录到运维日志，建议检查数据库索引与容器资源占用。',
      source: 'ops-agent',
      url: '',
      tags: ['运维', '告警'],
      extra: { level: 'warning', service: 'ai-inbox' },
      is_read: false,
      is_starred: false,
      hours: 5,
    },
    {
      title: 'A 股模拟盘日终快照',
      content: '今日模拟组合净值微幅波动，行业轮动信号维持中性。\n持仓明细与盈亏归因已归档，未触发任何风控阈值。',
      source: 'stock-agent',
      url: 'https://example.com/portfolio',
      tags: ['A股', '复盘', '模拟盘'],
      extra: {},
      is_read: true,
      is_starred: false,
      hours: 9,
    },
    {
      title: '家庭影院：本周补集完成',
      content: '自动补集任务完成，新增 3 部剧集共 12 个媒体文件，已完成重命名与媒体库刮削。\n无失败项，下一轮扫描将在明日凌晨执行。',
      source: 'media-agent',
      url: '',
      tags: ['影视', '自动化'],
      extra: { added: 12 },
      is_read: true,
      is_starred: false,
      hours: 26,
    },
    {
      title: 'API 额度用量周报',
      content: '本周 Coding Plan 额度消耗约 62%，较上周下降 8 个百分点。\n高峰集中在工作日 09:00-11:00，建议把批量任务挪到低峰时段。',
      source: 'usage-agent',
      url: '',
      tags: ['额度', '工具', '周报'],
      extra: {},
      is_read: false,
      is_starred: false,
      hours: 31,
    },
    {
      title: '待读清单：Agent 记忆与长期上下文',
      content: '整理了 4 篇关于 Agent 长期记忆、检索增强与上下文压缩的论文。\n优先读第 2 篇，其分层记忆结构与当前项目最相关。',
      source: 'reading-agent',
      url: 'https://example.com/reading-list',
      tags: ['阅读', '待办', 'AI'],
      extra: { count: 4 },
      is_read: true,
      is_starred: true,
      hours: 52,
    },
    {
      title: '每日日志复盘 · 归档完成',
      content: '当天的开发记录已按主题归档，包含脚本存放规范、环境差异排查与一次构建缓存修复。\n例行跑批内容未计入复盘。',
      source: 'workbuddy',
      url: '',
      tags: ['日志', '复盘'],
      extra: {},
      is_read: true,
      is_starred: false,
      hours: 74,
    },
  ]
  return rows.map((r, i) => {
    const created = ago(r.hours)
    return {
      id: i + 1,
      title: r.title,
      content: r.content,
      source: r.source,
      url: r.url,
      tags: r.tags.slice(),
      extra: Object.assign({}, r.extra),
      is_read: !!r.is_read,
      is_starred: !!r.is_starred,
      is_knowledge: !!r.is_knowledge,
      kb_sync_status: r.kb_sync_status || null,
      kb_vault: r.kb_vault || null,
      kb_file_path: r.kb_file_path || null,
      kb_synced_at: r.kb_synced_at || (r.is_knowledge ? created : null),
      kb_sync_error: r.kb_sync_error || null,
      created_at: created,
      updated_at: created,
    }
  })
}

function clone(row) {
  return Object.assign({}, row, {
    tags: (row.tags || []).slice(),
    extra: Object.assign({}, row.extra || {}),
  })
}

function read() {
  const cached = wx.getStorageSync(STORAGE_KEY)
  if (Array.isArray(cached)) return cached
  const rows = seed()
  save(rows)
  return rows
}

function save(rows) {
  wx.setStorageSync(STORAGE_KEY, rows)
}

function findIndex(rows, id) {
  return rows.findIndex(r => String(r.id) === String(id))
}

function flagValue(value) {
  if (value === true || value === 'true') return true
  if (value === false || value === 'false') return false
  return null
}

function listMessages(params) {
  const p = params || {}
  let rows = read().slice()

  if (p.source) rows = rows.filter(r => r.source === p.source)
  if (p.tag) rows = rows.filter(r => (r.tags || []).indexOf(p.tag) >= 0)
  if (p.keyword) {
    const kw = String(p.keyword).toLowerCase()
    rows = rows.filter(r =>
      String(r.title || '').toLowerCase().indexOf(kw) >= 0 ||
      String(r.content || '').toLowerCase().indexOf(kw) >= 0
    )
  }
  const readFlag = flagValue(p.is_read)
  if (readFlag !== null) rows = rows.filter(r => r.is_read === readFlag)
  const starFlag = flagValue(p.is_starred)
  if (starFlag !== null) rows = rows.filter(r => r.is_starred === starFlag)
  const kbFlag = flagValue(p.is_knowledge)
  if (kbFlag !== null) rows = rows.filter(r => !!r.is_knowledge === kbFlag)

  rows.sort((a, b) => p.sort === 'asc'
    ? String(a.created_at).localeCompare(String(b.created_at))
    : String(b.created_at).localeCompare(String(a.created_at)))

  const page = Math.max(1, Number(p.page) || 1)
  const size = Math.max(1, Math.min(100, Number(p.page_size) || 20))
  return {
    total: rows.length,
    page: page,
    page_size: size,
    items: rows.slice((page - 1) * size, page * size).map(clone),
  }
}

function getMessage(id) {
  const rows = read()
  const row = rows[findIndex(rows, id)]
  if (!row) throw new Error('消息不存在')
  return clone(row)
}

function updateMessage(id, data) {
  const rows = read()
  const idx = findIndex(rows, id)
  if (idx < 0) throw new Error('消息不存在')
  const before = rows[idx]
  const next = clone(before)
  const allowed = ['title', 'content', 'source', 'url', 'tags', 'extra', 'is_read', 'is_starred', 'is_knowledge']
  const patch = data || {}
  allowed.forEach(key => {
    if (patch[key] !== undefined) next[key] = patch[key]
  })
  // 收藏与知识库严格互斥：置 true 的一方赢，另一方强制清零
  if (patch.is_knowledge === true) next.is_starred = false
  else if (patch.is_starred === true) next.is_knowledge = false
  // 刚移入知识库：演示模式直接给一个「已同步」结果，方便预览同步状态
  if (patch.is_knowledge === true && !before.is_knowledge) {
    next.kb_sync_status = 'synced'
    next.kb_vault = '知识库'
    next.kb_sync_error = null
    next.kb_synced_at = new Date().toISOString()
  }
  next.updated_at = new Date().toISOString()
  rows[idx] = next
  save(rows)
  return clone(next)
}

// 演示模式下的「重新同步」：直接把状态置为已同步
function syncKnowledge(id) {
  const rows = read()
  const idx = findIndex(rows, id)
  if (idx < 0) throw new Error('消息不存在')
  const next = clone(rows[idx])
  if (!next.is_knowledge) throw new Error('消息不在知识库中')
  const now = new Date().toISOString()
  next.kb_sync_status = 'synced'
  next.kb_vault = next.kb_vault || '知识库'
  next.kb_sync_error = null
  next.kb_synced_at = now
  next.updated_at = now
  rows[idx] = next
  save(rows)
  return clone(next)
}

function deleteMessage(id) {
  const rows = read()
  const idx = findIndex(rows, id)
  if (idx < 0) throw new Error('消息不存在')
  rows.splice(idx, 1)
  save(rows)
  return null
}

function addTag(id, tag) {
  const name = String(tag || '').trim()
  const rows = read()
  const idx = findIndex(rows, id)
  if (idx < 0) throw new Error('消息不存在')
  const next = clone(rows[idx])
  if (name && next.tags.indexOf(name) < 0) next.tags.push(name)
  next.updated_at = new Date().toISOString()
  rows[idx] = next
  save(rows)
  return clone(next)
}

function removeTag(id, tag) {
  const rows = read()
  const idx = findIndex(rows, id)
  if (idx < 0) throw new Error('消息不存在')
  const next = clone(rows[idx])
  next.tags = next.tags.filter(t => t !== tag)
  next.updated_at = new Date().toISOString()
  rows[idx] = next
  save(rows)
  return clone(next)
}

function tagCounts() {
  const counts = {}
  read().forEach(row => {
    (row.tags || []).forEach(tag => {
      counts[tag] = (counts[tag] || 0) + 1
    })
  })
  return Object.keys(counts)
    .map(name => ({ name: name, count: counts[name] }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
}

function listTags() {
  return tagCounts()
}

function getStats() {
  const rows = read()
  const sources = {}
  rows.forEach(row => {
    const key = row.source || 'agent'
    sources[key] = (sources[key] || 0) + 1
  })
  return {
    total: rows.length,
    unread: rows.filter(r => !r.is_read).length,
    starred: rows.filter(r => r.is_starred).length,
    knowledge: rows.filter(r => r.is_knowledge).length,
    sources: sources,
    top_tags: tagCounts().slice(0, 20),
  }
}

function reset() {
  wx.removeStorageSync(STORAGE_KEY)
  return read()
}

module.exports = {
  listMessages,
  getMessage,
  updateMessage,
  deleteMessage,
  addTag,
  removeTag,
  listTags,
  getStats,
  syncKnowledge,
  reset,
}
