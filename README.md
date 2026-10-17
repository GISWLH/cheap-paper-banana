<!-- readme-visual-refresh:banner -->
![cheap-paper-banana — hand-drawn project banner](assets/readme/banner.svg)
<!-- /readme-visual-refresh:banner -->

<div align="center">
  <h1>cheap-paper-banana</h1>
  <img src="assets/cheap-paper-banana-hero.png" alt="cheap-paper-banana hero" width="100%" />
</div>

<div align="center">
  <strong>A low-waste academic figure workspace for researchers.</strong>
  <br />
  面向中文用户的低消耗论文配图工作台：减少不必要的全文检索消耗，兼容更便宜的第三方 API，并提供 `cheap-paper-banana` 配图、`Banana` 文生图、图像精修三条工作流。
</div>

<br />

<div align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-F6C33B?style=flat-square&logo=python&logoColor=222" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FastAPI-auth%20gateway-8B5E1A?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Streamlit-drawing%20UI-EA5B2A?style=flat-square&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/Caddy-production%20proxy-D8A028?style=flat-square&logo=caddy&logoColor=222" alt="Caddy" />
  <img src="https://img.shields.io/badge/License-Apache--2.0-5A3810?style=flat-square" alt="Apache-2.0" />
</div>

## Why `cheap-paper-banana`?

这个项目的核心不是“再包一层 UI”，而是把论文配图过程里最容易浪费钱、浪费 token、浪费网络条件的部分收紧：

- 默认检索模式 `auto` 发送图注 + methodology 本地提取的关键词 / 结构 / 关键句，约 `~30k-40k tokens / candidate`
- 昂贵的 `auto-full` 仍然保留，但明确变成手动 opt-in，约 `~800k tokens / candidate`
- 内置对国内可达的第三方 API 路径支持，降低直接接官方服务的门槛
- `random` / `none` 两种零检索消耗模式仍然可用
- 外网部署走 `FRP -> Caddy -> FastAPI / Streamlit`，比直接把开发代理暴露出去稳得多

如果你想要的是“更省、更直接、更适合中文用户”的论文配图体验，这就是 `cheap-paper-banana` 的重点。

## What You Get

### 1. cheap-paper-banana Workspace

粘贴论文方法章节和图注，生成多组候选学术图：

- 5-agent 流水线：`Retriever -> Planner -> Stylist -> Visualizer <-> Critic`
- 支持并行生成 `1-20` 个候选方案
- 支持查看候选图在不同阶段的演化结果
- 支持 PNG 单图下载、ZIP 批量导出、JSON 结果保存
- 默认模式会优先走更便宜的“methodology 提取摘要检索”

### 2. Banana Workspace

直接输入 prompt，生成一张科研插图或封面视觉：

- 适合做 README 头图、方法概览图、信息图、海报视觉
- 支持 `1K / 2K / 4K`
- 支持 `16:9`、`21:9`、`1:1`、`9:16` 等比例
- 内置老张 API 的 Nano Banana 系列模型选项

### 3. Image Polish Workspace

上传已有图片做最后一轮润色：

- 图像放大
- 局部风格修正
- 细节重绘
- 论文提交前的高分辨率整理

## Screenshots

### Main Workspace

当前主工作台界面：

![Main workspace](assets/cheap-paper-banana-workspace.png)

### Landing Page

登录前首页与入口页：

![Landing page](assets/cheap-paper-banana-landing.png)

## Cost Control, On Purpose

默认检索策略是这个 fork 最重要的设计之一。

| Retrieval mode | Approx. cost per candidate | Meaning |
| --- | ---: | --- |
| `auto` | `~30k-40k tokens` | 发送图注 + methodology 提取的关键词 / 结构 / 关键句，性价比最高，默认推荐 |
| `auto-full` | `~800k tokens` | 发送完整 methodology，效果更强但非常贵 |
| `random` | `0` | 随机抽取参考，不调用检索模型 |
| `none` | `0` | 完全跳过参考检索 |

