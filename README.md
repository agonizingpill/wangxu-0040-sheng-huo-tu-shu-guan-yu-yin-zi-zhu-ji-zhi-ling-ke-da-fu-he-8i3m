# 声获 · 图书馆语音自助机指令可达复核

白桥东馆有一台布置在阅读入口的语音借阅机，由三人维护。录音室成功样本往往看不出大厅噪声，测试人员反复朗读容易把单人记录当多人证据，键盘回退入口有时落到错误意图。维护员导入语言与指令，记录现场理解和键序，审核员冻结可核验的可达凭单。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18619/health
docker compose down -v --remove-orphans
```

Python 3.11 和 FastAPI 监听 19619，网关 18619，PostgreSQL 18119。Worker 从 PostgreSQL 取任务，Redis 保存心跳，HTTP 返回 JSON。接口契约在 `/openapi.json`。本机安装 `backend/requirements.txt` 后，可在 `backend` 配置环境变量 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，启动 `uvicorn main:app` 和 `python -m core.queue_worker`。默认 `SEED_DEMO=true`。演示用户 admin、operator、viewer，口令分别为 admin-wangxu-demo、operator-wangxu-demo、viewer-wangxu-demo。主管可补历史样本和签证，操作员可记录现场量测和键序，三角色可查公开的复核工件。

## 操作

1. 08:55 核对东馆终端 `KIOSK-EAST` 与 `2026.12A` 语音修订。
2. 09:00 加入简体中文找书意图 `find-book`，标为必达。
3. 09:10 记录后台合成读样 `RES-SYNTH`。它可以帮助模型校验，但不计入人工可达证据。
4. 10:00 记录现场 72 dB 的失败读样，检查系数和判别概率。
5. 10:30 两名读者分别完成 45 dB 和 41 dB 现场成功读样并收到评估。
6. 11:00 录入 `Tab Tab Enter` 真实键序及 /reader/find，核验落到同终端、同意图。
7. 11:15 由不参与建版的主管签发，公告固定版本、审核摘要和兼容键序。

每个语言的 L1 逻辑回归使用标准化后的速度、现场噪声、起音延迟以及重复提示特征。返回失败概率、非零标准化系数、训练样本计数和 SHA-256。至少 24 样本且两类各至少 5 条。发布时每个必达语言变体需要两位互异的现场成功读者和经核验的可达键序。历史、现场证据和签发凭单按独立事实表持久化。状态枚举在迁移 010，实测来源在迁移 020 和 `domain/trial_metrics.py`，许可由 `core/access.py` 与各模块路由维护。所有演示测次为合成记录。许可证见 LICENSE。

## 批量复核与发布闸门

08:30 可办清单的复核入口是版本记录（`voice_revisions`）下的只读报告与发布动作，全部从持久化事实表计算，不把作业失败当作读不通：

- `POST /revisions/{revision}/reading-imports`：批量导入现场读数（单次最多 5000 条），立即返回导入单和作业号，由 worker 按 200 条/批在独立事务里提交。
- `GET /reading-imports/{id}`：查看导入单状态与 `recorded / rejected / pending` 台账。
- `POST /voice-trials/{ref}/assessment`：幂等评估，重复提交只返回同一行，重试作业不会产生重复评估。
- `GET /revisions/{revision}/review`：发布前复核报告。
- `POST /revisions/{revision}/publication`：两道闸门都通过才允许独立主管冻结签发。

复核报告执行两道闸门：

1. **证据闸门**：每条必达指令至少有两名**互异**现场读者的成功试读（且各带评估），以及一条核验落到同一终端、同一意图的键序（`keyboard_equivalents`）。
2. **校准闸门**：模型按风险 ≥ 0.5 预测的失败条数，与现场实际读不通条数（`provenance='onsite' AND understood=false`）相差**不超过 1 条**。作业失败（队列里的 `failed` job）不计入读不通明细。任一条不满足，发布返回 409 且不修改任何证据。

### 吞吐、中断续跑与重签

- 实测 2000 条读数一轮在本地约 1.1 秒完成（≈1100 条/秒，门槛为 40 条/秒），基准脚本见 `dev/benchmark.py`。
- 作业以 `queued / processing / succeeded / failed` 状态机加租约运行：worker 认领后持有 `lease_owner / leased_at` 并定时续租，其他 worker 只在租约超时后回收，`FOR UPDATE SKIP LOCKED` 保证同一作业不会被并发执行两次。
- 中断（含 `SIGKILL`）只丢失在飞的一批；重启后从 `reading_import_items` 台账里仍为 `pending` 的位置续跑，已提交批次按 `ref` 去重，绝不重复落库。完成时对内容做与顺序无关的 SHA-256，续跑结果与一次跑完完全一致。
- 重复提交同一批读数时，已存在的 `kiosk_trials` 被识别为 `already present`，不产生新行。
- 发布把版本冻结为 `published`，之后所有写操作返回 409；再次签发被拒绝但历史试读、评估、导入台账和发布凭单全部保留（重签不丢记录）。

### 本地无 Docker 测试

仓库内测试用独立的 `wangxu_test` 库（每测 TRUNCATE + 重新播种），worker 以真实子进程运行，崩溃点由 `READING_IMPORT_FAILPOINT` 注入：

```sh
pip install -r backend/requirements.txt httpx pytest
pytest backend/tests -q
python3 dev/daily_flow.py    # 18 条现场记录、双闸门到签发的端到端脚本
python3 dev/benchmark.py     # 2000 条吞吐与硬杀续跑基准
```

## 目录结构

```text
├── backend/                    FastAPI 应用、业务处理和后台任务
│   ├── main.py                 应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile              构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt        Python 依赖清单
│   ├── core/                   运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py           读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py      登录和身份查询接口
│   │   ├── jobs.py             后台任务入队与状态查询
│   │   └── queue_worker.py     从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/                 语音指令版本、理解试录、键盘回退和发布凭单
│   │   ├── routes.py           业务 API 的路由入口
│   │   ├── commands.py         登记语音指令和对应意图
│   │   ├── sparse_failure.py   分析稀疏的指令失败观测
│   │   ├── keyboard_access.py  记录键盘回退是否到达预期意图
│   │   ├── manifest.py         生成可复查的发布凭单
│   │   ├── tasks.py            为 worker 注册本项目的异步任务
│   │   └── seed.py             准备业务演示数据
│   ├── migrations/             按编号执行的 PostgreSQL 迁移，覆盖语音指令、试录数据、键盘通路和发布记录
│   │   └── 001_core.sql        创建账号、审计事件和任务队列表
│   └── scripts/                演示环境初始化命令
│       └── seed_demo.py        初始化演示账号并导入业务样例
├── gateway/                    Nginx 网关配置
│   └── default.conf            转发 HTTP 请求到 API，并限制登录频率
├── .env.example                本地启动所需的环境变量示例
└── docker-compose.yml          编排网关、API、worker、PostgreSQL 与 Redis
```
