---
name: official-doc-download
slug: official-doc-download
displayName: 官方资料检索与下载
version: 1.0.0
summary: 定位、探测并下载公开的厂商文档，处理 SPA、API、403 与不完整导出。
license: MIT
description: This skill should be used when locating, probing, or downloading public official documents (datasheets, app notes, standards, selection tables, reference designs) from vendor or standards-body websites. Trigger it when a download button is unclear, a page is SPA-rendered, a direct link returns 403/HTML, a CSV only contains partial rows, or a repeatable download recipe is needed. It covers official source discovery, static/API/SPA classification, request probing, browser fallback, file validation, naming, and handoff to the knowledge base.
agent_created: true
---

# Official Doc Download

## 目的

把“找官方资料”从反复试错变成可复用流程：先定位官方入口，再判断页面类型，能直链就直链，能调接口就调接口，必须浏览器才降级，最后校验并写清下载配方。

**边界**：只处理公开、可合法获取的官方资料。不绕过登录、付费墙、验证码或访问控制；需要账号或采购时，记录状态并交用户。

## 工作流

### 1. 定义目标

先写清五项：厂商、文档号或标题、版本、语言、文件类型。缺文档号时用产品型号 + 官方域名定位，最终必须回到厂商页面确认版本。

### 2. 找官方入口

按优先级：

1. 厂商产品页 → Documents / Technical Documents / Support
2. 厂商文档搜索页或下载中心
3. 标准机构产品页
4. 官方 sitemap.xml / robots.txt / 文档 CDN
5. 最后才用搜索引擎，并要求结果落在官方域名

不要用第三方转载页替代原厂文件；转载页只能作为线索。

### 3. 判断页面类型

| 现象 | 判断 | 首选动作 |
|---|---|---|
| HTML 里直接有 `.pdf/.zip/.csv` | 静态直链 | 探针候选链接 |
| 文档列表由 XHR/Fetch 返回 | CMS/API | 抓接口、记录 header |
| 页面含 `__NEXT_DATA__` 或内容在 script | Next.js/SPA | 查内嵌 JSON 和 API |
| 下载按钮只导出当前页 | 客户端导出 | 找背后查询接口/分面 |
| curl 403、页面空、挑战页 | 反爬/WAF | 按降级顺序处理 |
| 必须登录或付费 | 受限 | 停止自动抓取，记录后交用户 |

详细战术与站点样例见 `references/site-playbook.md`。遇到不确定的站点先读该文件，不要盲试。

### 4. 先探针，不先下载

```bash
python scripts/probe_url.py "https://vendor.example/document/123"
python scripts/probe_url.py "https://vendor.example/document/123" --referer "https://vendor.example/product"
python scripts/probe_url.py "https://vendor.example/document/123" --out inbox/source.pdf
```

探针会输出 HTTP 状态、最终 URL、Content-Type、长度、Content-Disposition、检测到的文件类型、HTML 标题、`__NEXT_DATA__` 标记和候选链接。

若返回 HTML：

```bash
python scripts/probe_url.py "https://vendor.example/product" --out page.html
python scripts/extract_candidates.py page.html --base "https://vendor.example/product"
```

先看候选链接、脚本和 API 线索，再决定下一步。

### 5. 按页面类型取数

- **直链**：带 referer 直接下载；检查状态码和文件魔数。
- **API**：在浏览器 Network 里找返回文档数组的请求，记录 URL、方法、必要 header、分页字段；用最小请求复现。
- **SPA**：找 `__NEXT_DATA__` 或 script 里的 JSON，定位数据源；不要只看渲染后的 DOM。
- **客户端导出**：对比页面总数与导出文件行数；不足就找查询接口或分面。
- **反爬**：按“完整头 → cookie → SSL 关闭吊销 → 搜索引擎 UA → Edge+CDP”顺序降级；每步记录结果。
- **登录/付费**：停止；记录账号、采购或人工导出需求。

### 6. 下载后必须验证

至少检查：

1. 文件大小 > 0
2. 魔数匹配：PDF `%PDF-`、ZIP `PK`、XLSX 为 ZIP 容器
3. `Content-Type` 不是登录页 HTML
4. SHA-256 已计算
5. PDF 能打开，标题/首页文本与目标一致；扫描件记录“无文字层”
6. 选型表行数与页面总数对账
7. 压缩包列出文件清单

不通过就标记失败，不把 HTML 登录页改名成 PDF。

### 7. 记录下载配方

每次至少写：

```text
目标 / 官方页面 / 最终文件 URL / 请求方法与 header /
HTTP 状态 / Content-Type / 大小 / SHA-256 / 验证结果 /
失败路径 / 下一步
```

配方写入项目 `sources/` 或下载日志；失败路径同样要写，避免下次重试。

## 停止与求助

- 同一路径连续失败 2 次，或 10 分钟没有可验证进展：换路径，不继续加预算。
- 已试 3 种自动化方法仍 403：请求用户截图或人工下载。
- 需要登录、付费、验证码、GUI 客户端：直接交用户，不尝试绕过。
- 请求截图时必须写清：页面 URL、要截的区域、要看的字段（按钮文字/行数/版本号）。

## 与其他流程的衔接

- 下载前先查知识库 `sources/P0-P1清单.md`，避免重复下载。
- 下载后交 `ingest.py` 命名、分类、写索引；不让下载脚本直接改 `index.tsv`。
- 选型表走 ETL 入 `parts.db`，PDF 走 `pdf_text.py` 提取。
- 任何批量下载前后跑 `audit.py`，差异逐条解释。

## 资源

- `scripts/probe_url.py`：单 URL 探针，识别类型、候选链接，可保存文件并算 SHA-256。
- `scripts/extract_candidates.py`：从保存的 HTML 提取文档链接、脚本和 API 候选。
- `references/site-playbook.md`：静态站、CMS、SPA、客户端导出、反爬、登录站的判断与处置，以及已见过的站点模式。