这部分在代码里也是真实落地的，而不是 README 文案：

- `agents/retriever_agent.py` 中 `auto` 会走本地 methodology 压缩提取，再把摘要送进检索
- `auto-full` 才会把完整 `content` 拼进 prompt
- UI 里已经给这两种模式加了显式费用提示

## Architecture

### Runtime stack

```text
Browser
  -> FastAPI (:8000 or :8001)
       - landing page
       - login
       - JWT cookie auth
       - /auth/check for Caddy
  -> Streamlit (:8501)
       - cheap-paper-banana workspace
       - Banana workspace
       - Image Polish workspace
```

### Recommended public path

```text
FRP -> Caddy -> FastAPI / Streamlit
```

不要把 FRP 直接打到开发态的 `/stream` 代理上。公网环境推荐使用仓库里的正式入口脚本和 `Caddyfile`。

### Core files

- `server.py`: FastAPI 登录、JWT Cookie、`/auth/check`、`/app` 路由
- `demo.py`: Streamlit 主界面，包含 3 个工作区
- `utils/paperviz_processor.py`: 5-agent 编排主流程
- `agents/`: Retriever / Planner / Stylist / Visualizer / Critic / Polish
- `providers/`: 文本 / 图像 Provider 抽象与 Evolink 参考实现
- `linux-dev.sh`: Linux 本地开发启动器
- `linux-start.sh`: Linux 正式入口启动器
- `Caddyfile`: 生产代理配置

## Quick Start

### Option A: One-click local launch

#### Windows

双击：

```text
win-start.bat
```

#### macOS

双击：

```text
mac-start.command
```

#### Linux local development

```bash
chmod +x linux-dev.sh
./linux-dev.sh
```

### Option B: Linux public / FRP entry

```bash
chmod +x linux-start.sh
./linux-start.sh
```

默认端口：

| Component | Default port |
| --- | ---: |
| Caddy public entry | `8000` |
| FastAPI internal | `8001` |
| Streamlit internal | `8501` |

### Option C: Manual setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

终端 1：

```bash
PB_DEV=true STREAMLIT_PORT=8501 \
  .venv/bin/uvicorn server:app --host 0.0.0.0 --port 8001
```

终端 2：

```bash
.venv/bin/streamlit run demo.py \
  --server.port 8501 \
  --server.address 127.0.0.1 \
  --server.baseUrlPath /stream
```

浏览器打开：

```text
http://127.0.0.1:8001
```

## First Login

开发默认账号密码来自 `server.py`：

- Username: `admin`
- Password: `paperbanana`

正式环境务必通过环境变量覆盖：

```bash
export PB_USER='your-user'
export PB_PASS='your-password'
export PB_SECRET='a-long-random-secret'
```

## Providers and Models

当前界面支持 3 种服务商切换：

| Provider | Use case | Network |
| --- | --- | --- |
| `evolink` | 默认推荐，国内更直接 | 无需翻墙 |
| `laozhang` | Banana / Nano Banana 系列图像生成 | 无需翻墙 |
| `gemini` | 官方 Gemini 路径 | 需要科学上网 |

默认图像模型配置大致如下：

- `evolink`: `nano-banana-2-lite`
- `gemini`: `gemini-2.0-flash-preview-image-generation`
- `laozhang`: `gemini-3.1-flash-image-preview`

说明：

- 本项目与 Evolink、老张 API 没有商业从属关系
- `providers/base.py` 已经定义了统一 Provider 接口
- 如果你要接新的第三方服务，最稳的方式是照着 `providers/evolink.py` 再实现一个 Provider

## Data and References

参考检索默认读取：

```text
data/PaperBananaBench/diagram/ref.json
data/PaperBananaBench/plot/ref.json
```

但这个 fork 做了更宽松的首启处理：

- 启动脚本会自动创建空的 `ref.json`
- 没有完整数据集时，依然可以先跑 UI
- 想完全跳过参考检索时，把模式切到 `none`

