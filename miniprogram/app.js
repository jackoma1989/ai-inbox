// app.js —— 全局逻辑
// 两种运行模式：
//   demo   ：未连接后端时使用本地演示数据，开箱即可预览全部功能（无需服务器 / AppID / 密码）
//   remote ：在「设置」里填入自托管 FastAPI 地址并用 ACCESS_PASSWORD 登录后，走真实 HTTPS 接口
const DEMO_TOKEN = 'demo-local-token'

// 预置服务器地址（可选）：填入你的 HTTPS 域名后，打开小程序即带出该地址；
// 留空则默认演示模式，在「设置」页填地址 + 访问密码验证后切到真实数据。
const DEFAULT_BASE_URL = ''

function normalizeBaseUrl(url) {
  let value = String(url || '').trim()
  if (!value) return ''
  if (!/^https?:\/\//i.test(value)) value = 'https://' + value
  return value.replace(/\/+$/, '')
}

App({
  globalData: {
    baseUrl: '',
    token: '',
    mode: 'demo', // demo | remote
  },

  onLaunch() {
    const baseUrl = normalizeBaseUrl(wx.getStorageSync('ai_inbox_base_url') || DEFAULT_BASE_URL)
    const savedToken = wx.getStorageSync('ai_inbox_token')
    this.globalData.baseUrl = baseUrl
    if (baseUrl && savedToken) {
      this.globalData.mode = 'remote'
      this.globalData.token = savedToken
    } else {
      this.globalData.mode = 'demo'
      this.globalData.token = DEMO_TOKEN
    }
  },

  isDemo() {
    return this.globalData.mode === 'demo'
  },

  // 保存服务端下发的 token
  setToken(token) {
    this.globalData.token = token
    wx.setStorageSync('ai_inbox_token', token)
  },

  // 连接自托管服务器：保存地址与 token，切到 remote 模式
  setServer(baseUrl, token) {
    const url = normalizeBaseUrl(baseUrl)
    this.globalData.baseUrl = url
    this.globalData.mode = 'remote'
    this.globalData.token = token
    wx.setStorageSync('ai_inbox_base_url', url)
    wx.setStorageSync('ai_inbox_token', token)
  },

  // 退出登录 / token 失效：回到演示模式，保留已填的服务器地址
  clearToken() {
    this.globalData.mode = 'demo'
    this.globalData.token = DEMO_TOKEN
    wx.removeStorageSync('ai_inbox_token')
  },

  useDemo() {
    this.clearToken()
  },

  ensureLogin() {
    if (this.isDemo()) return true
    if (!this.globalData.token) {
      wx.navigateTo({ url: '/pages/login/login' })
      return false
    }
    return true
  },
})
