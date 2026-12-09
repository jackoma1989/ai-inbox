// utils/api.js —— 统一数据访问层
// 演示模式：走 utils/store.js（本地 storage，接口形状与后端一致）
// 远程模式：走自托管 FastAPI，契约见 docs/API.md
const store = require('./store.js')

function currentApp() {
  return typeof getApp === 'function' ? getApp() : null
}

function isDemo() {
  const app = currentApp()
  // App 尚未就绪时兜底到演示模式，避免预览环境报错
  return !app || app.isDemo()
}

function demo(call) {
  return Promise.resolve().then(call)
}

function normalizeBaseUrl(url) {
  let value = String(url || '').trim()
  if (!value) return ''
  if (!/^https?:\/\//i.test(value)) value = 'https://' + value
  return value.replace(/\/+$/, '')
}

/** 通用请求方法，自动附带 token，统一处理错误 */
function request(path, { method = 'GET', data = {}, params = {}, needAuth = true, baseUrl = '' } = {}) {
  return new Promise((resolve, reject) => {
    const app = currentApp()
    const root = normalizeBaseUrl(baseUrl || (app && app.globalData.baseUrl))
    if (!root) {
      wx.showToast({ title: '请先设置服务器地址', icon: 'none' })
      return reject(new Error('未配置服务器地址'))
    }
    let url = root + path

    const keys = Object.keys(params).filter(k => params[k] !== undefined && params[k] !== null && params[k] !== '')
    if (keys.length) {
      const query = keys.map(k => `${encodeURIComponent(k)}=${encodeURIComponent(params[k])}`).join('&')
      url += (url.indexOf('?') >= 0 ? '&' : '?') + query
    }

    const header = { 'Content-Type': 'application/json' }
    if (needAuth && app && app.globalData.token) {
      header['Authorization'] = 'Bearer ' + app.globalData.token
    }

    wx.request({
      url,
      method,
      data,
      header,
      timeout: 15000,
      success(res) {
        const status = res.statusCode
        if (status === 401) {
          // 密码错误 vs token 过期要区分，避免误清 token、误跳登录页
          const msg = needAuth ? '登录已过期，请重新登录' : '访问密码错误'
          if (needAuth && app) app.clearToken()
          wx.showToast({ title: msg, icon: 'none' })
          if (needAuth) wx.navigateTo({ url: '/pages/login/login' })
          return reject(new Error(msg))
        }
        if (status >= 200 && status < 300) {
          resolve(res.data)
        } else {
          const msg = (res.data && res.data.detail) || ('请求失败 ' + status)
          wx.showToast({ title: typeof msg === 'string' ? msg : '请求失败', icon: 'none' })
          reject(new Error(msg))
        }
      },
      fail(err) {
        wx.showToast({ title: '网络异常，请检查服务器地址', icon: 'none' })
        // 把本次实际请求的完整 URL 带出去，便于排查「域名不在合法域名列表」
        reject(Object.assign({}, err || {}, { requestUrl: url }))
      },
    })
  })
}

module.exports = {
  isDemo,

  // 认证：验证密码始终走真实服务器（可显式指定待连接的地址）
  verifyPassword: (password, baseUrl) => request('/api/auth/verify', {
    method: 'POST', data: { password }, needAuth: false, baseUrl: baseUrl || '',
  }),

  // 消息
  listMessages: (params) => isDemo()
    ? demo(() => store.listMessages(params))
    : request('/api/inbox', { params }),
  getMessage: (id) => isDemo()
    ? demo(() => store.getMessage(id))
    : request('/api/inbox/' + id),
  updateMessage: (id, data) => isDemo()
    ? demo(() => store.updateMessage(id, data))
    : request('/api/inbox/' + id, { method: 'PATCH', data }),
  deleteMessage: (id) => isDemo()
    ? demo(() => store.deleteMessage(id))
    : request('/api/inbox/' + id, { method: 'DELETE' }),
  addTag: (id, tag) => isDemo()
    ? demo(() => store.addTag(id, tag))
    : request('/api/inbox/' + id + '/tags', { method: 'POST', data: { tag } }),
  removeTag: (id, tag) => isDemo()
    ? demo(() => store.removeTag(id, tag))
    : request('/api/inbox/' + id + '/tags/' + encodeURIComponent(tag), { method: 'DELETE' }),
  // 重新触发知识库同步（消息必须已在知识库里）
  syncKnowledge: (id) => isDemo()
    ? demo(() => store.syncKnowledge(id))
    : request('/api/inbox/' + id + '/kb-sync', { method: 'POST' }),

  // 标签 / 统计
  listTags: () => isDemo()
    ? demo(() => store.listTags())
    : request('/api/tags'),
  getStats: () => isDemo()
    ? demo(() => store.getStats())
    : request('/api/stats'),

  // 单条消息分享：短码由后端生成，getShare 凭短码只读、无需登录态
  createShare: (messageId) => request('/api/share', {
    method: 'POST', data: { message_id: messageId }, needAuth: true,
  }),
  getShare: (code) => request('/api/share/' + encodeURIComponent(code), { needAuth: false }),
  revokeShare: (code) => request('/api/share/' + encodeURIComponent(code), {
    method: 'DELETE', needAuth: true,
  }),

  // 服务端设置（持久化在后端，换设备 / 重装小程序保持一致；仅远程模式可用）
  getSettings: () => request('/api/settings'),
  updateSettings: (data) => request('/api/settings', { method: 'PATCH', data }),

  // 仅在演示模式下有效
  resetDemo: () => demo(() => store.reset()),
}
