// pages/tags/tags.js —— 标签与统计
const api = require('../../utils/api.js')
const util = require('../../utils/util.js')

Page({
  data: {
    stats: { total: 0, unread: 0, starred: 0 },
    tags: [],
    sources: [],
    loading: true,
    selectedTag: '',
    tagMessages: [],
  },

  onShow() {
    this.loadData()
  },

  async loadData() {
    try {
      const [stats, tags] = await Promise.all([api.getStats(), api.listTags()])
      this.setData({
        stats: stats,
        tags: tags || [],
        sources: Object.entries(stats.sources || {}).map(([name, count]) => ({ name, count })),
        loading: false,
      })
    } catch (e) {
      this.setData({ loading: false })
    }
  },

  async selectTag(e) {
    const tag = e.currentTarget.dataset.tag
    if (this.data.selectedTag === tag) {
      this.setData({ selectedTag: '', tagMessages: [] })
      return
    }
    this.setData({ selectedTag: tag })
    try {
      const res = await api.listMessages({ tag, page: 1, page_size: 50 })
      this.setData({
        tagMessages: (res.items || []).map(it => Object.assign({}, it, {
          timeText: util.formatTime(it.created_at),
          excerpt: util.excerpt(it.content, 60),
        })),
      })
    } catch (e) {}
  },

  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id })
  },
})
