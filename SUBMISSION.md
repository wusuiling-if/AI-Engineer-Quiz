# 素材检索与结果导出：交付说明

作者：韩圣益。使用 Codex 辅助实现与验证。

- 公开 Fork：https://github.com/wusuiling-if/AI-Engineer-Quiz
- 开发分支：`codex/asset-search-export`
- 起点：`3aa137ccde6f981981582f6f71b81448c72a9dab`，完整保留上游历史。
- 已验证代码与测试版本 SHA：`040c8f3eb7049a8a3b5de39db3414b99a3772299`（含一键验收及反向验证）。
- 分支最终 SHA：运行 `git rev-parse HEAD`；邮件提供完整值。该文件后续文档提交不改变已验证代码与测试。上游历史保留，最终提交信息见交付邮件。

## 运行与数据生成

需要 Python 3.10+，推荐 Python 3.12 和 uv。无前端构建、模型服务或外部 API。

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
`tests.catalog_data` 应在空的数据目录运行一次；默认写入被 Git 忽略的 `data/`。
也可用 `KEEPSTACK_DATA_DIR=/tmp/keepstack-demo-new` 指定新的目录。
生成 43 条合成图片素材、1 个集合，不下载素材，不需要提交数据库或文件。
素材内容、标签、创建时间和匹配数量固定；UUID 按正常入库流程生成。
原有 `python -m keepstack seed` 仍可使用，但它不是本题的验收数据集。

复现场景：搜索 `harbor`，集合选 `Harbor campaign`，类型选 `image`；
包含标签每行一个，输入 `approved`、`campaign`；排除输入 `internal`。
应有 37 条结果，页面每页 24 条。切换 Oldest / Newest、翻页，再导出，应下载全部 37 条。
修改标题、描述或标签后列表会刷新，下一次查询和导出读取最新数据。

## 一键验收（推荐评审入口）

完成克隆后，在仓库根目录运行：

```bash
uv run --locked python scripts/acceptance.py
# 可选：保存机器可读结果，失败同样会输出报告
uv run --locked python scripts/acceptance.py --report /tmp/keepstack-acceptance.json
```

该命令自动安装锁定的运行依赖，不需要 pytest、浏览器或手工启动应用。
生成临时数据、启动独立本机 HTTP 服务、登录、执行 51 项检查，再清理服务与数据。
四种排序均逐页查询并核对完整 CSV；还检查特殊字符、鉴权、非法分页、无标签导出和编辑后更新。
通过返回 0，失败返回非零；不会使用已有数据目录或继承用户的 AI／管理员配置。
不覆盖页面交互，页面由下述独立 Playwright 测试验证。
CI 的 Python 3.10 / 3.12 任务也运行此入口并上传 JSON 结果 artifact。
新增反向测试故意损坏一次性源码副本中的总数，确认脚本能检出失败并清理。

## 自动化验证

```bash
# 核心和 HTTP 验收测试；未安装 Playwright 时浏览器模块自动跳过
uv run --no-sync python -m pytest -q

# 可选真实浏览器测试（额外依赖仅用于开发）
uv sync --locked --extra dev --extra browser-test
uv run --no-sync python -m playwright install chromium
uv run --no-sync python -m pytest tests/test_search_ui.py -q
```

Linux 首次安装浏览器可使用 `playwright install --with-deps chromium`。
已有 Chrome 时可用 `KEEPSTACK_TEST_CHROME` 指定可执行文件路径，省去 Chromium 下载。
测试始终使用临时数据目录；浏览器测试自行启动独立本地服务和无头浏览器配置。
不连接用户的现有浏览器或数据库。

2026-12-09 实测：

| 环境与方式 | 结果 |
| --- | --- |
| macOS、Python 3.12.16，独立干净源码副本，`uv sync --locked --extra dev` | 36 passed、3 skipped，11.51 秒 |
| macOS、Python 3.12.16、Chrome 158，初版完整测试集 | 38 passed、2 skipped，10.60 秒 |
| 同上，补充无标签导出及 name / largest 排序回归后的完整测试集 | 41 passed、2 skipped，11.74 秒 |
| 同上，增加验收脚本隔离／损坏实现反向测试后的完整测试集 | 43 passed、2 skipped，14.59 秒 |
| 无虚拟环境的独立源码副本，直接运行一键验收命令 | 51 checks 通过，14.254 秒（不含依赖安装） |
| GitHub Actions Ubuntu，Python 3.10 / 3.12，及独立 Chromium 浏览器任务 | 三个任务均成功 |

