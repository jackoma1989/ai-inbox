#!/usr/bin/env node
/**
 * 部署文档同步校验 —— 保证 AI_DEPLOY_GUIDE.md 与实际代码版本一致。
 *
 * 用法（在仓库根目录执行）：
 *   node scripts/check_deploy_doc.js                # 只校验文档标记是否完整
 *   node scripts/check_deploy_doc.js 1.2.1           # 校验 miniprogram_version == 1.2.1
 *   node scripts/check_deploy_doc.js --all           # 额外校验 server_version == server/app/main.py 的 version
 *   node scripts/check_deploy_doc.js --all 1.2.1     # 两项都校验
 *
 * 退出码：0 = 一致；1 = 不一致或读取失败（上传脚本会据此拒绝上传）。
 */
const fs = require('fs')
const path = require('path')

const ROOT = path.resolve(__dirname, '..')
const DOC_PATH = path.join(ROOT, 'AI_DEPLOY_GUIDE.md')
const MAIN_PATH = path.join(ROOT, 'server', 'app', 'main.py')

const REQUIRED_KEYS = ['doc_version', 'server_version', 'miniprogram_version', 'updated']

/** 解析文档顶部的 <!-- ai-inbox-deploy-doc ... --> 标记块 */
function parseMarker(text) {
  const match = text.match(/<!--\s*ai-inbox-deploy-doc([\s\S]*?)-->/)
  if (!match) return null
  const marker = {}
  for (const line of match[1].split(/\r?\n/)) {
    const kv = line.match(/^\s*([a-z_]+)\s*:\s*(.+?)\s*$/)
    if (kv) marker[kv[1]] = kv[2]
  }
  return marker
}

/** 读取 server/app/main.py 里 FastAPI(...) 的 version */
function readServerVersion() {
  const src = fs.readFileSync(MAIN_PATH, 'utf-8')
  const match = src.match(/version\s*=\s*["']([\d.]+)["']/)
  return match ? match[1] : null
}

/**
 * @param {{ miniprogramVersion?: string, checkServer?: boolean }} opts
 * @returns {{ ok: boolean, errors: string[], marker: object|null }}
 */
function check(opts = {}) {
  const errors = []
  if (!fs.existsSync(DOC_PATH)) {
    return { ok: false, errors: ['部署文档不存在: ' + DOC_PATH], marker: null }
  }
  const marker = parseMarker(fs.readFileSync(DOC_PATH, 'utf-8'))
  if (!marker) {
    return {
      ok: false,
      errors: ['AI_DEPLOY_GUIDE.md 顶部缺少 <!-- ai-inbox-deploy-doc ... --> 版本标记'],
      marker: null,
    }
  }
  for (const key of REQUIRED_KEYS) {
    if (!marker[key]) errors.push('版本标记缺少字段: ' + key)
  }
  if (opts.miniprogramVersion && marker.miniprogram_version !== opts.miniprogramVersion) {
    errors.push(
      '小程序版本与部署文档不一致: 待上传=' +
        opts.miniprogramVersion +
        ' / 文档 miniprogram_version=' +
        marker.miniprogram_version +
        ' → 请先更新 AI_DEPLOY_GUIDE.md'
    )
  }
  if (opts.checkServer) {
    if (!fs.existsSync(MAIN_PATH)) {
      errors.push('找不到 server/app/main.py: ' + MAIN_PATH)
    } else {
      const actual = readServerVersion()
      if (!actual) {
        errors.push('无法从 server/app/main.py 解析 FastAPI version')
      } else if (marker.server_version !== actual) {
        errors.push(
          '后端版本与部署文档不一致: main.py=' +
            actual +
            ' / 文档 server_version=' +
            marker.server_version +
            ' → 请先更新 AI_DEPLOY_GUIDE.md'
        )
      }
    }
  }
  return { ok: errors.length === 0, errors, marker }
}

module.exports = { check, parseMarker, readServerVersion, DOC_PATH, MAIN_PATH }

if (require.main === module) {
  const args = process.argv.slice(2)
  const checkServer = args.includes('--all')
  const miniprogramVersion = args.find((a) => !a.startsWith('--'))
  const result = check({ miniprogramVersion, checkServer })
  if (!result.ok) {
    for (const e of result.errors) console.error('[PRECHECK_FAIL] ' + e)
    process.exit(1)
  }
  console.log('[DOC_OK] ' + JSON.stringify(result.marker))
}
