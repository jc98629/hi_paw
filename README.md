# Hi!Paw

**两个人，一颗蛋，一起养出有性格的陪伴。**

Hi!Paw 是我独立开发的双人 AI 养宠项目。它把异步协作、三日孵化、共同命名和共享聊天串成一段共同经历：宠物的初始性格来自两个人的选择，之后以有边界的 AI 角色参与聊天。

这是一个移动端优先的 Web 项目，采用温暖的像素风家园，包含「家园、消息、任务、我的」四个页面。目前重点完成了从建立双人关系到孵化、命名、宠物对话的核心链路；后续养成玩法仍在迭代。

## 产品预览

| 邀请另一半 | 共同孵化 |
| :---: | :---: |
| <img src="docs/images/01-invitation.png" alt="通过匹配码或邀请链接建立双人关系" width="320"> | <img src="docs/images/02-shared-room.png" alt="像素家园中的宠物蛋与双方共同事件进度" width="320"> |
| 分享匹配码或邀请链接，进入同一个家园。 | 双方分别作答，一起推动三日孵化进度。 |

| 宠物诞生 | Agent 共享聊天 |
| :---: | :---: |
| <img src="docs/images/03-hatching.png" alt="孵化后的像素宠物和初始性格标签" width="320"> | <img src="docs/images/04-agent-chat.png" alt="双方与宠物的共享聊天，召唤宠物获得回应" width="320"> |
| 共同选择形成初始性格，接着为它协商名字。 | 通过 @宠物召唤，以宠物身份回应当前话题。 |

| 任务记录 | 性格档案 |
| :---: | :---: |
| <img src="docs/images/05-task-history.png" alt="三天已完成共同事件，以及尚未接入的孵化后养成提示" width="320"> | <img src="docs/images/06-personality.png" alt="个人页展示共同宠物、性格标签与等级" width="320"> |
| 查看已完成事件；孵化后的每日照顾仍待接入。 | 查看宠物当前性格分布和主要特征。 |

## 主要功能

- **双人关系与独立身份**：设置昵称和头像，通过匹配码或链接加入共同家园。当前使用匿名 Cookie 会话，不是密码账号体系。
- **异步共同事件**：双方各自提交选择，无须同时在线；后端进行身份检查、重复提交处理和共同进度结算。
- **三日孵化**：按上海时区的自然日推进三个共同事件，逐步改变蛋的状态。第三个事件完成后解锁孵化。
- **共同命名**：一方提案，另一方确认或否决；协商完成后，两端看到同一个名字。
- **共享聊天**：双方消息进入同一个会话，界面以增量轮询同步消息。宠物只在满足介入条件时回应。
- **可演化性格**：共同选择形成初始档案，后续从有效互动证据生成受约束的性格更新候选。
- **进度与档案展示**：在任务页查看孵化事件记录，在个人页查看共同宠物和性格等级。

## Agent 能力：知道何时说话，也知道何时退后

这个项目中的 Agent 是一个**由后端编排和校验的受控对话工作流**，不是可以自由调用工具、修改数据的全自动代理。模型负责理解语境、提出动作和生成候选内容，状态变化由程序规则决定。

### 1. 有边界的介入决策

宠物会结合是否被召唤、当前静音状态、对话上下文和风险信号，选择六种动作：

| 动作 | 行为 |
| --- | --- |
| `no_reply_once` | 本条消息保持沉默，不改变静音状态。 |
| `enter_mute` | 用户要求暂时退出时，进入静音。 |
| `exit_mute_and_reply` | 被明确重新召唤时，退出静音并回应。 |
| `reply_normal` | 以宠物身份进行普通陪伴对话。 |
| `reply_boundary` | 回应越界请求，但不替双方站队、诊断或裁决关系。 |
| `reply_safety` | 进入风险处理路径，使用预设的安全回应。 |

普通聊天默认不抢话，明确 @宠物可以召唤它；已开启的宠物对话支持受限的后续交流，并设有超时退出。安全风险处理优先于普通静音和孵化阶段规则。

### 2. 角色、上下文与性格

- 回复输入包含宠物名称、当前性格和近期共享聊天，让回应保持同一个角色。
- 初始性格先由确定性规则生成，模型候选通过校验后才会升级档案。
- 后续演化要求引用真实输入证据，限制性格等级变化，并保存档案版本；伪造引用或不合规候选不会被采用。
- 每日演化采用「到达参考时间后，由后续聊天触发」的方式，并不是定时主动发消息。

**当前没有长期记忆检索或 RAG。** 最近聊天上下文、已保存性格档案与长期记忆是不同能力；代码中的共同记忆输入目前固定为空。

### 3. 模型契约与失败处理

模型接入拆成四类契约：**介入判断、共享回复、安全分类、性格编译**。输出经过 JSON 解析、结构校验和业务规则检查；异常、超时或不合规结果会进入对应的降级路径。

后端还包含调用预算、有限重试、消息幂等与回复关联，以及调用耗时、用量和结果等元数据记录。高风险分类结果不会直接当作面向用户的自由文本展示，安全回应使用固定模板。这些机制不等于已经完成生产级安全评估。

### 4. DeepSeek 接入

支持 OpenAI 兼容的 Chat Completions 接口，已加入 DeepSeek 的可选 `thinking` 参数。模型配置为空时使用离线模拟客户端，方便运行界面和自动化测试；模拟回复不代表真实模型效果。

