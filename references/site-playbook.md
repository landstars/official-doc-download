# 官网资料下载战术手册

## 1. 先判断资料类型

| 类型 | 典型入口 | 首选路径 |
|---|---|---|
| Datasheet / app note | 产品页 → Documents / Technical Documents | 页面直链或文档列表接口 |
| 标准 | 标准机构产品页 | 官方 PDF 直链；付费标准不绕 |
| 选型表 | Products → Parametric search / Selection guide | 官方 CSV/XLSX 下载或参数接口 |
| 参考设计 | 开发板/参考设计页 | 整包 zip、Gerber、BOM |
| 软件/工具 | Support → Software | 登录后下载；不抓取需授权的文件 |

先记下目标：厂商、文档号、标题、版本、语言、文件类型。没有文档号时，用产品型号 + `site:vendor.com filetype:pdf` 定位，但最终必须回到厂商页面确认版本。

## 2. 页面类型与判断

### A. 静态直链

特征：HTML 里直接出现 `.pdf` / `.zip` / `.csv`。

做法：
1. `probe_url.py <页面>` 看 `CANDIDATE`。
2. 对候选文件逐个 `probe_url.py <文件> --referer <页面>`。
3. 检查 `Content-Disposition` 和文件魔数。

### B. CMS 文档列表接口

特征：文档列表由 JSON 接口提供，页面只是壳；常见路径含 `/api/`、`/rest/`、`/document/`、`/search`。

做法：
1. 浏览器 Network 面板筛 XHR/Fetch，刷新文档区。
2. 找返回文档数组的请求，记录 URL、方法、必要 header。
3. 用 `probe_url.py` 或最小 Python 请求复现。
4. 分页字段要看 `total` / `count` / `offset`，不要假定每页 10 条就是全量。

### C. Next.js / React SPA

特征：HTML 含 `__NEXT_DATA__`，或内容在 `self.__next_f`、`__NUXT__` 等脚本里。

做法：
1. `probe_url.py` 会打印 `NEXT_DATA yes/no`。
2. 保存页面：`probe_url.py <页面> --out page.html`。
3. 搜 `__NEXT_DATA__` 后的 JSON，找 `document`、`download`、`asset`、`file`、`url`、`endpoint`。
4. 找 `script src` 里的 API 基址或搜索服务配置。
5. 若数据来自第三方搜索（如 Coveo），不要把它当普通分页；先看单次返回上限和分面字段。

### D. JS 客户端导出

特征：按钮叫 Download CSV/Excel，但 Network 没有文件请求，或文件只有当前页行数。

做法：
1. 对比页面 `totalCount` 与导出文件行数。
2. 如果导出只有前 N 行，找背后的查询接口或分面接口。
3. 没有分面时不要无限前缀递归；先设计可验证的拆分维度。

### E. 反爬 / 403 / WAF

特征：curl、urllib、headless Chrome 返回 403、空页、挑战页。

按顺序尝试，不要一上来就叫用户：
1. 完整浏览器头：UA、Accept、Accept-Language、Referer、Sec-Fetch-*。
2. 先访问产品页拿 cookie，再请求文件。
3. `curl --ssl-no-revoke`（Windows schannel 证书吊销问题）。
4. 搜索引擎 UA（部分厂商对 SEO 爬虫返回完整页）。
5. 真实 Edge 图形模式 + CDP，抓 Network / DOM。
6. 仍失败则记录状态码、响应头、页面截图需求，交给用户。

不要尝试绕过登录、付费墙、验证码或访问控制。

### F. 登录 / 会员 / 付费

直接停止自动抓取。记录：
- 需要的账号类型
- 是否可免费注册
- 是否有在线预览
- 是否可手动导出

把“账号/采购”交用户，不把“可能需要登录”当成“下载失败”。

### G. 服务端渲染列表 + 表单导出（POST 返回文件）

特征：列表是服务端渲染，DOM 里已有全量行；「下载选中项」按钮不是文件链接，而是一个 `<form>` 提交，服务端按提交的勾选项即时生成 CSV。常见于 Drupal 与老式 CMS 的选型检索页。

