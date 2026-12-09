// pages/share/share.js —— 凭短码只读查看一条分享消息（接收方无需 ACCESS_PASSWORD）
const api = require('../../utils/api.js')
const util = require('../../utils/util.js')

Page({
  data: {
    code: '',
    item: null,
    timeText: '',
    loading: true,
    error: '',
  },

  onLoad(options) {
    const code = String(options.s || '').trim()
    if (!code) {
      this.setData({ loading: false, error: '分享链接不完整' })
      return
    }
    this.setData({ code })
    this.loadShare()
  },

  async loadShare() {
    try {
      const res = await api.getShare(this.data.code)
      this.setData({
        item: res,
        timeText: util.formatTime(res.created_at),
        loading: false,
      })
    } catch (e) {
      this.setData({
        loading: false,
        error: '链接已失效、已撤销，或原消息已被删除',
      })
    }
  },

  copyUrl() {
    const url = this.data.item && this.data.item.url
    if (!url) return
    wx.setClipboardData({
      data: url,
      success: () => wx.showToast({ title: '链接已复制', icon: 'success' }),
    })
  },

  goHome() {
    wx.switchTab({ url: '/pages/index/index' })
  },

  onShareAppMessage() {
    const item = this.data.item || {}
    return {
      title: String(item.title || 'AI 收件箱').slice(0, 30),
      path: '/pages/share/share?s=' + this.data.code,
    }
  },
})
