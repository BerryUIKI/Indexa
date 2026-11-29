# Indexa 现有代码库复用审计报告

- **审计日期**：2026-11-29
- **审计角色**：Senior Software Architect / Codebase Auditor
- **审计对象**：OmniGraph、Omera、AI-Studio、MediaArchiving、BerryAI、tcm-retrieval-bench
- **审计性质**：只读（Read-only），未修改、删除或重命名任何被审计仓库

---

## 0. 审计范围、方法与限制

### 0.1 审计源

本地 `F:\dev` 为外接开发盘，审计时未挂载（系统仅存在 C:、D: 两块物理磁盘）。经确认后，审计以各仓库 GitHub `origin` 的默认分支 HEAD 为准，浅克隆至临时目录读取，未写入项目目录。

| 仓库 | 审计快照 commit | 快照时间 | 备注 |
|---|---|---|---|
| OmniGraph | `ea93d85` | 2026-09-03 | `main`；GitHub 最近 push 2026-09-03 |
| Omera | `8bdd80e` | 2026-11-03 | `main`；仓库其他分支活动至 2026-11-28 |
| AI-Studio | `cf8e3d7` | 2026-11-29 | `main` |
| MediaArchiving | `3190780` | 2026-11-19 | `main` |
| BerryAI | `9fefcd43` | 2026-11-01 | `dev` |
| tcm-retrieval-bench | `1da5621` | 2026-09-22 | `main` |

### 0.2 方法与判定标准

- 逐文件核对源码、依赖清单（`Cargo.toml` / `package.json` / `requirements.txt`）、数据库 schema、测试目录、CI 工作流、许可证文件。
- **不采信 README 自述**；README 与代码冲突处单独标注。
- 能力状态定义：
  - ✅ **完整实现**：存在生产调用路径，非占位，有测试或明确运行入口
  - 🟡 **部分实现**：可用但范围受限（仅特定文件类型 / 仅服务端 / 缺关键环节 / 测试薄弱）
  - ⛔ **骨架或占位**：只有类型、接口、脚手架
  - ❌ **未实现 / 未发现**：仓库内无对应实现

### 0.3 审计限制（必须知悉）

1. **未覆盖本地未推送改动**。GitHub HEAD 与 `F:\dev` 本地副本可能不一致；本地未提交的实验代码不在本次结论内。
2. **浅克隆无提交历史全貌**，提交数来自 GitHub API；无法评估分支演进与回滚成本。
3. **未运行任何仓库**（只读审计），结论基于静态阅读；"完整实现"不等于"已验证可运行"。
4. 本次未审计各仓库的第三方依赖全量闭包，仅对关键依赖与许可证风险点做了定向核查。

---

## 1. 执行摘要

### 1.1 一句话结论

**Indexa 应当新建仓库并做"少量代码复用 + 大量设计借鉴"，而不是从任何一个现有仓库派生。** 现有六个仓库中，没有一个具备 Indexa 目标架构所需的"文档 RAG 引擎"；唯一实现了完整混合检索的是 OmniGraph，但其相关代码位于 **AFFiNE 企业版（EE）目录**，并依赖 **AGPL-3.0** 与**无许可证** crate，**不可复用**。

### 1.2 关键发现

**发现一：目标检索栈在现有仓库中几乎不存在。**
全量检索六个仓库后：

| 目标技术 | 出现情况 |
|---|---|
| Qdrant | **0 处**（全部文件类型） |
| LlamaIndex | **0 处** |
| BGE-M3 | **0 处** |
| BGE-Reranker | 仅 OmniGraph 引用 Cloudflare 托管的 `@cf/baai/bge-reranker-base`（云端模型，非本地 v2-m3） |
| sqlite-vec | **0 处** |
| pgvector | 仅 OmniGraph（30 个文件） |
| Rerank | 仅 OmniGraph（36 个文件） |
| BM25 | 仅 OmniGraph、tcm-retrieval-bench |
| Hybrid | 仅 OmniGraph（真实 RRF 融合） |

也就是说，Indexa 的检索内核（BGE-M3 稠密+稀疏、Qdrant、本地重排、混合检索）**基本需要从零构建**，现有仓库只能提供设计与评估参考。

**发现二：唯一完整的 RAG 实现存在双重许可证障碍。**
OmniGraph 的混合检索位于 `packages/backend/server/src/plugins/copilot/`，该目录受 **AFFiNE Enterprise Edition License** 约束（禁止无订阅的生产使用、禁止再分发）；其检索与 LLM 依赖 `memory-indexer`、`llm_adapter` 在 `deny.toml` 中被显式允许为 **AGPL-3.0**，且 `safefetch` 上游**无许可证声明**。任何代码级复用都会同时引入 EE 与 AGPL 的双重约束。

**发现三：与 Indexa 桌面栈真正同构的是 Omera。**
Omera 为 Tauri 2 + Vue 3 + Rust + SQLite，Apache-2.0，728 次提交、108 stars、三平台 CI、113 个测试文件。其文件扫描、增量索引、SHA-256 去重、文件监听日志、SQLite 迁移纪律、ONNX 本地推理（CLIP/WD14）均可作为**高质量参考**。但其业务逻辑全部在 Rust，且只处理图片，不含文档解析、全文检索、混合检索。

**发现四：AI-Studio 提供了最成熟的"桌面壳 + 本地 Python 服务"运行范式。**
AI-Studio 为 FastAPI + Tauri 2（React）+ Rust launcher/desktop-runtime，Apache-2.0，493 次提交。其 Rust `desktop-runtime` 实现了 Windows Job Object 进程归属、健康检查、优雅退出、单实例互斥；`backend/app/core/session.py` 实现了本地服务的**每次启动临时令牌 + Origin 白名单**。这两块与 Indexa 的"桌面端托管本地后端"需求高度吻合，且许可证干净，**是本次审计中唯一建议直接复用的代码**。

**发现五：其余三个仓库不具备代码复用价值（但仍有参考价值）。**
- **MediaArchiving**：3,124 行 Rust，仅 6 次提交，stage 2 明确未实现；其魔数探测 + 尺寸碰撞后哈希的去重策略值得借鉴，但代码为媒体归档 CLI，非知识库组件。
- **BerryAI**：DeepSeek Harness（MIT）的镜像/轻改分支，24,924 次提交、51 位贡献者均来自上游；领域是编码 Agent Harness，技术栈为 Electron + Node，与 Tauri + Python + Vue 冲突。
- **tcm-retrieval-bench**：研究基准脚本，**无 LICENSE 文件**（默认保留所有权利），仅 1 次提交；BM25/稠密检索与 Recall/nDCG/MRR 指标可作**方法参考**，代码不可复用。

**发现六：没有任何一个仓库解决了"桌面 + 服务器双形态、单一业务逻辑"。**
- OmniGraph 维护两套实现（本地 nbstore + NestJS/Postgres 服务端），正是 Indexa 要避免的重复；
- Omera 仅有桌面端，`DatabaseDialect` 枚举（SQLite/MySQL/Postgres）**只有 SQLite 实现**，是"伪可移植"信号；
- AI-Studio 的 Python 后端可同时跑在本机与 Docker，是唯一接近"单一业务逻辑"的范式，但领域强耦合于图片生成。

这决定了 Indexa 的核心架构决策：**业务逻辑必须从一开始就只有一份**，且数据模型必须预留 `workspace_id`。

### 1.3 复用结论速览

| 仓库 | 总体建议 | 可复用代码 | 仅可参考 |
|---|---|---|---|
| OmniGraph | **仅参考（Avoid 代码复用）** | 无 | 混合检索 RRF、ACL 过滤、索引代际/租约 |
| Omera | **借鉴 + 选择性移植** | 无直接 Python 复用；设计可移植 | 扫描器、监听日志、SQLite 迁移、ONNX 推理 |
| AI-Studio | **复用基础设施代码** | `desktop-runtime`、`launcher`、`session.py`（Apache-2.0） | 进程监督、任务注册、Provider Broker |
| MediaArchiving | **仅参考** | 无 | 魔数探测、尺寸碰撞+BLAKE3 去重、可恢复扫描 |
| BerryAI | **不采用** | 无 | Provider-neutral LLM 服务、Job 抽象 |
| tcm-retrieval-bench | **仅参考** | 无（无许可证） | 检索评估指标与基准方法 |

---

## 2. 仓库清单（Repository Inventory）

### 2.1 OmniGraph

| 项 | 内容 |
|---|---|
| 定位 | AFFiNE / BlockSuite 衍生的"多模态知识库 + 无限画布" |
| 技术栈 | TypeScript 5/6、React 19、NestJS、Electron 39、Rust（NAPI-RS/UniFFI）、Tauri 2（原型）、PostgreSQL + pgvector、Redis + BullMQ |
| 规模 | 10,135 个受版本控制文件；5,845 `.ts`、1,126 `.tsx`、565 `.swift`、237 `.rs`；服务端 TS 约 64,230 行 |
| 提交 | **13 次**（AFFiNE 快照式导入，非长期演进项目）；0 star、0 fork |
| 结构 | `packages/backend/{server,native}`、`packages/frontend/{core,apps,component,...}`、`blocksuite/`、`tools/`、`tests/` |
| 入口 | 服务端 `packages/backend/server/src/index.ts`；桌面正式入口 `packages/frontend/apps/electron/`；Tauri 原型 `packages/frontend/apps/tauri/src-tauri/src/main.rs` |
| 数据库 | PostgreSQL + pgvector（Prisma 6）；Redis（BullMQ / socket.io adapter） |
| 构建 | pnpm workspaces + Turborepo + Cargo workspace；`.docker/dev/compose.yml.example`（postgres/redis/mailpit） |
| 测试 | 921 个测试相关文件（Vitest/Rust） |
| 许可证 | 根 LICENSE：MIT + **`packages/backend/server` 与 `packages/common/native` 为 AFFiNE EE License**；BlockSuite 为 MPL-2.0 |
| 主要风险 | EE 生产限制；`deny.toml` 放行 AGPL（`memory-indexer`、`llm_adapter`、`path-ext`）；`safefetch` 无许可证；13 次提交意味着上游同步成本极高 |