做法：
1. GET 列表页，取隐藏字段 `form_build_id`（每页各自不同）与每行复选框的 `name`/`value`。
2. 每页发一次 POST：把当页全部行按数组字段提交，附带 `form_id` 与按钮名 `op=<按钮文字>`。
3. 检查返回 `Content-Type` 是否为 `text/csv`、`application/vnd.ms-excel`，以及长度是否与行数相称。
4. 分页逐页导出，按首列（型号）去重合并。
5. 合并行数必须与页面声明的总数对账；不一致先换新会话重试一次，仍不符就不要写盘。
6. 每页选择上限（常见 100 条）是硬限制：一次 POST 拿不到超过当页的行数，调大 `per_page` 也绕不过去。

判据：`Content-Disposition` 有 `.csv` 文件名、返回体以 BOM 或表头开头，才算真拿到文件；返回 HTML 说明表单校验或会话过期，要重取 `form_build_id`。

## 3. 已见过的站点模式

| 站点/类型 | 现象 | 可用路径 |
|---|---|---|
| Littelfuse | Next.js + Coveo，CSV 按钮只出前 2,000 行 | 查 `__NEXT_DATA__` 的 `parametricTable`，找 Coveo 请求；单次上限 2,000，按 series 等分面拆 |
| MPS | 普通 UA 返回壳页 | 搜索引擎 UA + 遵守 robots 的 21 秒间隔，抓叶子分类内嵌 `productDataSet` |
| onsemi | 参数列表 JS 渲染，接口需 Referer | `POST /parametrics/open-search/data`，带 Referer；返回 HTML 表格，分类页取列名 |
| ST | 文档列表是 JSON grid | `/bin/st/selectors/cxst/.../{prmisID}.all.json`，注意 `427` 是 Technical Literature 行数而非全部 |
| TI | 下载按钮是 ag-Grid 客户端导出 | 找 `selectionmodel/api/gpn/result-list` 等官方接口，不点按钮硬导 |
| Akamai 403 | curl/headless 全挂 | Edge 图形模式 + CDP；仍不行则人工 |
| Samtec / TE | 页面改版或 403 | 先产品页，再 Support/Technical Resources；记录失效路径 |
| 松下 industrial.panasonic.cn | Drupal SSR 型号列表，每页上限 100 条；「下载一览表」是表单 POST，不是文件链接 | `scripts/sites/panasonic_models.py`：逐页取 `form_build_id` + 全选当页型号，POST `op=下载一览表` 取 CSV；停产表在 `/ea/eol/pt/<产品>/models`；行数不符会换会话重试一次 |
| 松下实测异常 | 首次试跑第 1 页返回 171 行（声明 100），复跑恢复 | 不要采信单次导出结果，必须对账；对不上先重试再判定 |

这些是线索，不是保证。每次仍以当前页面和响应为准。

## 4. 下载后的验证

1. 文件非 0 字节。
2. 魔数匹配：PDF `%PDF-`、ZIP `PK`、XLSX 是 ZIP 容器。
3. `Content-Type` 不是 `text/html` 登录页。
4. PDF 能提取标题或首页文本；扫描件允许无文字层，但要记录。
5. 计算 SHA-256，与索引/已有文件比对。
6. 选型表核对行数与页面总数；CSV/XLSX 表头与列数对得上。
7. 压缩包检查文件清单，防止只下了壳。

## 5. 记录模板

每次下载至少记录：

```text
目标：
官方页面：
最终文件 URL：
请求方法 / 必要 header：
HTTP 状态：
Content-Type：
文件大小：
SHA-256：
验证结果：
失败过的路径：
下一步：
```

失败路径也要记，避免下个会话重试同一面墙。

## 6. 什么时候让用户发截图

只在以下情况请求截图，并说明要看哪一块：

- 必须登录、付费或人工同意条款
- 页面是 Canvas/Flash/客户端插件，DOM 和 Network 都拿不到
- 文件只在 GUI 客户端里导出，且无命令行接口
- 反爬已尝试 3 种方法仍 403，且浏览器可见但自动化不可见
- 用户已经打开页面，截图能直接指出按钮/菜单/版本差异

请求时写清：页面 URL、要截的区域、需要的字段（按钮文字、文件行数、版本号），不要只说“发个截图”。
