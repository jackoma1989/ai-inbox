// pages/search/search.js —— 搜索与筛选
const api = require('../../utils/api.js')
const util = require('../../utils/util.js')

Page({
  data: {
    keyword: '',
    source: '',
    tag: '',
    results: [],
    total: 0,
    searched: false,
    loading: false,
    sources: [],
    tags: [],
    selectedSource: '',
    selectedTag: '',
  },

  onLoad() {
    this.loadFacets()
  },

  async loadFacets() {
    try {
      const [stats, tags] = await Promise.all([api.getStats(), api.listTags()])
      this.setData({
        sources: Object.keys(stats.sources || {}),
        tags: (tags || []).slice(0, 30).map(t => t.name),
      })
    } catch (e) {}
  },

  onKeywordInput(e) {
    this.setData({ keyword: e.detail.value })
  },

  onSearch() {
    this.setData({ searched: true })
    this.doSearch()
  },

  clearKeyword() {
    this.setData({ keyword: '' })
  },

  selectSource(e) {
    const s = e.currentTarget.dataset.source
    this.setData({ selectedSource: this.data.selectedSource === s ? '' : s, searched: true })
    this.doSearch()
  },

  selectTag(e) {
    const t = e.currentTarget.dataset.tag
    this.setData({ selectedTag: this.data.selectedTag === t ? '' : t, searched: true })
    this.doSearch()
  },

  resetFilters() {
    this.setData({ keyword: '', selectedSource: '', selectedTag: '', results: [], searched: false, total: 0 })
  },

  async doSearch() {
    if (this.data.loading) return
    this.setData({ loading: true })
    const params = { page: 1, page_size: 50 }
    if (this.data.keyword.trim()) params.keyword = this.data.keyword.trim()
    if (this.data.selectedSource) params.source = this.data.selectedSource
    if (this.data.selectedTag) params.tag = this.data.selectedTag

    try {
      const res = await api.listMessages(params)
      this.setData({
        results: (res.items || []).map(it => Object.assign({}, it, {
          timeText: util.formatTime(it.created_at),
          excerpt: util.excerpt(it.content, 80),
        })),
        total: res.total,
      })
    } catch (e) {} finally {
      this.setData({ loading: false })
    }
  },

  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id })
  },
})