**README 与实现不符处**：README 宣称 "Desktop Client (Electron / Tauri)" 与 "High-Performance Rust Core"。实际 Tauri 应用仅 **351 行**（`commands.rs` 71 行 + `storage.rs` 249 行 + `lib.rs` 25 行 + `main.rs` 6 行），只有 7 个命令（`get_system_info`、`save_canvas_nodes`、`load_canvas_nodes`、`search_canvas_nodes`、`save_graph_links`、`get_all_graph_links`、`greet`），是一个 SQLite 图形节点存储原型；正式桌面端是 Electron。

### 2.2 Omera

| 项 | 内容 |
|---|---|
| 定位 | AI 生成图片的本地资产管理器与提示词工作室 |
| 技术栈 | Tauri 2、Vue 3.5、Vite 6、Rust 2021、SQLite（rusqlite bundled）、ONNX Runtime（`ort`）、`notify` 文件监听 |
| 规模 | 619 个文件；Rust 约 44,800 行、Vue 52 个；113 个测试相关文件 |
| 提交 | **728 次**，2 位贡献者；108 stars、6 forks；三平台 CI + macOS App Store 发布流程 |
| 结构 | `crates/{omera-domain,omera-metadata,omera-scan,omera-storage,omera-tagger,omera-clip,omera-comfy}` + `src-tauri/` + Vue 前端 |
| 入口 | `src-tauri/src/main.rs` → `omera_lib::run()`；状态定义于 `src-tauri/src/lib.rs::AppState` |
| 数据库 | SQLite；迁移为追加式 `MIGRATIONS: &[&str]`（`crates/omera-storage/src/migrations.rs`），以 `PRAGMA user_version` 推进 |
| 关键模块 | `omera-scan/src/scanner.rs::Scanner::scan_folder`；`omera-scan/src/pipeline.rs::compute_file_hash`；`src-tauri/src/watcher.rs::LibraryWatcher`；`omera-storage/src/db.rs::Database::search_similar_files`；`omera-clip/src/model.rs::ClipEngine` |
| 许可证 | Apache-2.0（干净） |
| 主要风险 | 无用户体系；无全文检索；`commands.rs` 5,378 行、169 个 Tauri 命令的单体化 |

### 2.3 AI-Studio

| 项 | 内容 |
|---|---|
| 定位 | 面向图像生成的创作工作台（云端 API 或本地 ComfyUI/SD WebUI） |
| 技术栈 | Python 3.11 + FastAPI + aiosqlite；React 18 + Tauri 2.6；Rust launcher / desktop-runtime；Docker |
| 规模 | 527 个文件；190 个 `.py`、85 个 `.tsx`、20 个 `.rs`；`backend/tests` 91 个文件 |
| 提交 | **493 次**；3 stars、12 open issues（活跃） |
| 结构 | `backend/app/{api,core,runtime,runners,storage,schemas,nodes}`、`frontend/`、`desktop-runtime/`、`launcher/` |
| 入口 | `backend/app/main.py`（FastAPI，1,364 行、88 个端点）；`launcher/src/main.rs`；`frontend/src/main.tsx` |
| 数据库 | SQLite（`backend/app/storage/db.py`，表：projects/assets/runs/tasks/task_events/workflow_events/cache_entries/agent_conversations） |
| 关键模块 | `backend/app/runtime/supervisor.py::ComfySupervisor`；`backend/app/runtime/llama_server/llama_supervisor.py`；`backend/app/runtime/engine_manager.py`；`backend/app/core/task_registry.py::TaskLifecycleRegistry`；`backend/app/core/provider_broker.py::ProviderBroker`；`backend/app/core/session.py`；`desktop-runtime/src/lib.rs::spawn_backend` |
| 部署 | `Dockerfile` + `docker-compose.yml`（同一 FastAPI 服务可本地/容器运行） |
| 许可证 | Apache-2.0（`LICENSE` 全文），GitHub 元数据为 NOASSERTION（元数据问题，非许可问题） |
| 主要风险 | `main.py` 巨石（1,364 行 / 88 端点）；业务强耦合 ComfyUI/图像生成；无用户体系 |

### 2.4 MediaArchiving

| 项 | 内容 |
|---|---|
| 定位 | 大媒体库的扫描—评估—计划—报告工作流（stage 2 破坏性操作未实现） |
| 技术栈 | Rust 2021；`rusqlite`、`blake3`、`clap`、`walkdir`、`kamadak-exif`、`imagesize` |
| 规模 | 3,124 行 Rust；20 个文件；1 个集成测试文件 |
| 提交 | **6 次**；0 star |
| 结构 | `crates/mediaarchiving_core/{probe,inventory,scan,analysis,plan,policy,report,stage2}.rs` + `crates/mediaarchiving_cli` |
| 入口 | `crates/mediaarchiving_cli/src/main.rs`（`ma scan` / `ma plan` / `ma status`） |
| 数据库 | SQLite（`files` 表：path 主键、size、mtime、container、width/height/duration、hash） |
| 关键模块 | `probe.rs::sniff`（魔数识别）、`scan.rs::hash_size_collisions`（仅对尺寸碰撞文件做 BLAKE3）、`inventory.rs::size_collisions` |
| 许可证 | `Cargo.toml` 声明 "MIT OR Apache-2.0"，但**仓库无 LICENSE 文件**，GitHub 元数据为 none（需补文件，否则默认保留权利） |
| 主要风险 | stage 2 全部为接口（`stage2.rs` 首行注明 "Status: interfaces only"）；无检索、无嵌入 |

### 2.5 BerryAI

| 项 | 内容 |
|---|---|
| 定位 | **DeepSeek Harness（`@deepseek-ai/dsh`）的镜像/轻改分支**；coding agent harness，与本项目领域无关 |
| 技术栈 | TypeScript、Node ≥24、Electron、pnpm workspaces、Cordis 插件框架 |
| 规模 | 20,233 个文件；6,042 `.ts`、821 `.tsx`；343 MB |
| 提交 | **24,924 次**、51 位贡献者（均为上游历史）；默认分支最新提交为一次本地合并（`chore/pin-node-24`） |
| 结构 | `apps/{cli,desktop,desktop-host,web}`、`packages/{llm,jobs,fs,session,storage,sandbox,host,...}`、`python/sdk`、`native/system` |
| 入口 | `apps/cli`、`apps/desktop`（Electron）、`packages/host/webserver` |
| 数据库 | 会话 JSONL + `packages/storage/storage-sqlite` |
| 关键能力 | Provider-neutral LLM 服务（`packages/llm/llm`）、后台 Job（`packages/jobs`）、沙箱文件系统（`packages/fs`） |
| 许可证 | MIT；但 `THIRD_PARTY_NOTICES.md` 含 `@anthropic-ai/claude-agent-sdk`（"SEE LICENSE IN README.md"）与 MPL-2.0 的 LibreOffice kit |
| 主要风险 | 领域不匹配；Node/Electron 运行时与 Tauri+Python 冲突；复用等于引入 20k 文件与插件框架 |

### 2.6 tcm-retrieval-bench

| 项 | 内容 |
|---|---|
| 定位 | 中医文本的"分面桥接检索（FBR）"研究基准，目标 SIGIR short/resource |
| 技术栈 | Python 3（标准库为主）；`jieba`、`sentence-transformers`（可选）、NumPy |
| 规模 | 29 个文件；7 个 `.py`；1 次提交 |
| 结构 | `benchmark/{build_corpus,build_pool,check_pool_recall,check_terms,metrics,retrievers,run_baselines}.py`；`queries/`、`gold/`、`paper/`、`docs/` |
| 入口 | `python benchmark/run_baselines.py` |
| 存储 | 无数据库；内存 BM25 + NumPy 向量 + `.npy` 缓存；`data/` 被 gitignore |
| 关键模块 | `retrievers.py::BM25`、`retrievers.py::VectorRetriever`、`metrics.py::{recall_at_k,ndcg_at_k,mrr}` |
| 许可证 | **无 LICENSE 文件**（默认保留所有权利）；语料源自 MIT 的 TCM-Library，但本仓库未声明许可 |
| 主要风险 | 代码不可复用；仅 56 条查询、标注进行中；无混合融合、无重排 |

### 2.7 外部依赖、构建与部署（补充）

| 仓库 | 关键外部依赖 | 构建 | 部署 / 分发 |
|---|---|---|---|
| OmniGraph | NestJS、Prisma 6、pgvector、BullMQ、ioredis、React 19、Electron 39、Tauri 2、NAPI-RS、`memory-indexer`、`llm_adapter`、`doc_extractor`、`affine_doc_loader` | pnpm workspaces + Turborepo + Cargo workspace；Node ≥22.12 | `.docker/dev/compose.yml.example`（Postgres/Redis/Mailpit）；GitHub Actions `release-desktop*.yml` 构建 Electron 桌面端 |
| Omera | `rusqlite`(bundled)、`ort`(ONNX Runtime)、`tokenizers`、`notify`、`tauri 2`、`keyring`、`ureq`、`sha2`、`walkdir` | pnpm + `tauri build` + `cargo`；Rust 1.75+ | GitHub Releases；`mas-release.yml`（Mac App Store）、`signed-update-qualification.yml`、`windows-installer-size.yml` |
| AI-Studio | FastAPI、uvicorn、pydantic、aiosqlite、httpx、Pillow、quickjs-ng、React 18、Tauri 2.6、`ureq`、`windows-sys` | Vite + `tsc` + Cargo；`backend/requirements.txt` | `Dockerfile` + `docker-compose.yml`；桌面端由 `launcher` 发现 Python 并托管后端（`desktop-runtime`） |
| MediaArchiving | `rusqlite`、`blake3`、`clap`、`walkdir`、`kamadak-exif`、`imagesize`、`rayon` | `cargo build --release` | 单二进制 CLI；无服务端 |
| BerryAI | Cordis、Electron、DeepSeek SDK、`@anthropic-ai/claude-agent-sdk`、LibreOffice kit、tsdown | pnpm + `tsc` + tsdown；Node ≥24.9 | Electron 打包脚本（win/mac），`package:*` |
| tcm-retrieval-bench | `jieba`、`sentence-transformers`、NumPy | `pip install -r benchmark/requirements.txt` | 研究脚本；无部署产物 |