在本地根目录 `.env` 中配置：

```dotenv
MODEL_BASE_URL=https://api.deepseek.com
MODEL_API_KEY=在本地填写你自己的密钥
MODEL_NAME=deepseek-v4-flash
MODEL_THINKING_MODE=disabled
MODEL_TIMEOUT_SECONDS=60
```

以上密钥行只是说明，不能直接用于调用。三个 `MODEL_BASE_URL`、`MODEL_API_KEY`、`MODEL_NAME` 字段必须同时填写；修改后重启后端。其他供应商不支持 `thinking` 时，请不设置 `MODEL_THINKING_MODE`。接口说明见 [DeepSeek 官方文档](https://api-docs.deepseek.com/guides/thinking_mode/)。

**真实模型调用会把相关聊天上下文发送给所配置的模型服务商，并产生 API 费用。** 不要把 `.env`、密钥、会话信息或聊天数据库提交到 Git。

## 当前实现边界

| 已实现的核心链路 | 后续计划 / 尚未接入 |
| --- | --- |
| 匿名身份、双人邀请、共同事件 | 正式账号恢复与通知体系 |
| 三日孵化、共同命名 | 孵化后的每日投喂与完整养成玩法 |
| 共享聊天、受控宠物 Agent | 单人私聊、长期记忆检索、周回忆 |
| 初始性格、证据约束的性格演化 | 自主工具调用、外部任务执行 |
| 本地运行、接口与端到端测试 | 生产数据库、多实例部署与公网运营 |

截图中的「今日任务」页面保留了后续养成入口，但明确提示尚未接入；请不要将其理解为已经完成的投喂或成长系统。

## 技术结构

| 层 | 技术 / 职责 |
| --- | --- |
| 前端 | Next.js、React、TypeScript、Tailwind CSS；移动端界面与消息轮询 |
| 后端 | FastAPI、Pydantic、SQLAlchemy；身份、双人关系、事件与 Agent 编排 |
| 数据 | SQLite 本地存储，Alembic 数据库迁移 |
| 模型 | OpenAI 兼容 HTTP 客户端 / 离线模拟客户端 |
| 测试 | pytest、Ruff、mypy、Playwright |

```text
backend/
  app/api/                API 路由与输入输出结构
  app/modules/            双人关系、孵化、聊天、性格与风险规则
  app/services/prompts/   四类模型契约与提示词
  alembic/                数据库结构迁移，不包含用户数据
  tests/                  后端测试与模拟样例
frontend/
  app/                    正式页面与 /mvp 交互原型
  src/components/         家园、聊天、事件和命名等组件
  public/hipaw/           项目像素资源
  tests/                  双人流程端到端测试
prototypes/               独立交互原型与素材
docs/images/              README 产品截图
```

## 本地运行

需要 **Python 3.11、Node.js 22、npm 10**。在项目根目录执行：

```bash
python3.11 -m venv .venv
./.venv/bin/pip install -r backend/requirements.lock
./.venv/bin/pip install --no-deps -e backend
cp .env.example .env
npm --prefix frontend ci
```

将 `.env` 的 `SESSION_SECRET` 替换为自己生成的足够长随机值；想先体验离线流程，可保持三个模型字段为空。仓库不附带数据库，首次运行从空白身份与数据开始。

终端一，初始化并启动后端：

```bash
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8010
```

终端二，启动前端：

```bash
cd frontend
npm run dev -- --port 3000
```

打开 [localhost:3000](http://localhost:3000)，使用普通窗口和无痕窗口分别模拟两名用户。仅打开同一浏览器的两个普通标签页会共享身份。

前端默认代理到后端 `8010` 端口。如更换后端端口，需要在启动前端的环境中设置 `BACKEND_URL`，不能只修改项目根目录 `.env` 后就假定 Next.js 已读取该字段。

### 本地测试时钟

三日流程默认按真实自然日推进。仅本地测试时，可在 `.env` 设置 `HIPAW_ENABLE_DEV_CLOCK=1`；恢复正常运行应改回 `0`，并清空 `HIPAW_FAKE_NOW`。

测试时钟由后端全局共享，不是每个账号独立的时间。多窗口测试请只在一个窗口调整，随后刷新两边；避免用旧页面或固定时间把时钟调回过去。不要在公网环境开启此接口。

## 自动化验证

后端（项目根目录）：

```bash
./.venv/bin/python -m pytest backend/tests
./.venv/bin/ruff check backend/app backend/alembic backend/tests
./.venv/bin/mypy --config-file backend/pyproject.toml backend/app
```

前端：

```bash
cd frontend
npm run typecheck
npm run lint
npm run build
npx playwright install chromium
npm run test:e2e
```

端到端测试使用独立的 `backend/data/e2e.db`，会重建该测试库，并占用 `3000`、`8010` 端口；不要把真实数据放进测试库。自动化测试主要验证程序规则和模拟模型行为，不替代真实模型效果评估。

## 发布与数据说明

本仓库提供项目代码、运行素材、测试样例和产品截图，不包含开发机的 API Key、真实 `.env`、本地账号库、会话文件或聊天数据库。测试代码里的模拟身份和固定测试凭据仅用于隔离测试。

公开源码不等于已经部署在线服务。当前 SQLite 与开发运行方式适合本地体验；正式部署前仍需处理 HTTPS、数据库、访问控制、备份、隐私与安全评估。项目尚未单独指定开源许可证。
