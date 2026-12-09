// pages/login/login.js
const api = require('../../utils/api.js')
const app = getApp()

Page({
  data: {
    password: '',
    loading: false,
    demo: true,
    baseUrl: '',
  },

  onShow() {
    this.setData({ demo: app.isDemo(), baseUrl: app.globalData.baseUrl })
  },

  onInput(e) {
    this.setData({ password: e.detail.value })
  },

  enterDemo() {
    app.useDemo()
    wx.switchTab({ url: '/pages/index/index' })
  },

  goSettings() {
    wx.navigateTo({ url: '/pages/settings/settings' })
  },

  async login() {
    if (!this.data.password.trim()) {
      wx.showToast({ title: '请输入访问密码', icon: 'none' })
      return
    }
    if (!app.globalData.baseUrl) {
      wx.showToast({ title: '请先设置服务器地址', icon: 'none' })
      this.goSettings()
      return
    }
    this.setData({ loading: true })
    try {
      const res = await api.verifyPassword(this.data.password, app.globalData.baseUrl)
      app.setServer(app.globalData.baseUrl, res.token)
      wx.showToast({ title: '登录成功', icon: 'success' })
      setTimeout(() => {
        wx.switchTab({ url: '/pages/index/index' })
      }, 600)
    } catch (e) {
      // 错误信息已在 api 层提示
    } finally {
      this.setData({ loading: false })
    }
  },
})