如果你要使用原始参考数据，请参考原项目 / Hugging Face 数据集说明。

## Configuration

### UI-first configuration

最简单的方式是在界面上填写：

- Provider
- API Key
- 文本模型
- 图像模型

### Optional config file

可以把：

```text
configs/model_config.template.yaml
```

复制为：

```text
configs/model_config.yaml
```

作为默认配置回退来源。

### Useful environment variables

| Variable | Meaning |
| --- | --- |
| `PB_SECRET` | JWT 签名密钥 |
| `PB_USER` / `PB_PASS` | 登录账号密码 |
| `PB_DEV` | 是否走开发模式 |
| `STREAMLIT_PORT` | Streamlit 端口 |
| `PUBLIC_PORT` | Caddy 对外端口 |
| `FASTAPI_PORT` | FastAPI 内部端口 |
| `EVOLINK_API_KEY` | Evolink API Key |
| `LAOZHANG_API_KEY` | 老张 API Key |
| `GOOGLE_API_KEY` | Gemini API Key |

## Deployment Notes

### Recommended

```text
FRP -> Caddy -> FastAPI / Streamlit
```

理由：

- Streamlit WebSocket 更稳定
- 登录鉴权统一由 FastAPI 处理
- `/auth/check` 可直接给 Caddy `forward_auth`
- 避免把开发代理路径直接暴露到外网

### Caddy requirement

`linux-start.sh` 依赖本机可用的 `caddy`：

- 系统 PATH 中有 `caddy`
- 或通过 `CADDY_BIN=/path/to/caddy ./linux-start.sh`
- 或放在 `runtime/bin/caddy`

## Project Layout

```text
.
├── agents/                  # 多 agent 逻辑
├── assets/                  # README 头图、截图、项目素材
├── configs/                 # 模型与 API 配置模板
├── data/                    # 参考数据
├── docs/                    # 开发记录与集成报告
├── providers/               # Provider 抽象与实现
├── utils/                   # 配置、调用封装、主处理器
├── demo.py                  # Streamlit UI
├── server.py                # FastAPI auth gateway
├── Caddyfile                # 生产代理
├── linux-dev.sh             # Linux 本地开发启动脚本
├── linux-start.sh           # Linux 公网入口脚本
└── README.md
```

## Development Notes

常用命令：

```bash
pip install -r requirements.txt
python -c "import ast; ast.parse(open('demo.py', encoding='utf-8').read()); print('OK')"
```

本地开发双进程：

```bash
.venv/bin/streamlit run demo.py --server.port 8501 --server.address 127.0.0.1 --server.headless true
.venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

## Credits

- Upstream repository: [PaperBanana](https://github.com/dwzhu-pku/PaperBanana)
- Upstream paper: [PaperBanana: Automating Academic Illustration for AI Scientists](https://huggingface.co/papers/2601.23265)
- Upstream dataset: [PaperBananaBench](https://huggingface.co/datasets/dwzhu/PaperBananaBench)

这个 fork 主要做了三类事情：

- 中文化工作流与更适合本地部署的入口
- 成本控制导向的检索与 Provider 选择
- 更完整的 FastAPI + Streamlit + Caddy 发布链路

## Citation

如果这个项目对你有帮助，也请引用原始论文：

```bibtex
@article{zhu2026paperbanana,
  title={PaperBanana: Automating Academic Illustration for AI Scientists},
  author={Zhu, Dawei and Meng, Rui and Song, Yale and Wei, Xiyu and Li, Sujian and Pfister, Tomas and Yoon, Jinsung},
  journal={arXiv preprint arXiv:2601.23265},
  year={2026}
}
```

## License

Apache-2.0

<!-- readme-visual-refresh:artwork-source -->
[Editable banner artwork · Excalidraw](assets/readme/banner.excalidraw)
<!-- /readme-visual-refresh:artwork-source -->
