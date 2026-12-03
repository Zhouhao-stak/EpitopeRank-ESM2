# 项目清理记录（2026-12-02）

测试代码统一收纳在 `history/tests/`，基准评估在 `history/benchmarks/`，合规评估在 `history/assessment/`，既有 BRCA 结果在 `history/brca_30pairs_results/`。这些资料不进入桌面安装包或 Docker 镜像。

`cleanup-manifest.json` 记录本次迁移和删除的生成物路径、文件数和字节数。删除的是可重建的覆盖率报告、缓存、打包中间产物、重复单文件 EXE 和发布 ZIP；保留默认 portable 桌面版本及其依赖、运行数据库、配置、示例和训练脚本。

运行回归：`python -m pytest history/tests -o addopts=''`。测试仍是维护工具，迁移不代表测试通过或可以省略回归。

后端清理：移除没有界面调用的项目云端上传路由 `/api/projects/{project_id}/upload`；通用上传工具继续保留供显式集成使用。开发遗留路由（skills、MCP、plan、understand 等）此前已经移除，保留其 404 回归。分析和导出接口有业务引用，继续保留。

前端清理：移除已不存在后端和 DOM 控件的 MCP 控制台脚本、样式及设置页加载调用，避免进入设置页时发生空节点异常；移除空动画函数及无效调用。现有路由清单见 `routes.json`。

字体说明见 `docs/FONTS.md`。函数中文备注仅针对本项目维护的源码；第三方压缩代码、依赖环境和归档原始资料不批量改写。

另清理两个已损坏且可重建的 Python 环境：`.venv/` 和 `packaging/build-env/`。维护前需重新创建环境并安装 `requirements-dev.txt`；打包前安装 PyInstaller 和桌面依赖。`.pytest_cache/` 受文件系统权限限制未清理。

本次删除生成物共 2,406,939,760 字节（约 2.24 GiB），迁移历史资料不计入释放空间。

验证：26 项测试通过（字体打包边界、设置页无失效调用、开发路由 404、本机访问限制、目录穿越拦截、前端语法）。125 个业务/部署/训练 Python 源文件通过语法解析；6 个内联脚本通过 Node 语法检查。未运行完整回归、未重建 EXE、未进行浏览器视觉验收。临时验证依赖已删除。

## 单文件重新构建

按用户要求删除 `dist/EpitopeRank-Desktop-ESM2-portable/`，新建 `dist/EpitopeRank-Desktop-ESM2.exe`。构建详情、大小与 SHA-256 见 `onefile-build.json`，依赖版本见 `onefile-build-dependencies.txt`，冻结后端验证结果见 `frozen-build-smoke.json`。27 项相关测试通过，成品内嵌资源检查通过，未嵌入私有 `.env`。未进行桌面 GUI 视觉测试。