### 2.8 横向对比

| 维度 | OmniGraph | Omera | AI-Studio | MediaArchiving | BerryAI | tcm |
|---|---|---|---|---|---|---|
| 与 Indexa 桌面栈同构 | 低（React/Electron） | **高（Tauri2+Vue3）** | 中（Tauri2+React+Py） | 低（CLI） | 低（Electron/Node） | 无 |
| 可复用代码量 | 0（许可阻断） | 中（Rust，需移植） | **中（Rust/Python 基础设施）** | 低 | 0（领域不符） | 0（无许可） |
| 工程成熟度 | 低（13 次提交） | **高（728）** | 中高（493） | 低（6） | 高（上游） | 低（1） |
| 许可清洁度 | **极差（EE+AGPL）** | **好（Apache-2.0）** | **好（Apache-2.0）** | 中（声明与文件不符） | 好（MIT，含特殊第三方） | **差（无许可）** |
| 与 Indexa 领域重叠 | 中（知识库/RAG） | 低中（图片资产） | 低（图像生成） | 低（媒体归档） | 无 | 低（检索评估） |

---

## 3. 已验证实现矩阵

图例：✅ 完整实现 / 🟡 部分实现 / ⛔ 骨架 / ❌ 未实现或未发现。缩写：OM=OmniGraph，OMe=Omera，AIS=AI-Studio，MA=MediaArchiving，BA=BerryAI，TCM=tcm-retrieval-bench。

### 3.1 总表

| # | 能力 | OM | OMe | AIS | MA | BA | TCM |
|---|---|---|---|---|---|---|---|
| 1 | 文件扫描 | ❌ | ✅ | 🟡 | ✅ | ❌ | ❌ |
| 2 | 增量索引 | 🟡 | ✅ | ❌ | ✅ | ❌ | ❌ |
| 3 | 文件指纹与去重 | 🟡 | 🟡 | ✅ | ✅ | ❌ | ❌ |
| 4 | 文档解析 | 🟡 | 🟡 | 🟡 | 🟡 | 🟡 | 🟡 |
| 5 | 嵌入生成 | ✅ | ✅ | ❌ | ❌ | ❌ | ✅ |
| 6 | 向量存储 | ✅ | 🟡 | ❌ | ❌ | ❌ | 🟡 |
| 7 | 全文检索 | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| 8 | 混合检索 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 9 | 重排 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 10 | 模型路由 | ✅ | ❌ | ✅ | ❌ | ✅ | ❌ |
| 11 | 本地模型执行 | 🟡 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 12 | 后台任务管理 | ✅ | 🟡 | ✅ | ❌ | ✅ | ❌ |
| 13 | 运行时进程管理 | ❌ | ❌ | ✅ | ❌ | ✅ | ❌ |
| 14 | 认证与授权 | ✅ | ❌ | 🟡 | ❌ | ❌ | ❌ |
| 15 | 多用户数据隔离 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 16 | 桌面—服务通信 | 🟡 | ❌ | ✅ | ❌ | ✅ | ❌ |

### 3.2 逐项证据

#### 1) 文件扫描

- **Omera ✅**：`crates/omera-scan/src/scanner.rs::Scanner::scan_folder`（第 232 行），`walkdir` 递归、隐藏文件过滤、容器识别；`ScanStats{found,added,updated,unchanged,removed}` 完整统计；测试 `incremental_scan_skips_unchanged_files`。
- **MediaArchiving ✅**：`crates/mediaarchiving_core/src/scan.rs::scan`，批量（默认 2,000）事务写入；`probe.rs::sniff` 按魔数识别容器（32 字节前缀）。
- **AI-Studio 🟡**：仅"模型目录扫描"（`/api/v1/models/scan`、`app/core/hub_inventory.py`），非用户文档扫描。
- **OmniGraph / BerryAI / tcm ❌**：OmniGraph 为服务端文档导入，无文件系统遍历；BerryAI 仅有 Agent 的 `glob/grep` 工具；tcm 为固定语料导出。

#### 2) 增量索引

- **Omera ✅**：`Scanner::scan_folder` 先取 `db.list_file_fingerprints(folder_id)`，对 `(size, mtime)` 相同者直接跳过（scanner.rs:261-290）；`ScanOptions.force` 支持强制重建。
- **MediaArchiving ✅**：`scan.rs` 以 `(size, mtime)` 与既有 inventory 比较（第 133-145 行），只重探变化文件；`Inventory::prune_missing` 处理删除。
- **OmniGraph 🟡**：嵌入侧有增量投影（`embedding_projections.status`、`content_revision`、`descriptor_revision`、`recipe_revision`、`next_attempt_at`、租约），见 `packages/backend/native/src/runtime/sql/embedding.sql` 与 `backend_runtime/embedding/store.rs::claim_projection`；但无文件系统增量扫描。
- **AI-Studio / BerryAI / tcm ❌**。

#### 3) 文件指纹与去重

- **AI-Studio ✅**：`backend/app/core/content_identity.py::hash_file`（SHA-256，1 MB 分块），`managed_asset_identity` 校验内容未变；`app/core/cache.py::compute_content_hash` 用于节点输出缓存键。
- **MediaArchiving ✅**：`scan.rs::hash_size_collisions` —— **仅对"存在同尺寸文件"的候选做 BLAKE3**，避免全库哈希；`Inventory::size_collisions` 用 SQL `GROUP BY size HAVING COUNT(*) > 1`。
- **Omera 🟡**：`crates/omera-scan/src/pipeline.rs::compute_file_hash`（SHA-256）、`files_have_identical_content` 用于 AIGC 管道的清理队列与源文件复核；**没有全库去重索引**。
- **OmniGraph 🟡**：`embedding_indexes.fingerprint`（provider/model/endpoint 指纹）与 `content_revision` 用于索引一致性，不是文件级去重。
- 其余 ❌。

#### 4) 文档解析

- **OmniGraph 🟡**：`packages/backend/native/src/doc_loader.rs` 通过外部 crate `doc_extractor` 解析并切块（`Chunk{index, content}`）；`doc.rs` 使用 `affine_doc_loader` 产出 Markdown/搜索投影。**关键风险**：`doc_extractor`、`affine_doc_loader` 的 crates.io 许可证字段为空，来源为 AFFiNE 仓库（MIT+EE 混合）。
- **Omera 🟡**：仅图片/视频元数据解析——`crates/omera-metadata/src/{pnginfo,exif,comfyui,novelai,easydiffusion,fooocus,invokeai,sidecar,video}.rs`，提取 prompt/模型/LoRA/采样器；无文本文档解析。
- **AI-Studio 🟡**：`app/core/media_validator.py` 仅校验图片字节与尺寸；无 PDF/Office 解析。
- **MediaArchiving 🟡**：`probe.rs` 提取容器、宽高、时长、EXIF 方向/ICC 标志；无正文抽取。
- **BerryAI 🟡**：`packages/document/office-to-pdf` 通过 LibreOffice 转 PDF；无切块/正文索引。
- **tcm 🟡**：`build_corpus.py` 从 TCM-Library 的 Markdown frontmatter + `**【原文】/【古注】/【白话提要】**` 标记分层导出；非通用解析器。

#### 5) 嵌入生成

- **OmniGraph ✅**：`packages/backend/server/src/plugins/copilot/embedding/native.ts::NativeEmbeddingService` → `BackendRuntimeProvider.embedding*` → Rust `runtime/backend_runtime/embedding/worker.rs`；固定 **1024 维**、cosine（`embedding.sql` 中 `CHECK (dimensions = 1024)`）。
- **Omera ✅**：`crates/omera-clip/src/model.rs::ClipEngine`，基于 `ort`（ONNX Runtime）分别加载 visual/textual 模型与 tokenizer，输出归一化向量；`crates/omera-tagger` 为 WD14 标签模型；模型从 HuggingFace 下载（`src-tauri/src/commands.rs::download_tagger_model`，含镜像源）。
- **tcm ✅**：`benchmark/retrievers.py::VectorRetriever`，`sentence-transformers` + `BAAI/bge-small-zh-v1.5`，归一化向量、`.npy` 缓存。
- **AI-Studio / MediaArchiving / BerryAI ❌**。

#### 6) 向量存储

- **OmniGraph ✅**：PostgreSQL + pgvector；`embedding_chunks` 以 `::vector` 写入（`embedding/store.rs:281-292`），支持索引代际切换、租约提交、GC（`gc`）、按 workspace 隔离。
- **Omera 🟡**：`file_embeddings(file_id, model_id, dimensions, embedding BLOB)`；`db.rs::search_similar_files`（第 2758 行）**全表扫描 + Rust 内余弦相似度**，用 `BinaryHeap` 取 Top-K。适合万级图片，不适合大规模/高并发。
- **tcm 🟡**：内存 NumPy 矩阵点积（`retrievers.py::VectorRetriever.search`），无持久化向量库。
- 其余 ❌。

#### 7) 全文检索

- **OmniGraph ✅**：`packages/backend/native/src/search_index/` 基于 `memory-indexer`（内存全文索引，字段 schema、查询、聚合、排序），并有代际化搜索运行时 `runtime/backend_runtime/search/{generation,runtime,query_runtime}.rs`，含高水位与快照一致性。
- **Omera ❌**：无 FTS5；搜索为 SQL `LIKE` 拼接（`db.rs:908` 起：`json_extract(metadata,'$.prompt') LIKE ?` 等），对提示词/模型/采样器做子串匹配。
- **tcm ✅**：`retrievers.py::BM25`（k1=1.5, b=0.75，字符二元组或 jieba 分词），纯内存实现。
- 其余 ❌。

