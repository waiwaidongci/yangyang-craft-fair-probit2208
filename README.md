# 手工展台补位预测

微桥手作周市的展商候补岗的纯后端工作流。候补名额按展商确认间隔和此前摆摊记录调整。全量电话确认容易占满开市前的排班，靠固定天数会漏掉尚未确认且需搬运的摊位。把候补叫号概率、保留时段与需要人工核实的展台交接给排位岗。

## 目录结构

```text
├── backend/                   构建 FastAPI 服务和后台计算进程
│   ├── migrations/            PostgreSQL 建表脚本，定义用户、数据集、计算任务和审核记录
│   ├── scripts/               装载演示账号和样本数据
│   │   └── seed_demo.py       创建演示用户并导入本项目的样本批次
│   ├── src/                   API 和后台任务共用的 Python 源码
│   │   ├── app.py             FastAPI 应用入口，挂载路由和中间件
│   │   ├── worker.py          后台进程入口，领取并执行队列中的计算任务
│   │   ├── domain/            手工展台补位预测的输入约束、算法和样本生成逻辑
│   │   │   ├── contract.py    定义观测字段、取值范围和计算参数
│   │   │   ├── algorithm.py   实现Probit 二元分类
│   │   │   └── fixture.py     生成演示用的合成观测数据
│   │   ├── models/            读写 PostgreSQL 中的用户、数据集、任务和审计记录
│   │   ├── routes/            提供登录、数据集导入、任务查询和结果审核接口
│   │   ├── schemas/           校验数据集和计算任务的请求字段
│   │   └── services/          处理数据导入、执行计算，并导出审核通过的结果
│   ├── Dockerfile             构建 API 和后台进程共用的镜像
│   └── requirements.txt       后端 Python 依赖
├── gateway/                   Nginx 入口配置，将 HTTP 请求转发至后端 API
└── docker-compose.yml         配置网关、API、后台进程、PostgreSQL 和 Redis
```

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18279/healthz
curl --fail http://127.0.0.1:18279/api/workflow
```

直接访问 API 使用端口 19279，通过网关使用 18279，PostgreSQL 映射至 17779。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `craft-standby-s14.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-craft-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/maker-booth-history` 定位 `craft-standby-s14.csv`。自有批次通过 `POST /api/maker-booth-history` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 Probit 二元分类 指标 `holdout_auc`。门槛为 ≥ 0.81，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18279/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-craft-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 业务发布接口

审批通过后，`GET /api/runs/{id}/release/stand-backfill-roster` 发布手工展台补位预测的交接结果，主字段为 `standby_probability`。
参数 `mode=all|routine|review` 用于筛选，`limit` 和 `offset` 用于分页。
按 `queue` 返回分组数量和复核数，可把 `group_totals` 中的键传给 `group` 取得组内分页。各组同时汇总 `hold_unload_minutes`。
响应包含原始观测批次 SHA-256，便于下游追踪。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `id` | 批次内唯一，1–48 位字母数字及 `._-` |
| `venue` | `east` / `west`，摊主原始记录归属的场次 |
| `confirmation_age_days` | 0–45 |
| `past_occupancy` | 0–1 |
| `unload_minutes` | 0–150 |
| `needs_standby` | 0–1 |
| `observed` | 0–1 |
| `round_no` | 1–999，晚到数据所属当轮，默认 1 |
| `attempt_no` | 1–99，同一逻辑摊位的重试序号，默认 1 |

调优字段为 `notify_probability`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 两场合训与叫号选版

摊主原始记录留在各自场次的批次（`venue` 区分东场/西场），分析员可另建合并批次提交合训作业。规则在 `backend/src/domain/venues.py` 与 `algorithm.py` 落地：

- **合训收敛**：两场都有已完成摊位时，只做一次合并（pooled）拟合。每条记录的 `standby_probability` 与 `venue_view_probability` 取自同一系数，差异恒为 0，天然满足“每摊概率与合并样本拟合相差不超千分之一（`convergence_tolerance` 默认 0.001）”。分场单独拟合仅作漂移诊断，输出到 `venue_reference_probability` / `convergence_gap`，不会发布给排位岗。
- **晚到数据与重试**：同一 `(venue,id,round_no,attempt_no)` 的精确重复只计一次；同一逻辑摊位同一轮的多次重试只保留最大 `attempt_no`。晚到数据绑定其到达轮次，不回填旧轮。去重统计写入 `report.diagnostics.late_data`，作业重试不重复计入。
- **单网/选版**：西场断网时东场单场版（`scope=east_only`）与两场合训版（`scope=co_trained_pool`）可分别审批并登记到同一 `market_split`。数据库部分唯一索引保证同一分场至多一个 `selected` 版本，选版必须二选一并写入 `selection_reason`，旧版转 `superseded`。
- **候补叫号与留位**：叫号按 `standby_probability` 排序，临界摊位仍走人工复核不自动叫号。已叫摊位在 `standby_calls` 中按 `(split,stall)` 唯一并保留原 `position`；新版获批后续排时，新摊位从最大留位之后继续编号，已叫候补原位保留、不重复发号。
- **回读**：`GET /api/market-splits/{code}/readback` 还原当时每摊概率、分场视图概率、参训分场（`training_venues` / `training_scope`）、叫号位与选版理由。

选版与叫号接口（需登录，写操作限对应角色）：

| 方法与路径 | 角色 | 说明 |
|---|---|---|
| `POST /api/market-splits` | analyst | 建立分场（东/西共用一个叫号分场） |
| `POST /api/market-splits/{code}/boards` | analyst | 登记一个**已审批**作业为候选版本，带 `scope` |
| `GET /api/market-splits/{code}/boards` | 任一 | 列出候选/已选/被替代版本 |
| `PUT /api/market-splits/{code}/boards/{id}/select` | reviewer | 二选一选版，body 含 `reason` |
| `POST /api/market-splits/{code}/calls` | reviewer | 按当轮叫候补，body 含 `round_no`、可选 `limit` |
| `GET /api/market-splits/{code}/calls` | 任一 | 查看当前叫号名单（含留位） |
| `GET /api/market-splits/{code}/readback` | 任一 | 回读概率、参训分场与选版理由 |

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

纯领域逻辑（去重、收敛、叫号规划、算法不变式）不依赖数据库，可直接运行：

```bash
cd backend && python -m pytest tests/ -q
```

License: MIT
