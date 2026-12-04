---
name: official-doc-download
slug: official-doc-download
displayName: 官方资料检索与下载
version: 1.2.0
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
| 点下载后浏览器直接存文件，Network 里是 POST | 服务端导出（表单 POST） | 逐页复现 POST 字段，导出上限 = 当页选择数 |
| curl 403、页面空、挑战页 | 反爬/WAF | 按降级顺序处理 |
| 必须登录或付费 | 受限 | 停止自动抓取，记录后交用户 |

详细战术与站点样例见 `references/site-playbook.md`。遇到不确定的站点先读该文件，不要盲试。

### 4. 先探针，不先下载

```bash
python scripts/probe_url.py "https://vendor.example/document/123"
python scripts/probe_url.py "https://vendor.example/document/123" --referer "https://vendor.example/product"
python scripts/probe_url.py "https://vendor.example/document/123" --out inbox/source.pdf
python scripts/probe_url.py "https://vendor.example/document/123" --out inbox/source.pdf --json
python scripts/probe_url.py "https://vendor.example/api/search" --header "Accept: application/json"
python scripts/probe_url.py "https://vendor.example/product" --cookie "notice=accepted"
python scripts/probe_url.py "https://vendor.example/document/123" --insecure
```

探针会输出 HTTP 状态、最终 URL、Content-Type、长度、Content-Disposition、检测到的文件类型、HTML 标题、`__NEXT_DATA__` 标记和候选链接。

**退出码**：`0` 成功且已保存文件校验通过；`2` 请求失败（HTTP / TLS / 网络）；`3` 文件已保存但校验不通过（空文件或字节不符）。批量脚本按这三类分流，不要只看 `0/非 0`。

**错误分类**（`ERROR_KIND` / JSON 的 `error_kind`）：

| 值 | 含义 | 下一步 |
|---|---|---|
| `blocked` | WAF / 挑战页（403、429、503 或 `cf-mitigated`、挑战页文案） | 按降级顺序处理，不要判为文件不存在 |
| `not_found` | 404 / 410 | 换文档号或回到产品页重新定位 |
| `http_error` | 其他 4xx | 看响应头，多半是参数或 header 问题 |
| `server_error` | 5xx | 稍后重试，记录时间 |
| `tls_error` | 证书链校验失败 | 本机 CA 库问题，不是站点问题；用 `--insecure` 复现，不要当成站点挂了 |
| `network_error` | DNS / 连接失败 | 查网络与域名 |

`--cookie` 只用于「公开但需点击接受条款」的页面；登录态、付费墙一律停手，不要用 cookie 借会话。

**JSON 输出**（`--json`）字段固定为：`schema_version / url / final_url / status / content_type / content_length / content_disposition / detected_type / title / next_data / script_count / candidates / saved / bytes / sha256 / verification / error_kind / error / headers`。`verification` 含 `status / reason / bytes / declared_bytes / bytes_match / truncated`，`reason` 取 `size_ok`、`size_unverified`、`bytes_mismatch`、`truncated_response`、`empty_file`。字段只增不改，改名必须升 major。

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
- **服务端导出**：按钮提交表单、服务端即时生成文件时（常见 Drupal 列表），取隐藏字段 `form_build_id` 与行选择字段，逐页 POST；导出只含当页所选，行数必须与页面总数对账。带站点适配器的见 `scripts/sites/`。
- **反爬**：按「`--header` 补全头 → `--cookie` 过条款页 → `--insecure` 排除本机 CA → 搜索引擎 UA → Edge+CDP」顺序降级；每步记录 `error_kind`。
- **登录/付费**：停止；记录账号、采购或人工导出需求。

### 6. 下载后必须验证

至少检查：

1. 文件大小 > 0
2. 字节数对账：已写字节 == `Content-Length`；不一致按截断处理（`VERIFY failed bytes_mismatch`），不重试前先换路径
3. 魔数匹配：PDF `%PDF-`、ZIP `PK`、XLSX 为 ZIP 容器
4. `Content-Type` 不是登录页 HTML
5. SHA-256 已计算（注意口径：这是「本机已保存字节」的哈希，不是厂商公布的哈希）
6. PDF 能打开，标题/首页文本与目标一致；扫描件记录“无文字层”
7. 选型表行数与页面总数对账
8. 压缩包列出文件清单

不通过就标记失败，不把 HTML 登录页改名成 PDF。**魔数只能证明文件开头对**：64 KB 的 PDF 片段同样以 `%PDF-` 开头，所以字节对账不可省。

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

- 下载前先查本项目已有的资料清单，避免重复下载。
- 下载脚本只负责取文件与校验，不改索引、不改台账；命名、分类、写索引交给使用方自己的入库流程。
- 选型表走表格 ETL 入本地库，PDF 走文本提取；两者都先过第 6 步校验。
- 批量下载前后各记一次清单快照，差异逐条解释。

## 资源

- `scripts/probe_url.py`：单 URL 探针，识别类型与错误分类，可保存文件、对账字节数并算 SHA-256。
- `scripts/extract_candidates.py`：从保存的 HTML 提取文档链接、脚本和 API 候选。
- `scripts/sites/panasonic_models.py`：松下工业（CN）型号页选型表导出，逐页表单 POST + 行数对账 + 失败重试。
- `scripts/package_skill.py`：打成 WorkBuddy 可导入的 ZIP。
- `references/site-playbook.md`：静态站、CMS、SPA、客户端导出、服务端表单导出、反爬、登录站的判断与处置，以及已见过的站点模式。
- `tests/`：离线回归测试，用本地 HTTP 服务覆盖大文件完整性、登录页 HTML、Next.js 页、空文件、截断响应、挑战页、404，以及松下导出与对账重试。