干净环境跳过 Playwright 模块及未安装的 OCR / CLIP；完整本地测试仅跳过 OCR / CLIP。
保留上游 FastAPI startup 和 Starlette/httpx 的弃用提示，没有因此忽略测试失败。
CI 证据：[运行 48319674658](https://github.com/wusuiling-if/AI-Engineer-Quiz/actions/runs/48319674658)，
对应实现提交 `2420ee1cbd6a66703cd2075c4fd58392d9b60591`；后续提交补充本说明。

覆盖包括：多条件交集、全部包含／任一排除、重复与冲突标签、完整特殊标签名、active 限制、
同时间跨页稳定性、升降序、name / largest 的同名／同大小跨页排序、无标签上传后导出 `tags=[]`、
越界与非法分页、全量导出顺序与列表一致、中文／逗号／引号／换行、
空 CSV 表头、未登录拒绝访问，以及通过真实 HTTP 编辑后 FTS 与标签筛选更新。
浏览器验证登录、筛选、第二页下载、排序重置、标题／描述／标签修改、旧响应竞态、
加载失败重试、导出失败提示、零结果下载和 390px 手机布局。
截图：[桌面](docs/screenshots/search-desktop.png)、[手机](docs/screenshots/search-mobile.png)。

## 实现与取舍

- `keepstack/search.py`：列表和导出共用参数化筛选构造器；EXISTS 避免重复行和原 JOIN 参数错位。
  沿用 FTS 字段、porter unicode61 分词与前缀查询；空白不限制，只有标点的非空输入返回空结果。
- 时间排序使用 `(created_at, id)`，同方向排列，关键词不再强制覆盖排序。分页参数非法返回 422。
- `GET /api/assets/export.csv` 与列表使用相同筛选参数和鉴权，忽略分页参数，始终导出全部匹配项。
  `include_tags` / `exclude_tags` 使用重复查询参数；兼容原单个 `tag` 参数。
- CSV 使用标准库 `csv`、UTF-8 BOM、CRLF；列为 uuid、title、description、filename、media_type、tags、created_at。
  tags 是按名称排序的 JSON 字符串数组，作为一个 CSV 单元格，例如 `["approved", "campaign"]`。
- 前端共用筛选状态和参数序列化，修改条件立即使旧请求失效；取消请求并用序号防止过期响应覆盖。
  选项数量明确标为目录总数，匹配总数单独显示。空、加载及失败状态会清除旧卡片。
- 修复原 JSON 请求缺少 POST 方法导致登录／添加标签失败的问题；标签变动后刷新列表。
- 无新增运行依赖。Playwright 是可选开发依赖；`uv.lock` 提供已实测版本。
  详细决策见 [ADR-0006](docs/decisions/ADR-0006-search-export.md)。

## 限制及未完成项

题目要求的功能已实现，无已知的题内未完成项。以下边界未扩展：

- offset 分页和跨请求导出不提供快照；并发修改时不保证跨页／跨请求一致性，符合题目约定。
- CSV 响应在内存构建；未进行百万级数据压测，生产级大导出需要流式临时文件或后台任务。
- 标签编辑为每行一个完整名称；标签包含换行时需通过 API 使用，页面没有专门的转义输入。
- CSV 保留原字段内容，没有修改以 `=` 等字符开头的值；不可信数据应在电子表格中按文本导入。
- 上游 API 兼容性收窄：列表和导出限定 `status=active`、`mode=keyword`，其他值返回 422；
  列表默认每页从 60 改为 24（仍可指定 1–200）。语义搜索入口隐藏，内部语义函数保留供上游测试。
- 未验证 Safari、Firefox、真实移动设备或线上部署；手机布局是在 Chrome 390px 视口验证。
- 上游单素材原文件下载链接没有携带 Bearer header，未在本题范围修复；新增 CSV 下载使用鉴权 fetch。