#### 8) 混合检索

- **OmniGraph ✅**：`packages/backend/server/src/plugins/copilot/retrieval/document.ts::search`（第 97-232 行）——并行发起 lexical（`searchDocsByKeyword`）与 vector（`matchWorkspaceDocCandidates`），向量侧先重排；用 **RRF（`score = 1/(60+rank)`）** 融合，按 `docId:unitId` 去重，单文档最多 3 条，返回 `retrievalMode: 'hybrid'|'lexical'|'vector'` 与 `degradedReason`。
- **tcm ❌**：各检索器独立评估，无融合。
- 其余 ❌。

#### 9) 重排

- **OmniGraph ✅**：`packages/backend/server/src/plugins/copilot/embedding/rerank.ts::CopilotRerankService.rerank` —— 通过 `EMBEDDING_RERANK_RUNTIME` 调用运行时的 rerank；分数数量不匹配或异常时**回退按距离排序**（降级而非失败）。
- 其余 ❌。

#### 10) 模型路由

- **OmniGraph ✅**：`packages/backend/native/src/llm/route/catalog.rs` 定义 `RouteOperation{Chat,Structured,Embedding,Rerank,Image,Transcription}` 与 `CatalogSlot`；`llm/byok/*` 支持用户自带密钥；配额策略（`QuotaPolicy`）区分系统/内部/计量。
- **AI-Studio ✅**：`app/runtime/engine_manager.py`（751 行）统一管理 `managed_comfyui`、`managed_webui`、`fal_ai`、`siliconflow`、自定义 provider；`app/core/provider_broker.py::ProviderBroker` 做模板渲染与响应映射；`app/core/llm_client.py` 为 **OpenAI 兼容**客户端（支持内置 llama.cpp 与云厂商）。
- **BerryAI ✅**：`packages/llm/llm` 提供 provider-neutral 流式调用服务，适配器 `llm-deepseek`、`llm-pi-ai`；`llm-retry` 做重试。
- 其余 ❌。

#### 11) 本地模型执行

- **AI-Studio ✅**：`app/runtime/llama_server/llama_supervisor.py` 管理内置 llama.cpp；`runtime/supervisor.py::ComfySupervisor` 管理 ComfyUI；`engine_manager` 区分 managed/external，外部引擎"零进程所有权"。
- **Omera ✅**：ONNX Runtime 进程内推理（CLIP、WD14），无独立服务。
- **tcm ✅**：进程内 `sentence-transformers`（PyTorch）。
- **OmniGraph 🟡**：通过 `llm_runtime` / `llm_adapter` crate 调用，但运行在服务端；未发现 Ollama/vLLM 适配。
- **BerryAI / MediaArchiving ❌**。

#### 12) 后台任务管理

- **AI-Studio ✅**：`app/core/task_registry.py::TaskLifecycleRegistry`（取消事件、更新锁、安装锁）、`app/core/workers.py`、`app/core/task_control.py`；任务状态经 `task_store.py` 持久化到 SQLite `tasks` / `task_events`。局限：调度为进程内 asyncio，无跨进程队列。
- **OmniGraph ✅**：嵌入 worker（`embedding/worker.rs`）+ 租约/重试/GC；服务端 BullMQ + Redis（`packages/backend/server/package.json` 中 `bullmq`、`ioredis`）。
- **Omera 🟡**：`spawn_blocking`、线程 + 取消标志（`AppState` 中 `clip_cancel`、`tagger_cancel`）、`backup_scheduler.rs`；无通用任务队列/重试语义。
- **BerryAI ✅**：`packages/jobs`（注册表）+ `jobs-local`（进程内存储、pump）+ `tool-jobs`（模型可读/等待/取消）。
- **MediaArchiving / tcm ❌**。

#### 13) 运行时进程管理

- **AI-Studio ✅**：`launcher/src/backend.rs` 生成/等待/关闭后端；`desktop-runtime/src/lib.rs::{spawn_backend, wait_for_backend_ready, shutdown_backend}`；`supervisor.rs::ComfySupervisor` 含 PID 文件、**进程身份校验**（`_verify_process_identity`）、属主可执行文件校验；Windows 侧使用 **Job Object**（`desktop-runtime/Cargo.toml` 的 `Win32_System_JobObjects`）保证父进程退出时子进程被回收。
- **BerryAI ✅**：`packages/subprocess`、`apps/desktop/backend-controller.ts`。
- 其余 ❌（Omera 只调用系统 `open/explorer` 打开文件/目录，不做依赖进程托管）。

#### 14) 认证与授权

- **OmniGraph ✅**：AFFiNE 认证与权限体系——`packages/backend/server/src/core/auth/`、`core/permission/{policy,service,permission-map,resource}.ts`；检索结果经 `doc.readable(...)` 以 `Doc.Read` 过滤（`retrieval/document.ts::readable`）。
- **AI-Studio 🟡**：无用户体系；`app/core/session.py` 实现**每次启动的临时 token** + Origin 白名单 + 敏感前缀校验（对本机浏览器/其他进程的防护），不是用户认证。
- 其余 ❌。

#### 15) 多用户数据隔离

- **OmniGraph ✅**：`workspace_id` 贯穿嵌入表（`embedding_workspace_states`、`embedding_indexes`、`embedding_sources`、`embedding_projections`、`embedding_chunks`）与检索 ACL；服务端有 workspace 成员/权限。
- **Omera ❌**：`crates/omera-domain/src/collaboration.rs` 定义了变更日志与 OCC 结构，`engine.rs` 定义了 `DatabaseDialect{SQLite,MySql,Postgres}`，但**无实际多用户后端**（`db.rs:3659` 的 `dialect()` 恒返回 Sqlite）。
- 其余 ❌。

#### 16) 桌面—服务通信

- **AI-Studio ✅**：本地 HTTP（FastAPI）+ SSE（`app/api/creative.py` `text/event-stream`）+ WebSocket（`app/main.py::websocket_run_workflow`）；Rust launcher 负责端口探测（`launcher/src/port.rs`）、健康检查、token 传递（`desktop-runtime` 读取 `session-token`）。
- **OmniGraph 🟡**：服务端 GraphQL + socket.io；Electron 通过 IPC 调 nbstore（`packages/frontend/apps/electron/src/helper/nbstore/`）；Tauri 原型仅有 7 个命令。
- **Omera ❌**：单进程，169 个 Tauri 命令直接访问 `AppState`，无独立服务。
- **BerryAI ✅**：Electron + `packages/host/webserver` + `apps/desktop/backend-controller.ts`。
- **MediaArchiving / tcm ❌**。

### 3.3 矩阵结论

1. **OmniGraph 是唯一在检索维度"全绿"的仓库**，但全部实现位于 EE 目录，且关键依赖为 AGPL/无许可。它的价值是**设计范本**，不是代码来源。
2. **Omera 在"文件进入系统"这一段最完整**（扫描/增量/指纹/监听/元数据/ONNX），但完全缺失"文本理解与检索"。
3. **AI-Studio 在"进程与本地服务治理"这一段最完整**，且许可证干净，是唯一可直接复用代码的来源。
4. **MediaArchiving 的去重策略**（尺寸碰撞后再哈希）与**可恢复扫描**值得照搬到 Indexa 的 ingest 层。
5. **没有任何仓库同时具备"文档解析 + 嵌入 + 混合检索 + 多租户"**，Indexa 的检索内核必须自研。

---

## 4. 可复用模块评估

评分说明：耦合=对原应用的依赖程度（低优）；可移植性=能否独立抽取（高优）；兼容性=与 Indexa 目标架构（Tauri2/Vue3/Python/FastAPI/Qdrant）的匹配度。

| # | 模块 | 来源 | 功能 | 耦合 | 可移植性 | 质量 | 兼容性 | 迁移成本 | 建议 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `desktop-runtime` + `launcher` | AI-Studio | 后端进程 spawn/健康/优雅退出/Job Object/单实例/端口探测 | 低 | **高** | 高（有测试） | **高** | **低** | **复用** |
| 2 | `core/session.py` 本地令牌与 Origin 校验 | AI-Studio | 本机服务访问控制 | 低 | 高 | 中高 | **高** | **低** | **复用/改造** |
| 3 | `runtime/supervisor.py` 进程监督范式 | AI-Studio | PID 归属、身份校验、日志、状态 | 中（路径/引擎目录约定） | 中 | 中高 | 高 | 中 | 参考+局部复用 |
| 4 | `core/task_registry.py` + `task_store` | AI-Studio | 任务生命周期、取消、事件持久化 | 中 | 中 | 中 | 中 | 中 | 参考（Indexa 需可插拔队列） |
| 5 | `provider_broker.py` + `llm_client.py` | AI-Studio | OpenAI 兼容调用、模板化自定义 provider | 中（图像域 schema） | 中 | 中 | 中 | 中 | 参考 |
| 6 | `omera-scan` 扫描器 | Omera | 递归扫描、增量、容器识别、统计 | 中（依赖 omera-domain 的 ImageFile） | 中 | **高** | 中（Rust vs Python 核心） | 中高 | 参考/重写为 Python |
| 7 | `omera-storage` 迁移与仓储 | Omera | 追加式迁移、事务、分页、索引 | 中（Omera 领域模型） | 中 | 高 | 中 | 中高 | 参考 |
| 8 | `watcher.rs` 监听日志 | Omera | notify + 750ms 静默合并 + 持久化变更日志 + 重试 | 中 | 中 | 高 | 中 | 中高 | 参考 |
| 9 | `omera-clip` / `omera-tagger` | Omera | ONNX 模型加载、预处理、tokenizer、HF 下载 | 低（仅领域类型） | 高（作为独立 crate） | 高 | 中（Indexa 需要文本嵌入而非 CLIP） | 中 | 参考（若保留 Rust 侧推理可复用） |
| 10 | `probe.rs` 魔数探测 | MediaArchiving | 32 字节签名识别、扩展名不符检测 | 低 | 高 | 中高 | 高 | 低中 | **算法复用**（重写） |
| 11 | `scan.rs` 尺寸碰撞 + BLAKE3 | MediaArchiving | 只哈希同尺寸候选、可恢复批量写入 | 低 | 高 | 中高 | 高 | 低中 | **算法复用** |
| 12 | `retrieval/document.ts` 混合融合 | OmniGraph | RRF、ACL、降级模式、单文档配额 | 高（NestJS/Prisma/pgvector） | 低 | 高 | 低（TS/服务端） | 高 | **仅参考（禁止复制）** |
| 13 | `embedding/*` 索引代际与租约 | OmniGraph | 索引版本化、投影状态机、GC | 高 | 低 | 高 | 低 | 高 | 仅参考 |
| 14 | `llm/route` 能力路由 | OmniGraph | 按操作类型路由模型、BYOK、配额 | 高 | 低 | 中高 | 中（概念可借鉴） | 高 | 仅参考 |
| 15 | AFFiNE 认证/权限 | OmniGraph | 用户、workspace、RBAC | 极高 | 低 | 高 | 低（EE） | — | **避免** |
| 16 | Provider-neutral LLM 服务 | BerryAI | 统一模型调用词汇、适配器、重试 | 高（Cordis 插件体系） | 低 | 高（上游） | 低（Node） | 高 | 仅参考 |
| 17 | 检索指标 | tcm | Recall@k、nDCG@k、MRR | 无 | 高 | 中 | 高 | **低** | **算法复用**（重写） |

