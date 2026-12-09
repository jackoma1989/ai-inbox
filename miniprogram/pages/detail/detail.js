// pages/detail/detail.js —— 消息详情
const api = require('../../utils/api.js')
const util = require('../../utils/util.js')

function isDemoMode() {
  const a = typeof getApp === 'function' ? getApp() : null
  return !a || a.isDemo()
}

Page({
  data: {
    id: null,
    item: null,
    timeText: '',
    loading: true,
    showTagInput: false,
    tagInput: '',
    shareCode: '',
    shareTtl: 0,
    sharing: false,
    fabOpen: false,
    // 知识库同步状态区
    kbStatusText: '',
    kbActionText: '',
    syncing: false,
  },

  onLoad(options) {
    this.setData({ id: options.id })
    this.loadDetail()
  },

  // 统一落地 item：顺带把同步状态文案与按钮文案算好（WXML 里做不了多分支三元）
  applyItem(res) {
    const status = res.kb_sync_status
    let kbStatusText = ''
    let kbActionText = ''
    if (res.is_knowledge) {
      kbStatusText = status === 'synced'
        ? '已同步到 Obsidian'
        : status === 'failed' ? '同步失败' : '同步中'
      // pending 时只刷新状态，避免重复把同步请求入队
      kbActionText = status === 'pending' ? '刷新状态' : status === 'failed' ? '重试同步' : '重新同步'
    }
    this.setData({
      item: res,
      timeText: util.formatTime(res.created_at),
      kbStatusText: kbStatusText,
      kbActionText: kbActionText,
    })
  },

  async loadDetail() {
    try {
      const res = await api.getMessage(this.data.id)
      this.applyItem(res)
      this.setData({ loading: false })
      // 打开即标记已读
      if (!res.is_read) {
        const updated = await api.updateMessage(this.data.id, { is_read: true })
        this.applyItem(updated)
      }
    } catch (e) {
      this.setData({ loading: false })
    }
  },

  async toggleStar() {
    const starred = this.data.item.is_starred
    try {
      const res = await api.updateMessage(this.data.id, { is_starred: !starred })
      this.applyItem(res)
    } catch (e) {}
  },

  async toggleKnowledge() {
    const next = !this.data.item.is_knowledge
    try {
      const res = await api.updateMessage(this.data.id, { is_knowledge: next })
      this.applyItem(res)
      wx.showToast({ title: next ? '已移入知识库' : '已移出知识库', icon: 'none' })
    } catch (e) {}
  },

  // 同步状态区按钮：pending 只刷新，其余重新发起同步
  async onKbAction() {
    const item = this.data.item || {}
    if (item.kb_sync_status === 'pending') {
      await this.loadDetail()
      wx.showToast({ title: '已刷新状态', icon: 'none' })
      return
    }
    if (this.data.syncing) return
    this.setData({ syncing: true })
    try {
      const res = await api.syncKnowledge(this.data.id)
      this.applyItem(res)
      wx.showToast({ title: '已重新发起同步', icon: 'none' })
    } catch (e) {
    } finally {
      this.setData({ syncing: false })
    }
  },

  toggleTagInput() {
    this.setData({ showTagInput: !this.data.showTagInput, tagInput: '' })
  },

  onTagInput(e) {
    this.setData({ tagInput: e.detail.value })
  },

  async addTag() {
    const tag = this.data.tagInput.trim()
    if (!tag) return
    try {
      const res = await api.addTag(this.data.id, tag)
      this.applyItem(res)
      this.setData({ showTagInput: false, tagInput: '' })
      wx.showToast({ title: '已添加', icon: 'success' })
    } catch (e) {}
  },

  async removeTag(e) {
    const tag = e.currentTarget.dataset.tag
    try {
      const res = await api.removeTag(this.data.id, tag)
      this.applyItem(res)
    } catch (e) {}
  },

  copyUrl() {
    const url = this.data.item.url
    if (!url) return
    wx.setClipboardData({
      data: url,
      success: () => wx.showToast({ title: '链接已复制', icon: 'success' }),
    })
  },

  // 浮球展开/收起：常驻在详情页，滚动到任何位置都能分享
  toggleFab() {
    this.setData({ fabOpen: !this.data.fabOpen })
  },

  // 生成限时只读分享短码（需先连接真实服务器）
  async prepareShare() {
    if (isDemoMode()) {
      wx.showToast({ title: '请先在设置页连接服务器', icon: 'none' })
      return
    }
    if (this.data.shareCode || this.data.sharing) return
    const confirmed = await new Promise(resolve => {
      wx.showModal({
        title: '分享这条消息',
        content: '将生成一个限时只读链接，任何拿到转发卡片的人都能查看这条内容，可随时撤销。确定继续吗？',
        confirmText: '生成链接',
        success: r => resolve(r.confirm),
        fail: () => resolve(false),
      })
    })
    if (!confirmed) return
    this.setData({ sharing: true })
    try {
      const res = await api.createShare(this.data.id)
      this.setData({ shareCode: res.code, shareTtl: res.ttl_days, sharing: false })
      wx.showToast({ title: '已生成，点「转发给好友」', icon: 'none' })
    } catch (e) {
      this.setData({ sharing: false })
    }
  },

  async revokeShare() {
    const code = this.data.shareCode
    if (!code) return
    const confirmed = await new Promise(resolve => {
      wx.showModal({
        title: '撤销分享',
        content: '撤销后，已发出的卡片将无法再打开这条内容。',
        confirmColor: '#E05252',
        success: r => resolve(r.confirm),
        fail: () => resolve(false),
      })
    })
    if (!confirmed) return
    try {
      await api.revokeShare(code)
      this.setData({ shareCode: '', shareTtl: 0, fabOpen: false })
      wx.showToast({ title: '已撤销', icon: 'success' })
    } catch (e) {}
  },

  onShareAppMessage() {
    const item = this.data.item || {}
    if (!this.data.shareCode) {
      wx.showToast({ title: '请先点「生成分享」', icon: 'none' })
      return { title: 'AI 收件箱', path: '/pages/index/index' }
    }
    return {
      title: String(item.title || 'AI 收件箱').slice(0, 30),
      path: '/pages/share/share?s=' + this.data.shareCode,
    }
  },

  async deleteMessage() {
    const res = await new Promise(resolve => {
      wx.showModal({
        title: '删除消息',
        content: '确定要删除这条消息吗？',
        confirmColor: '#E05252',
        success: r => resolve(r.confirm),
      })
    })
    if (!res) return
    try {
      await api.deleteMessage(this.data.id)
      wx.showToast({ title: '已删除', icon: 'success' })
      setTimeout(() => wx.navigateBack(), 600)
    } catch (e) {}
  },
})
