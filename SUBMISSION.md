# 素材检索与结果导出：交付说明

作者：韩圣益。使用 Codex 辅助实现与验证。

- 公开 Fork：https://github.com/wusuiling-if/AI-Engineer-Quiz
- 开发分支：`codex/asset-search-export`
- 最终 commit SHA 见交付邮件，可通过 `git rev-parse HEAD` 核对。
- 上游历史保留，最终提交信息见交付邮件。

## 一键验收

需要 Python 3.10+ 和 uv。在仓库根目录执行：

```bash
uv run --locked python scripts/acceptance.py
# 可选：保存 JSON 验收报告
uv run --locked python scripts/acceptance.py --report /tmp/keepstack-acceptance.json
```

脚本自动安装锁定的运行依赖，生成临时数据、启动本机服务、登录并执行 51 项 HTTP 检查，结束后清理。
无需手工启动应用、安装 pytest 或浏览器。通过返回 0，失败返回非零退出码。
检查包括四种排序下的跨页结果、全量 CSV 一致性、鉴权、特殊字符、非法分页、无标签导出及编辑后更新。
另有反向测试，在一次性源码副本中故意改变匹配总数，确认脚本能检出失败并清理资源。

## 页面运行与测试数据

```bash
git clone --branch codex/asset-search-export https://github.com/wusuiling-if/AI-Engineer-Quiz.git
cd AI-Engineer-Quiz
uv sync --python 3.12 --locked --extra dev
export KEEPSTACK_AI_ENABLED=false
export KEEPSTACK_OCR_ENABLED=false
uv run --no-sync python -m tests.catalog_data
uv run --no-sync python -m keepstack
```

打开 http://localhost:8000，以 `admin` / `admin` 登录。
生成器应在空数据目录中运行一次，默认写入被 Git 忽略的 `data/`；可用 `KEEPSTACK_DATA_DIR` 指定新目录。
生成 43 条合成图片素材、1 个集合；内容、标签、创建时间及匹配数量固定，UUID 按正常入库流程生成。
不下载外部素材，不提交数据库、上传文件、凭据或虚拟环境。

复现场景：搜索 `harbor`，集合选 `Harbor campaign`，类型选 `image`；
包含标签每行一个，输入 `approved`、`campaign`，排除标签输入 `internal`。
应有 37 条结果，每页 24 条。切换 Oldest / Newest 并翻页，CSV 应包含全部 37 条且顺序一致。
通过详情页修改标题、描述或标签后，下一次查询和导出读取更新后的数据。

## 自动化测试与实测结果

```bash
# 核心与 HTTP 测试；未安装 Playwright 时浏览器模块自动跳过
uv sync --locked --extra dev
KEEPSTACK_OCR_ENABLED=false uv run --no-sync python -m pytest -q

# 包含真实浏览器的完整测试集
uv sync --locked --extra dev --extra browser-test
uv run --no-sync python -m playwright install chromium
KEEPSTACK_OCR_ENABLED=false uv run --no-sync python -m pytest -q
```

Linux 可使用 `playwright install --with-deps chromium` 安装浏览器系统依赖。
已有 Chrome 时，可用 `KEEPSTACK_TEST_CHROME` 指定可执行文件路径。

2026-12-09 实测结果：

| 验证方式 | 结果 |
| --- | --- |
| macOS、Python 3.12.16、Chrome 158，完整测试集 | 43 passed、2 skipped，14.59 秒 |
| 干净源码副本，直接运行一键验收命令 | 51 项检查通过，14.254 秒（不含依赖安装） |
| GitHub Actions Ubuntu，Python 3.10 / 3.12 及独立 Chromium 任务 | 三个任务均通过 |

本地完整测试的两项跳过对应可选 OCR / CLIP 能力；未安装 Playwright 时，浏览器模块另行跳过。
测试使用临时数据目录，浏览器测试自行启动独立服务和浏览器配置。
除 API 正确性外，浏览器测试覆盖登录、筛选、翻页下载、编辑、排序重置、过期响应、失败重试和 390px 布局。
CI 的 Python 任务同时运行一键验收并上传 JSON 报告，见 [CI 运行记录](https://github.com/wusuiling-if/AI-Engineer-Quiz/actions)。
页面截图：[桌面](docs/screenshots/search-desktop.png)、[手机](docs/screenshots/search-mobile.png)。

## 主要实现与取舍

- 列表与导出共用参数化筛选逻辑，标签使用 EXISTS / NOT EXISTS，避免重复素材及筛选语义漂移。
  沿用现有 FTS 字段、分词和前缀查询；空白不限制关键词，只有标点的非空输入返回空结果。
- 时间排序使用 `(created_at, id)` 保证同时间结果稳定；有关键词时仍遵守所选排序。
  前端共用筛选状态，结合请求取消和序号校验，避免过期响应覆盖最新结果。
- CSV 沿用登录鉴权，导出全部匹配项。使用标准库 `csv`、UTF-8 BOM、CRLF，支持中文及逗号、引号、换行。
  列为 uuid、title、description、filename、media_type、tags、created_at；tags 是按名称排序的 JSON 数组字符串。
- 无新增运行依赖，Playwright 仅用于开发测试。保留现有技术栈，未引入任务队列或导出服务。
  详细决策见 [ADR-0006](docs/decisions/ADR-0006-search-export.md)。

## 限制及未完成项

题目要求的功能已实现，无已知的题内未完成项。以下边界保留：

- offset 分页及导出不提供跨请求快照；一致性按题目约定在数据不变时验证。
- CSV 在内存构建，未进行百万级数据压测；大规模生产导出需进一步评估流式文件或后台任务。
- 页面标签输入为每行一个名称，包含换行的标签需通过 API 使用。
- CSV 保留原字段内容，未中和公式前缀；不可信数据应在电子表格中按文本导入。
- 相对上游 API，列表及导出限定 `status=active`、`mode=keyword`，其他值返回 422；默认每页由 60 改为 24，可指定 1–200。
  语义搜索入口按题目范围隐藏，内部语义函数保留。
- 未验证 Safari、Firefox、真实移动设备或线上部署；手机布局通过 Chrome 390px 视口验证。
- 范围外已知问题：现有单素材原文件下载链接未携带 Bearer header；本题新增 CSV 下载使用鉴权 fetch。