### 4.1 明确建议复用的代码（License-clean）

**A. AI-Studio `desktop-runtime` + `launcher`（Apache-2.0）**

- 源文件：`desktop-runtime/src/{lib.rs,setup_process.rs,setup_progress.rs,environments.rs,bootstrap.rs}`、`launcher/src/{main.rs,backend.rs,port.rs,single_instance.rs,update.rs}`
- 依赖：`ureq`、`serde_json`、`sha2`、`fs2`、Windows `JobObjects`
- 适配点：把 `berry-runtime` 的"启动 Berry 后端"泛化为"启动 Indexa Core sidecar"；健康检查契约改为 Indexa 的 `/health`；token 文件名与路径改为 Indexa 约定；去掉环境安装/更新逻辑（Indexa 首版不需要）
- 目标位置：`apps/desktop/src-tauri/crates/runtime`
- 复杂度：**低**（约 700 行可移植代码：`desktop-runtime/src/lib.rs` 420 行 + `launcher` 的 265 行）

**B. AI-Studio `backend/app/core/session.py` 的本地访问控制（Apache-2.0）**

- 内容：每次启动生成随机 token 写入应用数据目录；Origin 白名单；对非 GET 的敏感前缀强制校验
- 依赖：FastAPI/Starlette 请求对象
- 适配点：替换 `SENSITIVE_PREFIXES` 为 Indexa 路由；token 文件权限在 Windows 上需显式 ACL；未来 Server Edition 替换为真正的用户鉴权中间件
- 目标位置：`services/core/src/indexa/security/local_session.py`
- 复杂度：**低**

### 4.2 建议"参考后重写"的设计（不复制代码）

**C. Omera 扫描/监听/存储范式**

- 证据：`crates/omera-scan/src/scanner.rs`（增量与统计）、`src-tauri/src/watcher.rs`（静默期合并、持久化变更日志、批次 512、风暴上限 1024）、`crates/omera-storage/src/migrations.rs`（追加式迁移、`PRAGMA user_version`）
- 原因：业务逻辑在 Rust，而 Indexa 的 ingest 需与 Python 侧的解析/切块/嵌入共用同一事务与任务模型；直接复用会形成"Rust 扫描 + Python 索引"的跨语言事务边界
- 做法：在 Python 中实现同构语义；若未来扫描成为性能瓶颈，再把扫描器下沉为 Rust sidecar，接口不变

**D. MediaArchiving 的去重与探测**

- 证据：`probe.rs::sniff`、`scan.rs::hash_size_collisions`、`inventory.rs::size_collisions`
- 做法：Indexa ingest 采用"先按 size 分组，仅对碰撞组计算 BLAKE3/SHA-256"；魔数探测优先于扩展名

**E. OmniGraph 的检索设计（严格 clean-room）**

- 证据：`retrieval/document.ts`（RRF k=60、`channels` 标记、单文档最多 3 条、`degradedReason`）、`embedding/store.rs`（投影状态机、租约、代际）、`rerank.ts`（失败降级）
- 做法：在 Indexa 中用 Python 重新实现相同语义；**不得复制文件、函数名或注释**；在 `docs/adr/` 记录设计来源与独立实现声明

### 4.3 明确"避免"的模块

| 模块 | 原因 |
|---|---|
| OmniGraph `packages/backend/server/**` | EE License：禁止无订阅生产使用与再分发 |
| OmniGraph `memory-indexer` / `llm_adapter` / `safefetch` | AGPL-3.0 / 无许可证 |
| OmniGraph Tauri 原型 | 351 行骨架，无法承载产品 |
| BerryAI 全部 | 领域不匹配 + Node/Electron 运行时冲突 |
| tcm 全部 | 无许可证；研究脚本 |
| Omera `commands.rs` | 5,378 行单体，169 命令，直接复用会继承其耦合 |
| Omera `cloud_sync` / `cloud_backup` | 与 Indexa 首版无关，且引入 S3/WebDAV 复杂度 |

---

## 5. 架构差距分析

### 5.1 已有能力 / 需重构 / 需从零建设

| 能力域 | 现状 | Indexa 结论 |
|---|---|---|
| Tauri 2 桌面壳 | Omera（生产级）、AI-Studio（生产级） | **借鉴结构，不复制 UI**；Indexa 用 Vue 3，Omera 是唯一 Vue 参考 |
| 本地服务托管 | AI-Studio（Job Object/健康/退出/token） | **可直接复用**（见 4.1） |
| 文件扫描/增量/监听 | Omera、MediaArchiving | **重写为 Python**，语义照搬 |
| 指纹/去重 | Omera（SHA-256）、MediaArchiving（BLAKE3+尺寸碰撞） | **重写**，采用尺寸碰撞策略 |
| 文档解析 | 无通用实现（OmniGraph 依赖外部 crate） | **从零**：PDF/MD/TXT/DOCX/HTML，后续 OCR |
| 切块 | 仅 OmniGraph 的 `doc_extractor`（不可用） | **从零**：token 感知切块 + 偏移量 |
| 嵌入生成 | Omera（CLIP/ONNX）、tcm（bge-small） | **从零**：BGE-M3（dense+sparse），ONNX Runtime |
| 向量存储 | OmniGraph（pgvector）、Omera（BLOB） | **从零**：Qdrant；本地 embedded / 服务端 server 模式 |
| 全文检索 | OmniGraph（AGPL）、tcm（内存 BM25） | **从零**：Qdrant sparse 或 SQLite FTS5（二选一，见 5.4） |
| 混合检索 | OmniGraph（EE） | **从零实现 RRF** |
| 重排 | OmniGraph（EE） | **从零**：BGE-Reranker-v2-M3 ONNX |
| 模型路由 | AI-Studio、BerryAI、OmniGraph | **从零建统一 Provider 接口**，借鉴"按操作路由"概念 |
| 本地模型执行 | AI-Studio（llama.cpp）、Omera（ORT） | **借鉴**；Indexa 首版用 Ollama + ONNX 嵌入 |
| 后台任务 | AI-Studio（内存）、OmniGraph（BullMQ） | **从零**：可插拔 Job 队列（本地 asyncio / 服务端 Redis） |
| 进程管理 | AI-Studio | **复用** |
| 认证/授权 | 仅 OmniGraph（EE） | **从零**（Server Edition 阶段），但数据模型先行 |
| 多租户隔离 | 仅 OmniGraph（EE） | **从零**，`workspace_id` 从第一张表开始 |
| 桌面—服务通信 | AI-Studio | **借鉴**：localhost + 临时 token + SSE/WS |

### 5.2 架构冲突（必须正视）

1. **技术栈冲突**：OmniGraph（React 19 / Electron / NestJS / Postgres）与 Indexa（Vue 3 / Tauri / Python / SQLite）几乎没有交集。复用其代码等于把技术栈整体迁移到 AFFiNE 系，违背 Indexa 目标。
2. **语言边界冲突**：Omera 的业务逻辑在 Rust，Indexa 的检索生态在 Python。若复用 Omera 的 Rust 业务层，将被迫在 Rust 中重建 LlamaIndex/BGE 生态，或形成 Rust/Python 双核心。
3. **许可证冲突**：OmniGraph 的 EE 与 AGPL 依赖与"可商用桌面产品 + 自托管 Server Edition"直接冲突。
4. **领域耦合冲突**：AI-Studio 的核心模块（`creative_runner`、`workflow_service`、`engine_manager`）深绑 ComfyUI 概念；BerryAI 深绑 Agent 会话/工具循环。二者都不可整体移植。
5. **运行模型冲突**：BerryAI 要求 Node ≥24 的宿主进程；Indexa 的桌面侧边车是 Python，再引入 Node 会显著增加安装包与启动复杂度。

### 5.3 是否能"一套业务逻辑支撑桌面 + 服务器"？

**结论：现有仓库都无法直接提供，但 AI-Studio 证明该模式可行；Indexa 必须自行落地。**

| 仓库 | 桌面 | 服务端 | 是否单一业务逻辑 |
|---|---|---|---|
| OmniGraph | Electron + 本地 nbstore | NestJS + Postgres | **否**（两套存储/两套逻辑） |
| Omera | Rust + SQLite | 无 | 不适用（无服务端） |
| AI-Studio | Python 后端由 launcher 托管 | 同一 FastAPI 跑在 Docker | **是**（唯一正例） |
| MediaArchiving | CLI | 无 | 不适用 |
| BerryAI | Electron + Node host | 可 Web 运行 | 是，但 Node 生态 |
| tcm | 脚本 | 无 | 不适用 |

