# AI 收件箱 · 协作与文档同步规则

本文件写给在**本仓库里工作的人与 AI 助手**。核心目标只有一个：
**代码改了什么，部署文档就必须同步改什么** —— 使用者要靠 `AI_DEPLOY_GUIDE.md` 让 AI 帮他部署。

## 1. 文档同步（强制）

只要改动命中以下任一项，**必须在同一次提交里**同步更新对应文档：

| 改动类型 | 必须更新的文档 |
|---|---|
| 新增 / 删除 / 改名接口 | `docs/API.md`、`AI_DEPLOY_GUIDE.md`（接口速查 + Agent 推送章节） |
| 新增 / 修改 `.env` 配置项 | `server/.env.example`、`AI_DEPLOY_GUIDE.md`（配置表） |
| 新增功能或行为口径变化 | `README.md`、`AI_DEPLOY_GUIDE.md`（功能一览 + 关键行为口径） |
| 数据库结构变化 | `AI_DEPLOY_GUIDE.md`（升级与迁移章节） |
| 部署方式 / 依赖版本变化 | `docs/DEPLOYMENT.md`、`AI_DEPLOY_GUIDE.md` |
| 版本号变化 | `AI_DEPLOY_GUIDE.md` 顶部版本标记 |

## 2. 版本标记（自动化校验的唯一依据）

`AI_DEPLOY_GUIDE.md` 顶部必须保留这段标记，且与实际版本一致：

```html
<!-- ai-inbox-deploy-doc
doc_version: 1.2.1
server_version: 1.2.0
miniprogram_version: 1.2.1
updated: 2026-12-09
-->
```

- `server_version` 对应 `server/app/main.py` 里 `FastAPI(..., version="x.y.z")`
- `miniprogram_version` 对应上传小程序时使用的版本号
- 改任一版本号，**先改这份文档再上传 / 发布**

## 3. 上传前校验

```bash
node scripts/check_deploy_doc.js --all <小程序版本号>
```

不通过（退出码 1）**不得上传小程序**，也不得发布后端。

## 4. 安全

- 绝不提交 `server/.env`、任何密钥、私钥或 `server/data/` 下的数据库文件。
- 日志与错误信息里不得打印 `AGENT_API_KEYS` / `ACCESS_PASSWORD` / `TOKEN_SECRET` / `KB_SYNC_API_KEY`。
- 改动自动清理逻辑时，必须保证「未读 / 收藏 / 知识库」的消息**永不被删除**。

## 5. 改动记录

每次功能变更在项目 `README.md` 追加一个带日期的小节，写清：改了什么、为什么、怎么验证的。
