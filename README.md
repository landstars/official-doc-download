# Official Doc Download

面向 WorkBuddy / Claude Code 等支持 `SKILL.md` 的 Agent：把“找官方 datasheet、app note、标准、选型表”从反复试错变成可复用流程。

它解决的不是“点下载按钮”，而是：

- 下载按钮不清楚、页面是 SPA、DOM 里没有文件链接
- 直接请求返回 403、空页或登录页 HTML
- CSV/Excel 按钮只导出当前页或前 2,000 行
- 每次都要重新判断站点结构，重复踩同一面墙
- 下载后不知道文件是否完整、是否真是 PDF

## 安装

### WorkBuddy

把本仓库打包成 ZIP（或直接下载 release 中的 ZIP），在 WorkBuddy 的「技能 → 导入技能」中上传。

### 手动安装

把整个目录放到：

```text
~/.workbuddy/skills/official-doc-download/
```

或项目级：

```text
<project>/.codebuddy/skills/official-doc-download/
```

## 使用

Agent 会在“官网下载、datasheet 找不到、403、下载按钮无反应、CSV 行数不对、SPA 文档页”等场景自动触发。

手动探针：

```bash
python scripts/probe_url.py "https://vendor.example/document/123"
python scripts/probe_url.py "https://vendor.example/document/123" --referer "https://vendor.example/product"
python scripts/probe_url.py "https://vendor.example/document/123" --out inbox/source.pdf
python scripts/probe_url.py "https://vendor.example/document/123" --out inbox/source.pdf --json
python scripts/probe_url.py "https://vendor.example/api/search" --header "Accept: application/json"
python scripts/probe_url.py "https://vendor.example/product" --cookie "notice=accepted"
```

退出码：`0` 成功并校验通过、`2` 请求失败、`3` 已保存但校验不通过。`--json` 输出固定字段，便于批量脚本消费；`error_kind` 区分 `blocked` / `not_found` / `http_error` / `server_error` / `tls_error` / `network_error`。

`--cookie` 只用于「公开但需接受条款」的页面，登录态与付费墙一律停手。`--insecure` 仅用于排除本机 CA 证书链问题，不是用来绕过站点限制。

保存 HTML 后提取候选：

```bash
python scripts/probe_url.py "https://vendor.example/product" --out page.html
python scripts/extract_candidates.py page.html --base "https://vendor.example/product"
```

## 流程

```text
定义目标
  ↓
找官方入口（产品页 / Support / 文档搜索 / sitemap）
  ↓
判断页面类型（静态直链 / API / SPA / 客户端导出 / 反爬 / 登录）
  ↓
URL 探针（状态、类型、长度、候选链接）
  ↓
按类型取数
  ↓
降级：完整头 → cookie → SSL → 搜索引擎 UA → Edge+CDP
  ↓
校验：魔数 / 哈希 / 行数 / 页面总数
  ↓
记录下载配方（含失败路径）
```

细节和站点模式见 [`references/site-playbook.md`](references/site-playbook.md)。

## 边界

- 只处理公开、可合法获取的官方资料。
- 不绕过登录、付费墙、验证码或访问控制。
- 需要账号、采购或 GUI 客户端时，停止自动抓取并记录。
- 不保证所有厂商站点可用；站点改版后需要更新配方。

## 文件

```text
SKILL.md
scripts/probe_url.py             # 单 URL 探针 + 可选下载 + 字节对账 + SHA-256
scripts/extract_candidates.py    # 从 HTML 提取文档/API 候选
scripts/sites/panasonic_models.py # 松下型号页选型表导出（表单 POST + 对账）
scripts/package_skill.py         # 打包成可导入 ZIP
references/site-playbook.md      # 页面类型、降级顺序、站点模式
tests/                           # 离线回归测试（本地 HTTP 服务，不联网）
```

## 迭代与发布

版本以 `SKILL.md` 的 `version` 为准；仓库是唯一版本源。改完先校验、打包，再打 tag 和 Release，最后覆盖安装本机技能。流程见 [`RELEASING.md`](RELEASING.md)。

```bash
python scripts/package_skill.py
```

## 版本

- `1.2.0`：新增「服务端表单导出」站点模式与松下工业（CN）适配器 `scripts/sites/panasonic_models.py`（逐页 POST 导出选型表、行数与页面总数对账、对不上换会话重试一次），补对应离线测试。
- `1.1.0`：修复 `--out` 只保存前 64 KB 的截断缺陷，增加字节数对账与 `--json`、`--header`、`--cookie`、`--insecure`，`error_kind` 区分 WAF 挑战页与 404，补离线回归测试。
- `1.0.0`：首个公开版。覆盖官方入口、静态/API/SPA、403 降级、下载校验与配方记录。

## License

MIT