**推荐决策：采用"单一 Python 核心服务"架构。**

- 桌面端：Tauri 2 壳 + Vue 3 UI + 由 Rust 壳托管的 `indexa-core`（FastAPI，绑定 `127.0.0.1`，临时 token）。
- 服务器端：同一个 `indexa-core` 镜像跑在 Docker 中，前置反向代理与鉴权。
- 差异只在**装配层**（配置、存储驱动、鉴权中间件），不在业务逻辑。
- 数据模型从第一天起携带 `workspace_id`（桌面端固定为本地默认 workspace），避免 Server Edition 时迁移所有表。

**代价与风险**：Python sidecar 的打包体积、启动时延、杀毒软件误报、签名与自动更新，是 Indexa 桌面体验的主要风险（见风险 R3）。缓解方式是**只用 ONNX Runtime，不引入 PyTorch**，并用 PyInstaller/Nuitka 产出单目录 sidecar、随安装包签名。

### 5.4 存储与检索的关键取舍

1. **SQLite 作为唯一事实源（source of truth），Qdrant 作为可重建索引。**
   - 文档、块、任务、设置、workspace 元数据全部在 SQLite；
   - Qdrant 只存向量与最小过滤字段，可随时按 `embedding_model_fingerprint` 重建；
   - 避免 Qdrant 成为不可恢复的系统记录。
2. **全文检索的落点需要早决策**：
   - 方案 A：Qdrant sparse vectors（BGE-M3 的 sparse 输出），与 dense 同库，天然支持混合；
   - 方案 B：SQLite FTS5（或 Tantivy sidecar）做 BM25，再与 dense 融合。
   - 推荐 **A 为默认**（与目标栈一致、少一个引擎），**B 作为离线/低资源降级**。不要同时维护两套。
3. **向量库部署形态**：本地首版用 Qdrant 的本地模式或轻量 sidecar；服务端用 Qdrant server。必须通过 `VectorStore` 端口隔离，避免业务代码直接依赖 qdrant-client 的细节。

### 5.5 技术债清单（来自现有仓库的教训）

| 债务 | 证据 | 对 Indexa 的警示 |
|---|---|---|
| 单体入口 | AI-Studio `backend/app/main.py` 1,364 行 / 88 端点 | 一开始就按 router 拆分 |
| God module | Omera `src-tauri/src/commands.rs` 5,378 行 / 169 命令 | Tauri command 按领域拆分，薄壳化 |
| 伪可移植抽象 | Omera `DatabaseDialect` 仅 SQLite 实现 | 要么真做双后端，要么不引入枚举 |
| 上游冻结 | OmniGraph 13 次提交、AFFiNE 快照 | 不 fork 大型上游；需要时只取设计 |
| 许可混杂 | OmniGraph EE+AGPL；MediaArchiving 声明与文件不符 | 建立依赖许可证门禁（CI） |
| 无评估基线 | 除 tcm 外均无检索质量指标 | M1 就建立 Recall@k / nDCG 基线 |

### 5.6 缺失的关键抽象（Indexa 必须自建）

1. `Document` / `Chunk` / `Provenance`：统一文档模型，含来源路径、修订、偏移量、解析器版本。
2. `VectorStore` 端口：`upsert/delete/search/filter_by_workspace`，支持本地与服务端实现。
3. `EmbeddingModel` / `Reranker` 接口：含 `model_id`、维度、归一化、**指纹**（用于索引版本化）。
4. `JobQueue` 端口：本地 asyncio 实现；服务端 Redis/Celery 实现。
5. `MetadataRepository`：SQLite 与 Postgres 两套实现，接口一致。
6. `ProviderRegistry`：LLM/Embedding/Rerank 的能力与健康检查。
7. `WorkspaceScope`：贯穿所有查询与写入的租户上下文（桌面端默认单租户）。

---

## 6. 推荐迁移策略

### 6.1 总体原则

1. **新建仓库，不 fork 任何现有仓库。**
2. **代码复用仅限 Apache-2.0 的基础设施模块**（AI-Studio），并保留版权声明与 NOTICE。
3. **设计借鉴一律 clean-room 重写**，在 ADR 中记录来源与独立实现声明。
4. **不复制** EE/AGPL/无许可证代码；不复制领域强耦合模块。
5. 迁移以"能力"为单位，不以"仓库"为单位。

### 6.2 分阶段计划

#### 阶段 0：仓库与合规基线（1 周）

- 新建 `indexa` 仓库（本目录），初始化 monorepo 骨架。
- 加入依赖许可证门禁：Rust `cargo-deny`、Python `pip-licenses`、Node `license-checker`；禁止 AGPL/SSPL/无许可证依赖进入运行时。
- 建立 `docs/adr/0001-architecture.md`，记录"单一 Python 核心 + Tauri 壳"的决策与备选方案。
- 产出 `THIRD_PARTY_NOTICES` 生成脚本。

#### 阶段 1：桌面运行骨架（2 周）

| 项 | 内容 |
|---|---|
| 源 | AI-Studio `desktop-runtime`、`launcher` |
| 文件 | `desktop-runtime/src/lib.rs`、`launcher/src/{backend,port,single_instance}.rs` |
| 依赖 | `ureq`、`serde_json`、`sha2`、`fs2`、`windows-sys`（JobObjects） |
| 修改 | 泛化后端可执行名/参数；健康契约改为 `/health`；token 路径改为 Indexa 约定；移除安装器/更新逻辑 |
| 目标 | `apps/desktop/src-tauri/crates/runtime` |
| 复杂度 | 低 |

同时落地 `local_session.py`（AI-Studio `session.py` 的改造版），目标 `services/core/src/indexa/security/`。

**验收**：Tauri 启动 → 拉起 Python sidecar → token 握手 → 健康检查 → 关闭窗口后无孤儿进程（Windows Job Object 生效）。

#### 阶段 2：Ingest 纵切（3–4 周）

| 项 | 内容 |
|---|---|
| 参考 | Omera `scanner.rs`、`watcher.rs`、`migrations.rs`；MediaArchiving `probe.rs`、`scan.rs` |
| 实现 | Python：目录扫描、`(size, mtime)` 增量、BLAKE3/SHA-256（尺寸碰撞策略）、魔数探测、变更日志、可恢复批次 |
| 目标 | `services/core/src/indexa/ingest/` |
| 复杂度 | 中 |

**验收**：10k 文件首扫与二次扫描；删除/重命名/内容变更均正确反映；扫描中断后可恢复；重复文件被识别。

#### 阶段 3：解析与切块（3 周）

- 从零实现：PDF（pypdf/pdfplumber）、Markdown/TXT、DOCX（python-docx）、HTML；统一 `Document`/`Chunk`/`Provenance`。
- 切块：token 感知（tiktoken），保留页码/偏移；解析器版本写入元数据。
- 目标：`services/core/src/indexa/ingest/parsers/`、`chunking/`。
- 复杂度：中高。

#### 阶段 4：检索内核（4–5 周）

| 项 | 内容 |
|---|---|
| 参考 | OmniGraph `retrieval/document.ts`（RRF/ACL/降级）、`embedding/store.rs`（索引代际）、`rerank.ts`（失败降级）；tcm `metrics.py` |
| 实现 | BGE-M3（ONNX，dense+sparse）→ Qdrant；RRF 融合；BGE-Reranker-v2-M3（ONNX，可选开关）；`VectorStore`/`EmbeddingModel`/`Reranker` 端口 |
| 目标 | `services/core/src/indexa/retrieval/` |
| 复杂度 | **高** |

**验收**：50–100 条内部查询集上的 Recall@10 / nDCG@10 基线；索引重建可重复；模型指纹变化触发全量重建。

#### 阶段 5：Provider 与本地模型（2–3 周）

- `ProviderRegistry`：Ollama（本地）、vLLM/OpenAI 兼容、云 API；嵌入/重排/对话分别注册。
- 参考 AI-Studio `llm_client.py` 的 OpenAI 兼容处理；不复制其图像域 schema。
- 目标：`services/core/src/indexa/providers/`。
- 复杂度：中。

#### 阶段 6：Server Edition（后续）

- 复用同一 `services/core` 镜像；新增 Postgres 仓储实现、鉴权中间件、workspace 管理、Qdrant server 模式。
- 只在装配层切换，不改业务逻辑。
- 复杂度：高（但被阶段 0 的 `workspace_id` 与端口抽象前置降低）。

### 6.3 模块级迁移清单（汇总）

