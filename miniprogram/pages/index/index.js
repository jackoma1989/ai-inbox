// pages/index/index.js —— 收件箱列表
const api = require('../../utils/api.js')
const util = require('../../utils/util.js')
const app = getApp()

Page({
  data: {
    items: [],
    page: 1,
    pageSize: 20,
    total: 0,
    loading: false,
    loadingMore: false,
    filter: 'unread', // unread（默认）/ archive（已读）/ starred（标星）/ knowledge（知识库）
    stats: { total: 0, unread: 0, starred: 0, knowledge: 0 },
    counts: { unread: 0, archive: 0, starred: 0, knowledge: 0 },
    demo: true,
    // 归档视图下的长按多选
    multiSelect: false,
    selectedIds: [],
    selectedCount: 0,
  },

  onLoad() {
    this.setData({ demo: app.isDemo() })
    if (!app.ensureLogin()) return
  },

  onShow() {
    this.setData({ demo: app.isDemo() })
    if (!app.globalData.token) return
    this.setData({ page: 1 })
    this.loadMessages(true)
    this.loadStats()
  },

  onPullDownRefresh() {
    this.setData({ page: 1 })
    Promise.all([this.loadMessages(true), this.loadStats()]).finally(() => {
      wx.stopPullDownRefresh()
    })
  },

  onReachBottom() {
    if (this.data.items.length < this.data.total) {
      this.loadMore()
    }
  },

  // 四个互斥分类：收藏与知识库优先，其余按已读状态分未读 / 归档。
  // 标星即移入收藏，入库即移入知识库，任何一条消息只属于一个分类。
  buildParams(page) {
    const params = { page, page_size: this.data.pageSize }
    if (this.data.filter === 'unread') {
      params.is_read = false
      params.is_starred = false
      params.is_knowledge = false
    } else if (this.data.filter === 'archive') {
      params.is_read = true
      params.is_starred = false
      params.is_knowledge = false
    } else if (this.data.filter === 'starred') {
      params.is_starred = true
      params.is_knowledge = false
    } else if (this.data.filter === 'knowledge') {
      params.is_knowledge = true
      params.is_starred = false
    }
    return params
  },

  async loadMessages(reset = false) {
    const filter = this.data.filter
    this.setData({ loading: true })
    const params = this.buildParams(1)

    try {
      const res = await api.listMessages(params)
      // 切换分类后丢弃旧分类的在途响应，避免列表串档
      if (filter !== this.data.filter) return
      const items = this.markSelected((res.items || []).map(this.decorate))
      this.setData({ items, total: res.total, page: 1 })
    } catch (e) {
      // handled
    } finally {
      this.setData({ loading: false })
      if (reset) wx.stopPullDownRefresh()
    }
  },

  async loadMore() {
    if (this.data.loadingMore) return
    const filter = this.data.filter
    this.setData({ loadingMore: true })
    const nextPage = this.data.page + 1
    const params = this.buildParams(nextPage)

    try {
      const res = await api.listMessages(params)
      if (filter !== this.data.filter) return
      const more = this.markSelected((res.items || []).map(this.decorate))
      this.setData({
        items: this.data.items.concat(more),
        total: res.total,
        page: nextPage,
      })
    } catch (e) {
    } finally {
      this.setData({ loadingMore: false })
    }
  },

  // 四个互斥分类各自取 total（page_size=1，只取计数不拉正文）
  async loadStats() {
    try {
      const [u, a, s, k] = await Promise.all([
        api.listMessages({ page: 1, page_size: 1, is_read: false, is_starred: false, is_knowledge: false }),
        api.listMessages({ page: 1, page_size: 1, is_read: true, is_starred: false, is_knowledge: false }),
        api.listMessages({ page: 1, page_size: 1, is_starred: true, is_knowledge: false }),
        api.listMessages({ page: 1, page_size: 1, is_knowledge: true, is_starred: false }),
      ])
      const counts = {
        unread: Number(u.total || 0),
        archive: Number(a.total || 0),
        starred: Number(s.total || 0),
        knowledge: Number(k.total || 0),
      }
      this.setData({
        counts,
        stats: {
          total: counts.unread + counts.archive + counts.starred + counts.knowledge,
          unread: counts.unread,
          starred: counts.starred,
          knowledge: counts.knowledge,
        },
      })
    } catch (e) {}
  },

  decorate(item) {
    // 同步状态文案在这里算好：WXML 里做不了多分支三元嵌套
    let kbStatusText = ''
    if (item.is_knowledge) {
      kbStatusText = item.kb_sync_status === 'synced'
        ? '已同步'
        : item.kb_sync_status === 'failed' ? '同步失败' : '同步中'
    }
    return Object.assign({}, item, {
      timeText: util.formatTime(item.created_at),
      excerpt: util.excerpt(item.content, 90),
      kbStatusText: kbStatusText,
    })
  },

  // 给每条消息补上 selected 标记，供 WXML 显示勾选态（WXML 不支持 indexOf 等函数调用）
  markSelected(items, ids) {
    const picked = ids || this.data.selectedIds || []
    return (items || []).map(it => Object.assign({}, it, {
      selected: picked.indexOf(it.id) >= 0,
    }))
  },

  applySelection(ids) {
    this.setData({
      selectedIds: ids,
      selectedCount: ids.length,
      items: this.markSelected(this.data.items, ids),
    })
  },

  // 四个分类（未读 / 归档 / 收藏 / 知识库）都支持长按多选，进入多选并选中该项
  onLongPress(e) {
    if (this.data.multiSelect) return
    const id = e.currentTarget.dataset.id
    this.setData({ multiSelect: true })
    this.applySelection([id])
    try { wx.vibrateShort && wx.vibrateShort({ type: 'light' }) } catch (err) {}
  },

  onItemTap(e) {
    if (this.data.multiSelect) {
      this.toggleSelect(e)
      return
    }
    this.goDetail(e)
  },

  toggleSelect(e) {
    const id = e.currentTarget.dataset.id
    const ids = this.data.selectedIds.slice()
    const i = ids.indexOf(id)
    if (i >= 0) ids.splice(i, 1)
    else ids.push(id)
    this.applySelection(ids)
  },

  selectAll() {
    const all = this.data.items.map(it => it.id)
    this.applySelection(this.data.selectedIds.length === all.length ? [] : all)
  },

  cancelMulti() {
    this.setData({ multiSelect: false })
    this.applySelection([])
  },

  // 批量操作：后端只有单条接口，这里串行调用，避免小程序 wx.request 并发上限
  async batchStar() {
    const ids = this.data.selectedIds.slice()
    if (!ids.length) {
      wx.showToast({ title: '请先选择消息', icon: 'none' })
      return
    }
    wx.showLoading({ title: '处理中…', mask: true })
    let done = 0
    for (const id of ids) {
      try {
        await api.updateMessage(id, { is_starred: true })
        done++
      } catch (e) {}
    }
    wx.hideLoading()
    this.cancelMulti()
    await Promise.all([this.loadMessages(true), this.loadStats()])
    wx.showToast({ title: '已收藏 ' + done + ' 条', icon: 'success' })
  },

  // 批量入知识库：同样串行调用单条 PATCH（后端没有批量接口）
  async batchKnowledge() {
    const ids = this.data.selectedIds.slice()
    if (!ids.length) {
      wx.showToast({ title: '请先选择消息', icon: 'none' })
      return
    }
    wx.showLoading({ title: '处理中…', mask: true })
    let done = 0
    for (const id of ids) {
      try {
        await api.updateMessage(id, { is_knowledge: true })
        done++
      } catch (e) {}
    }
    wx.hideLoading()
    this.cancelMulti()
    await Promise.all([this.loadMessages(true), this.loadStats()])
    wx.showToast({ title: '已入知识库 ' + done + ' 条', icon: 'success' })
  },

  async batchDelete() {
    const ids = this.data.selectedIds.slice()
    if (!ids.length) {
      wx.showToast({ title: '请先选择消息', icon: 'none' })
      return
    }
    const confirmed = await new Promise(resolve => {
      wx.showModal({
        title: '批量删除',
        content: '确定删除选中的 ' + ids.length + ' 条消息吗？此操作不可恢复。',
        confirmColor: '#E05252',
        success: r => resolve(r.confirm),
        fail: () => resolve(false),
      })
    })
    if (!confirmed) return
    wx.showLoading({ title: '处理中…', mask: true })
    let done = 0
    for (const id of ids) {
      try {
        await api.deleteMessage(id)
        done++
      } catch (e) {}
    }
    wx.hideLoading()
    this.cancelMulti()
    await Promise.all([this.loadMessages(true), this.loadStats()])
    wx.showToast({ title: '已删除 ' + done + ' 条', icon: 'success' })
  },

  setFilter(e) {
    const filter = e.currentTarget.dataset.filter
    if (filter === this.data.filter) return
    this.setData({
      filter, page: 1, items: [], total: 0,
      multiSelect: false, selectedIds: [], selectedCount: 0,
    })
    this.loadMessages(true)
  },

  goSearch() {
    wx.navigateTo({ url: '/pages/search/search' })
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' })
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({ url: '/pages/detail/detail?id=' + id })
  },

  async toggleStar(e) {
    const { id, starred } = e.currentTarget.dataset
    // dataset 可能把布尔传成字符串，统一归一化
    const next = !(starred === true || starred === 'true')
    try {
      await api.updateMessage(id, { is_starred: next })
      // 四个分类互斥：标星后移入收藏，取消标星后回到未读/归档。
      // 两种情况该条都不再属于当前视图，直接移除，避免重复出现。
      this.setData({
        items: this.data.items.filter(it => it.id !== id),
        total: Math.max(0, this.data.total - 1),
      })
      wx.showToast({ title: next ? '已移入收藏' : '已移出收藏', icon: 'none' })
      this.loadStats()
    } catch (e) {}
  },

  async toggleKnowledge(e) {
    const { id, knowledge } = e.currentTarget.dataset
    const next = !(knowledge === true || knowledge === 'true')
    try {
      await api.updateMessage(id, { is_knowledge: next })
      // 同样因为四分类互斥：入库 / 出库都会让该条离开当前视图
      this.setData({
        items: this.data.items.filter(it => it.id !== id),
        total: Math.max(0, this.data.total - 1),
      })
      wx.showToast({ title: next ? '已移入知识库' : '已移出知识库', icon: 'none' })
      this.loadStats()
    } catch (e) {}
  },
})
