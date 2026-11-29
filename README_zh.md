<h1 align="center">AlphaCore</h1>

<p align="center"><strong>面向 Alpha 生态的共享执行运行时、沙箱工具、存储与交互接口。</strong></p>

<p align="center">
  <a href="#共享基础设施">核心能力</a> ·
  <a href="#生态协作方式">生态系统</a> ·
  <a href="#应用与推理服务">应用与服务</a> ·
  <a href="#安装">安装</a> ·
  <a href="docs/README.md">文档</a> ·
  <a href="#许可证">许可证</a>
</p>

<p align="center"><a href="README.md">English</a> | 中文</p>

**AlphaCore** 为 [AlphaApollo](https://github.com/tmlr-group/AlphaApollo)、[AlphaDiana](https://github.com/tmlr-group/AlphaDiana) 与 [AlphaHebe](https://github.com/tmlr-group/AlphaHebe) 提供共享的执行基础设施。它将模型适配器、沙箱化工具执行、作用域记忆、环境契约、内容寻址存储，以及可选的 CLI、Workbench 与推理服务接口整合为模块化的 Python 包。基础库 `alphacore` 没有任何强制运行时依赖，您可以按工作负载实际需要按需安装对应能力。

## 共享基础设施

| 能力模块 | AlphaCore 提供的能力 | 契约与入口 |
| --- | --- | --- |
| **模型生成与推理** | 为 OpenAI 兼容接口、Codex 与 `verl` 提供统一 API，同时支持 Hugging Face 批量推理以及面向视觉-语言-动作（VLA）模型的 OpenPI 连接。 | [生成边界契约](docs/generation-boundary.md) · [Hugging Face 运行时](docs/huggingface-extraction.md) |
| **工具与沙箱执行** | 在本地、Docker 与无根（rootless）Podman 沙箱中提供内置 Bash 与文件工具，支持输出限长、任务取消以及所属进程清理。 | [执行边界契约](docs/execution-boundary.md) · [Bash 执行器](alphacore/execution/tools/builtins/bash.py) |
| **记忆系统** | 支持单次运行内对结论、结果与失败记录的作用域检索，并可选支持同一任务跨次运行的持久化记忆。 | [记忆边界契约](docs/memory-boundary.md) |
| **环境契约** | 为 MuJoCo 场景与远程机器人后端提供强类型的机器人动作与观测定义，并为工具环境与生物学（Biology）记录提供共享生命周期契约。 | [环境契约](docs/environment-contracts.md) |
| **存储与证据** | 提供内容寻址的产物存储、运行状态的原子写入、工作区与 SQLite 快照，以及面向 AlphaDiana 的原生工作区客户端支持。 | [存储边界契约](docs/storage-boundary.md) · [产物存储](alphacore/artifacts/store.py) · [工作区能力](docs/native-workspace-capabilities.md) |
| **身份与访问控制** | 提供作用域化工作区权限、可配置的出站 HTTP 事件投递，以及基于 wheel `RECORD` 清单的已安装包完整性校验。 | [工作区权限](alphacore/security/accounts_and_permissions.py) · [包身份校验](alphacore/security/package_verification.py) · [HTTP 事件回调](alphacore/http_targets/event_delivery.py) |

## 生态协作方式

AlphaCore 是 Alpha 生态中四个核心包之一。各下游系统均基于 AlphaCore 的契约构建，并各自提供面向具体工作负载的策略实现。

| 代码包 | 定位与职责 | 适用场景 |
| --- | --- | --- |
| **AlphaCore**（本仓库） | 模型适配器、沙箱化工具执行、记忆、存储、环境契约、CLI（`alphacore-cli`）、Workbench（`alphacore-gui`、`alphacore-tui`）以及推理服务（`alphacore-serving`）。 | 所有运行任务的基础依赖。 |
| [AlphaApollo](https://github.com/tmlr-group/AlphaApollo) | 深度智能体推理工作流、原生及外部智能体循环（如 Pi Coding Agent 与 Codex）、验证器、领域工具，以及覆盖数学（Math）、软件工程（Software）、生物学（Biology）与机器人（Robotics）的运行记录。 | 求解任务与运行智能体工作流。 |
| [AlphaDiana](https://github.com/tmlr-group/AlphaDiana) | 基准数据集、权威评测器以及轨迹或组件级分析。私有参考答案始终保留在评测侧。 | 带评分的基准评测。 |
| [AlphaHebe](https://github.com/tmlr-group/AlphaHebe) | Harness 搜索（提示词与工作流优化）以及模型训练。 | 优化执行框架（harness）或提升模型能力。 |

关于跨包边界的详细说明，请参阅[公共接口文档](docs/public-interfaces.md)。

## 应用与推理服务

各个用户界面与共享推理网关均作为独立包发布。您可以仅安装所需的接口，并参考对应指南配置后端。

| 使用场景 | 包名 | 命令与使用指南 |
| --- | --- | --- |
| 在命令行中运行工作流、执行基准评分或优化 harness | `alphacore-cli` | [`alpha-workflow`, `alpha-eval`, `alpha-optimize`](https://github.com/tmlr-group/AlphaCore/blob/main/alphacore/interfaces/cli/README.md) |
| 在浏览器中发起任务或浏览评测结果 | `alphacore-gui` | [`alpha-workbench`, `alpha-evaluation-dashboard`](https://github.com/tmlr-group/AlphaCore/blob/main/alphacore/interfaces/gui/README.md) |
| 在终端中使用 Workbench | `alphacore-tui` | [`alpha-tui`](https://github.com/tmlr-group/AlphaCore/blob/main/alphacore/interfaces/tui/README.md) |
| 通过 HTTP 提供带准入控制与优雅排空（draining）能力的共享模型推理服务 | `alphacore-serving` | [`python -m alphacore_serving serve --config gateway.json`](https://github.com/tmlr-group/AlphaCore/blob/main/alphacore/serving/README.md) |

使用 `qpool` 查看推理服务副本状态或申请容量（参见 [`qpool` 命令参考](docs/qpool.md)）。

## 安装

AlphaCore 使用 Conda 管理 **Python 3.10+** 环境（以下示例使用 **Python 3.12**）。创建 Conda 环境并从源码目录安装基础库：

```bash
conda create -n alphacore python=3.12 pip -y
conda activate alphacore

git clone https://github.com/tmlr-group/AlphaCore.git
cd AlphaCore
python -m pip install --upgrade pip
python -m pip install -e .
```

按需安装可选扩展依赖（如 `memory`、`execution`、`records`、`generation`、`robotics` 或 `bio`）或配套接口包：

```bash
python -m pip install -e ".[memory,records]"
python -m pip install -e alphacore/interfaces/cli
```

完整的扩展组合、浏览器/终端 Workbench 以及推理服务的安装配置，请参阅 [INSTALL.md](INSTALL.md) 与[安装配置指南](docs/getting-started.md#choose-an-installation)。

## 仓库目录结构

```text
.
├── alphacore/
│   ├── generation/          模型适配器与 Hugging Face 推理
│   ├── execution/           工具、进程、沙箱与工作目录管理
│   ├── workspace_client/    AlphaDiana 工作区 HTTP 客户端与 MCP 工具
│   ├── security/            账号权限与已安装包校验
│   ├── model_content/       模型内容长度限制与答案提取
│   ├── storage/             文件、租约、摘要与 SQLite 快照
│   ├── http_targets/        可配置的事件与对象投递目标
│   ├── environments/        共享环境契约
│   ├── memory/              作用域检索与持久化记忆
│   ├── artifacts/           运行输出的内容寻址类型与存储
│   ├── interfaces/          独立的 CLI、GUI 与 TUI 包
│   ├── serving/             独立的 HTTP 推理网关包
│   ├── readonly_mapping.py  深度只读映射结构
│   ├── stable_json.py       确定性 JSON 序列化与摘要计算
│   └── trace_encoding.py    OpenTelemetry span 与批量编码
├── docs/                    使用指南与边界契约文档
├── scripts/                 Wheel 打包校验脚本
├── tests/                   基础库测试套件
└── pyproject.toml           包元数据、依赖项与可选扩展定义
```

公共导入路径请参见[模块布局与兼容性说明](docs/module-layout.md)。

## 开发与验证

在完整 Git 仓库的已激活环境中运行基础测试与代码规范检查套件：

```bash
python -m pip install -e ".[dev]"
python -m pytest tests -q -ra
ruff check alphacore tests scripts
ruff format --check alphacore tests scripts
```

应用层测试位于 `alphacore/interfaces/` 与 `alphacore/serving/` 下的各自包目录中。有关 wheel 校验与 `.agents/skills/` 中的共享开发工作流，请参阅 [wheel 校验脚本](https://github.com/tmlr-group/AlphaCore/blob/main/scripts/check_wheel.py) 与 [Skills 指南](https://github.com/tmlr-group/AlphaCore/blob/main/SKILLS.md)。

## 文档

- [文档总览](docs/README.md) 与 [安装指南](INSTALL.md)
- [快速入门与安装配置](docs/getting-started.md)
- [公共接口](docs/public-interfaces.md) 与 [模块布局](docs/module-layout.md)
- 边界契约：[生成](docs/generation-boundary.md)、[执行](docs/execution-boundary.md)、[记忆](docs/memory-boundary.md)、[存储](docs/storage-boundary.md) 与 [环境](docs/environment-contracts.md)

## 许可证

AlphaCore 基于 [Apache 2.0 许可证](LICENSE) 发布。第三方版权与致谢声明见 [NOTICE.txt](NOTICE.txt)。