| 模块 | 源仓库 | 源路径 | 依赖 | 修改 | 目标 | 复杂度 |
|---|---|---|---|---|---|---|
| 进程生命周期 | AI-Studio | `desktop-runtime/src/*.rs`、`launcher/src/{backend,port,single_instance}.rs` | ureq, serde_json, sha2, fs2, windows-sys | 泛化后端/健康契约/路径 | `apps/desktop/src-tauri/crates/runtime` | 低 |
| 本地访问控制 | AI-Studio | `backend/app/core/session.py` | FastAPI/Starlette | 路由前缀、token 存储、Windows ACL | `services/core/src/indexa/security/` | 低 |
| 进程监督范式 | AI-Studio | `backend/app/runtime/supervisor.py` | psutil/子进程 | 去 ComfyUI 化 | 参考 | 中 |
| 任务注册 | AI-Studio | `backend/app/core/task_registry.py`、`storage/task_store.py` | aiosqlite | 改为 JobQueue 端口 | 参考 | 中 |
| Provider 调用 | AI-Studio | `backend/app/core/llm_client.py`、`provider_broker.py` | httpx | 去图像 schema | 参考 | 中 |
| 扫描语义 | Omera | `crates/omera-scan/src/scanner.rs` | walkdir, rusqlite | 重写为 Python | `services/core/src/indexa/ingest/` | 中 |
| 监听日志 | Omera | `src-tauri/src/watcher.rs` | notify | 重写；持久化到 SQLite | `ingest/watcher.py` | 中高 |
| SQLite 迁移 | Omera | `crates/omera-storage/src/migrations.rs` | rusqlite | 用 Alembic/自研 runner | `storage/sqlite/` | 中 |
| ONNX 推理 | Omera | `crates/omera-clip/src/{model,preprocess,tokenizer}.rs` | ort, tokenizers | 参考；Indexa 用 Python onnxruntime | 参考 | 中 |
| 魔数探测 | MediaArchiving | `probe.rs::sniff` | 无 | 重写为 Python | `ingest/probe.py` | 低 |
| 去重策略 | MediaArchiving | `scan.rs::hash_size_collisions` | blake3 | 重写；SQL 分组 | `ingest/dedup.py` | 低中 |
| 混合检索 | OmniGraph | `retrieval/document.ts` | — | **禁止复制**，clean-room | `retrieval/hybrid.py` | 高 |
| 索引代际 | OmniGraph | `embedding/store.rs`、`embedding.sql` | — | 禁止复制，重写状态机 | `retrieval/index_version.py` | 中高 |
| 检索指标 | tcm | `metrics.py` | 无 | 重写（算法简单） | `tests/eval/metrics.py` | 低 |

### 6.4 不建议迁移的"整仓"路径（明确反对）

- ❌ 以 OmniGraph 为基座改造为 Indexa：技术栈、许可证、领域均不匹配，且其 Tauri 端只有原型。
- ❌ 把 Omera 的 Rust 业务层搬到 Indexa：会迫使检索内核也用 Rust，破坏 Python 生态。
- ❌ 引入 BerryAI 的插件框架：Node 运行时与 Tauri + Python sidecar 叠加，安装包与启动复杂度不可接受。
- ❌ 先做桌面、后重写服务端：这正是 OmniGraph 的双实现陷阱。

---

## 7. 建议的 Indexa Monorepo 结构

原则：**单服务、单业务逻辑、薄桌面壳、无微服务、无过早抽象。**

```text
indexa/
├── apps/
│   ├── desktop/                        # Tauri 2 + Vue 3 桌面端
│   │   ├── src/                        # Vue 3 UI（库、搜索、阅读、设置）
│   │   ├── src-tauri/
│   │   │   ├── src/                    # 窗口、命令、更新、托盘
│   │   │   └── crates/runtime/         # 复用 AI-Studio 的进程生命周期
│   │   └── package.json
│   └── web/                            # 可选：未来 Web 客户端（共用 packages/ui）
│
├── services/
│   └── core/                           # 唯一业务逻辑（FastAPI）
│       ├── src/indexa/
│       │   ├── api/                    # 路由：library/search/chat/settings/health
│       │   ├── domain/                 # Document/Chunk/Provenance/Workspace 实体
│       │   ├── ports/                  # VectorStore/MetadataRepository/JobQueue/Provider 协议
│       │   ├── storage/
│       │   │   ├── sqlite/             # 本地仓储 + 迁移
│       │   │   └── postgres/           # Server Edition（后续）
│       │   ├── ingest/                 # scan/probe/parse/chunk/fingerprint/watcher
│       │   ├── retrieval/              # embed/index/hybrid/rerank/versioning
│       │   ├── providers/              # ollama/vllm/openai-compatible/onnx
│       │   ├── jobs/                   # 本地 asyncio 队列 + worker
│       │   └── security/               # 本地 token/origin；未来鉴权
│       ├── tests/
│       │   ├── unit/
│       │   ├── integration/
│       │   └── eval/                   # 检索质量基线（Recall/nDCG/MRR）
│       └── pyproject.toml
│
├── packages/
│   ├── ui/                             # 共享 Vue 组件与设计令牌
│   ├── contracts/                      # OpenAPI 规范 + 生成的 TS 客户端
│   └── config/                         # tsconfig/eslint/prettier 共享配置
│
├── deploy/
│   ├── desktop/                        # sidecar 打包（PyInstaller）、安装器、签名
│   └── server/                         # Dockerfile、compose、反代示例
│
├── docs/
│   ├── adr/                            # 架构决策记录（含设计借鉴来源）
│   ├── architecture.md
│   └── licenses/                       # 第三方声明与许可证策略
│
├── scripts/                            # 开发脚本（生成客户端、许可证检查）
├── Makefile                            # 或 justfile：dev/test/build/package
└── README.md
```

### 7.1 结构说明与反模式

**保留：**
- `services/core` 是唯一业务逻辑；桌面与服务端共用。
- `apps/desktop/src-tauri` 薄壳化：只做窗口、进程、更新、OS 集成，不放业务。
- `ports/` 只定义跨进程边界的接口（存储、向量、队列、模型），不做过早的领域抽象层。

**明确不做：**
- ❌ 不拆 `services/ingest`、`services/retrieval` 为独立微服务。
- ❌ 不建 `packages/domain` 之类的跨语言 DTO 层；契约用 OpenAPI 表达。
- ❌ 不建 `crates/` 大本营；Rust 仅保留 `apps/desktop/src-tauri/crates/runtime`（以及未来确有性能需求时的 `crates/scanner`）。
- ❌ 不在此时引入消息队列中间件；`jobs/` 先做进程内实现。

### 7.2 关键契约（建议尽早冻结）

1. `GET /health` → `{status, version, capabilities}`
2. `POST /v1/library/roots`、`POST /v1/library/scan`（异步 job）、`GET /v1/jobs/{id}`
3. `POST /v1/search` → `{hits:[{chunk_id, doc_id, title, excerpt, score, channels, locator}], mode, degraded_reason}`
4. `POST /v1/chat`（SSE 流式，带引用）
5. `GET /v1/index/status` → `{state, model_fingerprint, indexed, pending, failed}`

---

## 8. 风险登记册（Top 10）

严重度/可能性均按 高/中/低 评估，按 严重度×可能性 排序。

| # | 风险 | 类型 | 严重度 | 可能性 | 影响 | 缓解措施 |
|---|---|---|---|---|---|---|
| R1 | **OmniGraph 许可证污染**：EE 目录 + AGPL `memory-indexer`/`llm_adapter` + 无许可 `safefetch` | 法律/许可 | **极高** | **高** | 产品无法商用或被迫开源；融资/尽调受阻 | 禁止代码复制；CI 许可证门禁；ADR 记录 clean-room 来源；仅阅读设计 |
| R2 | **桌面/服务端双实现漂移** | 架构 | 高 | 高 | 长期维护成本翻倍，功能不一致 | 单一 Python 核心；桌面只托管；`workspace_id` 前置；端口抽象 |
| R3 | **Python sidecar 打包与分发**：体积、启动时延、杀软误报、签名/更新 | 工程 | 高 | 中高 | 桌面体验差、安装失败率高 | 只用 ONNX（不引入 PyTorch）；PyInstaller 单目录；签名与公证；启动预热与健康检查 |
| R4 | **文档解析覆盖不足**（PDF 版式、扫描件、Office 变体） | 产品 | 中高 | 高 | 用户导入失败，核心价值受损 | 建立解析金标集；分阶段支持格式；OCR 延后但预留接口；解析失败可见可重试 |
| R5 | **检索质量无基线、调参靠感觉** | 产品/技术 | 中高 | 高 | 无法判断迭代是否有效 | M1 即建立 50–100 查询评测集与 Recall@10/nDCG@10/MRR；纳入 CI |
| R6 | **Qdrant 本地部署复杂度**（embedded 模式限制、并发/进程管理） | 技术 | 中高 | 中高 | 安装包复杂、崩溃恢复困难 | `VectorStore` 端口隔离；MVP 用 Qdrant 本地模式或 sidecar；保留 SQLite FTS5+暴力向量降级路径 |
| R7 | **缺少鉴权/多租户模型**，Server Edition 时返工 | 架构/安全 | 高 | 中 | 数据越权、迁移成本高 | 所有表带 `workspace_id`；API 边界统一 Scope；鉴权中间件预留 |
| R8 | **复用代码的领域耦合导致维护分叉**（Omera/AI-Studio） | 维护 | 中 | 高 | 上游变更难跟进、隐藏回归 | 只复用基础设施；适配层隔离；保留 NOTICE；自有测试覆盖 |
| R9 | **模型权重许可与分发**（BGE-M3、BGE-Reranker、ONNX 版本） | 法律/许可 | 中 | 中 | 再分发受限、企业客户合规问题 | 选型时逐一核验权重许可；记录来源与哈希；提供"用户自行下载"选项 |
| R10 | **低估现有仓库成熟度**（OmniGraph 13 次提交、MediaArchiving 6 次提交、tcm 1 次提交） | 决策 | 中 | 中高 | 复用后发现不可维护 | 以提交数/测试/CI/issue 活跃度为准；本报告已标注各仓成熟度 |

补充观察（未列入 Top 10 但需跟踪）：
- AI-Studio `main.py` 巨石与 Omera `commands.rs` God module 是"复用即继承"的隐性债务；
- MediaArchiving 的 `Cargo.toml` 声明 MIT/Apache 但无 LICENSE 文件，若复用须先补齐；
- tcm 仓库无许可证，任何代码复制都不可行。

---

## 9. 建议的首个开发里程碑（M1）

### 9.1 目标

**打通"导入文件夹 → 解析切块 → 混合检索 → 带引用回答"的最小纵切**，验证架构假设而非堆功能。

周期建议：**6–8 周**（1–2 人全职）。

### 9.2 范围（In Scope）

1. **桌面壳与 sidecar**
   - Tauri 2 + Vue 3 空壳；
   - Rust 侧复用 AI-Studio `desktop-runtime` 语义：spawn / health / shutdown / 单实例 / Job Object；
   - Python sidecar 绑定 `127.0.0.1` 随机端口 + 每启动 token；前端经 token 调用。
