# 迭代与发布

仓库是唯一版本源；本机安装目录只作为运行副本。

## 版本规则

`SKILL.md` 的 `version` 是发布版本，使用语义化版本：

- `1.0.x`：修正脚本、文档错字、兼容性问题
- `1.1.0`：新增站点模式、新增判断逻辑或下载策略
- `2.0.0`：改变工作流或输出契约

## 改动

1. 在仓库改 `SKILL.md`、`scripts/` 或 `references/`。
2. 同步更新 `SKILL.md` 的 `version`。
3. 本地校验：

```bash
python -m py_compile scripts/probe_url.py scripts/extract_candidates.py \
    scripts/sites/panasonic_models.py scripts/package_skill.py
python -m unittest discover -s tests -v
python scripts/package_skill.py
```

4. 用真实 URL 跑一次探针；至少覆盖一个 HTML 页面和一个直接文件，并确认 `--out` 的 `VERIFY` 为 `ok`、`BYTES` 与 `Content-Length` 一致。
5. 检查公开包无密钥、无本机绝对路径、无内部项目信息（含内部脚本名与台账文件名）。

## 发布

```bash
git add .
git commit -m "发布：vX.Y.Z <一句话>"
git tag -a vX.Y.Z -m "vX.Y.Z <一句话>"
git push origin main
git push origin vX.Y.Z
gh release create vX.Y.Z "dist/official-doc-download-X.Y.Z.zip" \
  --title "vX.Y.Z" --notes "<变更说明>"
```

发布前必须确认 `main` 干净，tag 未重复，且 **tag 指向 main 的最新提交**（`git rev-parse main` 与 `git rev-list -n1 vX.Y.Z` 一致）。若 tag 落在旧提交上，Release 附件会与仓库内容不符。

## 本机安装

用新 ZIP 在 WorkBuddy「技能 → 导入技能」覆盖安装，或把仓库内容同步到：

```text
~/.workbuddy/skills/official-doc-download/
```

安装后确认 `SKILL.md` 哈希与仓库一致。

## 不做的事

- 不在本机安装目录直接做长期改动。
- 不把 SkillHub 发布写进本流程；需要时单独处理实名、Token 和审核。
- 不把带内部路径、密钥、客户信息的版本推到公开仓库。
