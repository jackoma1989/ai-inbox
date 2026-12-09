// pages/settings/settings.js —— 连接自托管服务 / 演示数据管理
const api = require('../../utils/api.js')
const app = getApp()

// 显示当前实际运行的小程序 AppID，用于核对 request 合法域名配在了哪个账号上
function currentAppId() {
  try {
    const info = wx.getAccountInfoSync()
    return (info && info.miniProgram && info.miniProgram.appId) || 'unknown'
  } catch (e) {
    return 'unknown'
  }
}

// develop=开发版 / trial=体验版 / release=正式版，用于判断域名白名单按哪套配置生效
function currentEnvVersion() {
  try {
    const info = wx.getAccountInfoSync()
    const v = info && info.miniProgram && info.miniProgram.envVersion
    return { develop: '开发版', trial: '体验版', release: '正式版' }[v] || (v || 'unknown')
  } catch (e) {
    return 'unknown'
  }
}

Page({
  data: {
    baseUrl: '',
    password: '',
    demo: true,
    connecting: false,
    appId: '',
    // 归档自动清理开关（以服务端状态为准）
    autoDelete: false,
    // 归档保留天数（以服务端 ARCHIVE_RETENTION_DAYS 为准，7 为安全兜底）
    retentionDays: 7,
    // Obsidian 知识库 Vault 名称（以服务端为准，缺省兜底「知识库」）
    obsidianVaultName: '知识库',
    vaultSaving: false,
    settingsReady: false,
    settingsLoading: false,
    // 复制给 AI 的现成指令（微信里无法直接打开外链，复制后粘贴给 AI 即可按文档部署）
    deployPrompt:
      '请阅读 https://github.com/jackoma1989/ai-inbox/blob/main/AI_DEPLOY_GUIDE.md ，' +
      '按照其中的步骤把「AI 收件箱」部署到我的服务器，并完成全部验收。',
  },

  onShow() {
    this.setData({
      baseUrl: app.globalData.baseUrl,
      demo: app.isDemo(),
      appId: currentAppId(),
    })
    this.loadSettings()
  },

  // 进入页面时以服务端状态为准；演示模式没有后端，不显示开关
  async loadSettings() {
    if (app.isDemo()) {
      this.setData({
        autoDelete: false,
        retentionDays: 7,
        obsidianVaultName: '知识库',
        settingsReady: false,
        settingsLoading: false,
      })
      return
    }
    this.setData({ settingsLoading: true })
    try {
      const res = await api.getSettings()
      const days = res && res.archive_retention_days
      const next = {}
      // 只有服务端给出有效正整数才覆盖兜底值，避免 undefined / 0 把文案渲染成「NaN 天」
      if (Number.isInteger(days) && days > 0) next.retentionDays = days
      const vault = res && res.obsidian_vault_name
      next.obsidianVaultName = (typeof vault === 'string' && vault.trim()) ? vault.trim() : '知识库'
      this.setData({
        autoDelete: !!(res && res.auto_delete_archived),
        ...next,
        settingsReady: true,
      })
    } catch (e) {
      // api 层已提示；标记未就绪，页面会提示未能读取
      this.setData({ settingsReady: false })
    } finally {
      this.setData({ settingsLoading: false })
    }
  },

  onVaultInput(e) {
    this.setData({ obsidianVaultName: e.detail.value })
  },

  async saveObsidianVault() {
    const name = String(this.data.obsidianVaultName || '').trim()
    if (!name) {
      wx.showToast({ title: 'Vault 名称不能为空', icon: 'none' })
      return
    }
    this.setData({ vaultSaving: true })
    try {
      const res = await api.updateSettings({ obsidian_vault_name: name })
      const saved = (res && res.obsidian_vault_name) || name
      this.setData({ obsidianVaultName: saved, settingsReady: true })
      wx.showToast({ title: '已保存', icon: 'success' })
    } catch (e) {
      // 后端校验失败（如含路径分隔符）时，把服务端返回的原因直接弹出来
      const reason = (e && (e.message || e.errMsg)) || '保存失败'
      wx.showModal({
        title: '保存失败',
        content: String(reason),
        showCancel: false,
        confirmText: '知道了',
      })
    } finally {
      this.setData({ vaultSaving: false })
    }
  },

  // 切换开关：先乐观更新，失败则回滚 UI 状态
  async onAutoDeleteChange(e) {
    const next = !!e.detail.value
    const prev = this.data.autoDelete
    if (next === prev) return
    this.setData({ autoDelete: next })
    try {
      const res = await api.updateSettings({ auto_delete_archived: next })
      const confirmed = !!(res && res.auto_delete_archived)
      const days = res && res.archive_retention_days
      const patch = { autoDelete: confirmed, settingsReady: true }
      if (Number.isInteger(days) && days > 0) patch.retentionDays = days
      this.setData(patch)
      wx.showToast({ title: confirmed ? '已开启自动清理' : '已关闭自动清理', icon: 'success' })
    } catch (err) {
      this.setData({ autoDelete: prev })
      wx.showToast({ title: '设置失败，已恢复原状态', icon: 'none' })
    }
  },

  onUrlInput(e) {
    this.setData({ baseUrl: e.detail.value })
  },

  onPwdInput(e) {
    this.setData({ password: e.detail.value })
  },

  async connect() {
    const url = String(this.data.baseUrl || '').trim()
    if (!url) {
      wx.showToast({ title: '请填写服务器地址', icon: 'none' })
      return
    }
    if (!this.data.password.trim()) {
      wx.showToast({ title: '请填写访问密码', icon: 'none' })
      return
    }
    this.setData({ connecting: true })
    try {
      const res = await api.verifyPassword(this.data.password, url)
      app.setServer(url, res.token)
      this.setData({ demo: false, password: '' })
      wx.showToast({ title: '已连接服务器', icon: 'success' })
      setTimeout(() => {
        wx.switchTab({ url: '/pages/index/index' })
      }, 700)
    } catch (e) {
      // api 层已 toast 通用提示；这里把微信返回的原始错误弹出来，便于区分
      // 「域名未加入合法域名」「证书校验失败」「超时」等不同原因
      const reason = (e && (e.errMsg || e.message)) || '未知错误'
      console.error('[ai-inbox] connect failed:', reason)
      const reqUrl = (e && e.requestUrl) || (String(url).replace(/\/+$/, '') + '/api/auth/verify')
      const content = [
        String(reason),
        '',
        '请求地址：' + reqUrl,
        '运行 AppID：' + currentAppId(),
        '环境：' + currentEnvVersion(),
      ].join('\n')
      wx.showModal({
        title: '连接失败',
        content: content,
        showCancel: false,
        confirmText: '知道了',
      })
    } finally {
      this.setData({ connecting: false })
    }
  },

  // 复制部署指令：微信里无法直接打开外链，复制后粘贴给 AI 即可
  copyDeployDoc() {
    wx.setClipboardData({
      data: this.data.deployPrompt,
      fail: () => wx.showToast({ title: '复制失败，请手动输入链接', icon: 'none' }),
    })
  },

  useDemo() {
    app.useDemo()
    this.setData({
      demo: true,
      autoDelete: false,
      retentionDays: 7,
      obsidianVaultName: '知识库',
      settingsReady: false,
    })
    wx.showToast({ title: '已切回演示模式', icon: 'success' })
  },

  resetDemo() {
    wx.showModal({
      title: '重置演示数据',
      content: '会清空演示模式下的所有改动，恢复初始的 8 条示例消息。确定吗？',
      success: (r) => {
        if (!r.confirm) return
        api.resetDemo()
        wx.showToast({ title: '已重置', icon: 'success' })
      },
    })
  },
})