2. **导入与索引**
   - 选择文件夹 → 扫描 → `(size,mtime)` 增量 → 尺寸碰撞后 BLAKE3 去重；
   - 支持格式：`.md`、`.txt`、`.pdf`（文本型）、`.docx`；
   - 切块：token 感知，保留页码/偏移。
3. **检索**
   - BGE-M3（ONNX）dense + sparse → Qdrant（本地模式）；
   - RRF 混合融合；重排开关（默认关，可开 BGE-Reranker-v2-M3 ONNX）；
   - 返回 `mode` 与 `degraded_reason`。
4. **UI**
   - 库视图（文件、索引进度、失败原因）；
   - 搜索视图（结果、片段高亮、来源定位）；
   - 问答视图（流式、逐条引用）。
5. **可观测与质量**
   - `/health`、`/v1/index/status`、结构化日志；
   - 50 条内部查询的 Recall@10 / nDCG@10 基线。

### 9.3 明确不做（Out of Scope）

- 多用户、权限、Server Edition；
- OCR、图片/音视频理解；
- 云同步、WebDAV/S3；
- 插件系统、MCP、Agent 工具循环；
- 移动端。

### 9.4 验收标准（可度量）

| 项 | 标准 |
|---|---|
| 进程生命周期 | 关闭窗口 5 秒内 sidecar 退出；任务管理器无残留；重复启动聚焦已有窗口 |
| 增量扫描 | 10k 文件二次扫描耗时 ≤ 首次的 10%；新增/删除/重命名/内容变更全部正确 |
| 去重 | 同尺寸不同内容不误判；同内容不同路径被识别 |
| 解析 | 4 类格式各 20 个样本，成功率 ≥ 95%；失败原因可见 |
| 检索 | 50 条查询 Recall@10 ≥ 0.75（基线由团队确定）；P95 延迟 ≤ 800ms（本地、10 万块） |
| 引用 | 每条回答至少 1 条可点击定位到原文片段 |
| 恢复 | 索引中断后重启可续跑；Qdrant 删除后可由 SQLite 重建 |

### 9.5 M1 的关键决策点（需在开工前定稿）

1. 全文检索落点：Qdrant sparse（推荐）还是 SQLite FTS5；
2. 嵌入推理：ONNX Runtime（推荐）还是 Ollama 托管 BGE-M3；
3. 切块策略：固定 token + 重叠，还是按结构（标题/段落）优先；
4. Qdrant 形态：embedded 模式还是独立 sidecar 进程。

---

## 10. 最终结论

### 10.1 是否应新建仓库并选择性迁移？

**是。Indexa 应作为全新仓库建设，只做模块级、许可证干净的选择性复用。**

理由（按权重）：

1. **技术栈不匹配**：没有任何仓库同时满足 Tauri 2 + Vue 3 + Python/FastAPI + Qdrant/BGE-M3。
2. **许可证阻断**：唯一具备完整 RAG 实现的 OmniGraph 受 EE + AGPL 约束，复用即污染。
3. **领域不匹配**：Omera 是图片资产管理，AI-Studio 是图像生成，BerryAI 是编码 Agent，MediaArchiving 是媒体归档 CLI，tcm 是研究脚本。
4. **架构陷阱**：以任一现有仓库为基座，都会被其存储模型、进程模型或 UI 框架绑定，最终付出高于重写的迁移成本。

### 10.2 最先复用的模块（按顺序）

**第一批（可直接复用代码，Apache-2.0，1–2 周内可落地）**

1. **AI-Studio `desktop-runtime` + `launcher`** — 桌面端托管 Python sidecar 的进程生命周期（spawn/health/shutdown/单实例/Windows Job Object）。
2. **AI-Studio `backend/app/core/session.py`** — 本地服务的每次启动 token + Origin 白名单，改造为 Indexa 的安全中间件。

**第二批（借鉴设计并重写，2–4 周）**

3. **Omera `omera-scan` + `watcher.rs` + `migrations.rs`** — 增量扫描、持久化变更日志、追加式迁移的语义。
4. **MediaArchiving `probe.rs` + `scan.rs`** — 魔数探测、尺寸碰撞后再哈希的去重策略。
5. **Omera `omera-clip` / `omera-tagger`** — ONNX 模型加载、预处理、HF 下载与镜像的工程经验（Indexa 用 Python onnxruntime 重写）。

**第三批（仅设计参考，禁止复制）**

6. **OmniGraph `retrieval/document.ts`** — RRF 融合、ACL 过滤、降级模式、单文档配额。
7. **OmniGraph `embedding/store.rs` + `embedding.sql`** — 索引代际、投影状态机、租约与 GC。
8. **OmniGraph `rerank.ts`** — 重排失败时的降级策略。
9. **tcm `metrics.py`** — Recall@k / nDCG@k / MRR 的评测口径。

### 10.3 一句话给决策者

> Indexa 不应继承任何现有仓库的代码基座；它应继承 **AI-Studio 的进程治理**、**Omera 的文件进入范式**、**MediaArchiving 的去重策略**，并以 **OmniGraph 的检索设计**为对照，用干净的 Python/Rust 实现重建检索内核。

---

## 附录 A：证据索引（关键文件）

### OmniGraph

- `LICENSE`（MIT + EE 划分）、`packages/backend/server/LICENSE`（AFFiNE EE 全文）
- `deny.toml`（AGPL 例外：`llm_adapter`、`memory-indexer`、`path-ext`）
- `packages/backend/server/src/plugins/copilot/retrieval/document.ts`（RRF、ACL、降级）
- `packages/backend/server/src/plugins/copilot/embedding/{native.ts,rerank.ts}`
- `packages/backend/native/src/runtime/sql/embedding.sql`（pgvector 1024 维、投影状态机）
- `packages/backend/native/src/runtime/backend_runtime/embedding/{store,worker,index}.rs`
- `packages/backend/native/src/search_index/mod.rs`（`memory-indexer`）
- `packages/backend/native/src/llm/route/catalog.rs`（路由能力）
- `packages/frontend/apps/tauri/src-tauri/src/{commands.rs,storage.rs}`（351 行原型）
- `packages/backend/server/src/core/{auth,permission}/`

### Omera

- `crates/omera-scan/src/scanner.rs`（`Scanner::scan_folder`、`ScanStats`）
- `crates/omera-scan/src/pipeline.rs`（`compute_file_hash`、`files_have_identical_content`）
- `src-tauri/src/watcher.rs`（`LibraryWatcher`、750ms 静默、批次 512）
- `crates/omera-storage/src/{migrations.rs,db.rs,engine.rs}`
- `crates/omera-storage/src/db.rs:2758`（`search_similar_files` 暴力余弦）
- `crates/omera-clip/src/model.rs`（`ClipEngine`，ONNX）
- `crates/omera-tagger/src/{tagger.rs,tags.rs}`
- `src-tauri/src/lib.rs::AppState`（取消标志、worker 状态）

### AI-Studio

- `desktop-runtime/src/lib.rs::{spawn_backend,wait_for_backend_ready,shutdown_backend}`
- `launcher/src/{backend.rs,port.rs,single_instance.rs}`
- `backend/app/core/session.py`（token + Origin 白名单）
- `backend/app/runtime/supervisor.py::ComfySupervisor`（PID 身份校验）
- `backend/app/runtime/engine_manager.py`（引擎连接管理）
- `backend/app/core/{task_registry.py,provider_broker.py,llm_client.py,content_identity.py}`
- `backend/app/storage/db.py`（SQLite schema）
- `Dockerfile`、`docker-compose.yml`

### MediaArchiving

- `crates/mediaarchiving_core/src/probe.rs::sniff`
- `crates/mediaarchiving_core/src/scan.rs::{scan,hash_size_collisions}`
- `crates/mediaarchiving_core/src/inventory.rs`（SQLite schema、`size_collisions`）
- `crates/mediaarchiving_core/src/stage2.rs`（"interfaces only"）

### BerryAI

- `README.md`（DeepSeek Harness）
- `packages/llm/llm/README.md`（provider-neutral 服务）
- `packages/jobs/README.md`
- `apps/desktop/package.json`（Electron）
- `THIRD_PARTY_NOTICES.md`

### tcm-retrieval-bench

- `benchmark/retrievers.py::{BM25,VectorRetriever}`
- `benchmark/metrics.py::{recall_at_k,ndcg_at_k,mrr}`
- `benchmark/build_corpus.py`
- `README.md`（阶段状态、语料来源）

## 附录 B：许可证核查表

| 对象 | 声明 | 实际结论 | 可复用性 |
|---|---|---|---|
| OmniGraph 根 | MIT | 根目录 MIT，但 backend/native 例外为 EE | 仅非 EE 部分；本报告不建议 |
| OmniGraph backend | AFFiNE EE | 生产需订阅；禁止再分发 | ❌ |
| `memory-indexer` | crates.io 无字段；`deny.toml` 视为 AGPL-3.0-or-later | 高风险 | ❌ |
| `llm_adapter` | AGPL-3.0（GitHub） | 强 copyleft | ❌ |
| `safefetch` | 无许可证 | 默认保留权利 | ❌ |
| `doc_extractor` / `affine_doc_loader` | crates.io 无字段；源自 AFFiNE | 不明确 | ❌ |
| Omera | Apache-2.0 | 干净 | ✅（保留 NOTICE） |
| AI-Studio | Apache-2.0（GitHub 元数据 NOASSERTION 为元数据问题） | 干净 | ✅（保留 NOTICE） |
| MediaArchiving | Cargo 声明 MIT OR Apache-2.0 | 仓库无 LICENSE 文件 | ⚠️ 需补文件后再复用 |
| BerryAI | MIT | 干净，但含特殊第三方（Claude Agent SDK / MPL-2.0） | ⚠️ 与 Indexa 无关 |
| tcm-retrieval-bench | 无 | 默认保留权利 | ❌ |

---

*本报告基于 2026-11-29 的 GitHub HEAD 静态审计；未运行被审计代码，未覆盖本地未推送改动。*
