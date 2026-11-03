# 声桥 VoiceBridge

Windows 桌面实时语音翻译工具，当前交付版本为 **0.9.1**。

**[下载安装包与完整发行附件](https://github.com/espinosacenterfold-rgb/voicebridge/releases/tag/v0.9.1)** · [使用指南](docs/使用指南.md) · [部署指南](docs/部署指南.md) · [开发与构建](docs/开发与构建.md) · [架构说明](docs/架构说明.md) · [版本记录](CHANGELOG.md)

持续收音后自动完成中文识别、文字翻译与英语播放。支持录制本人的声音档案，并使用本地声音克隆模型生成英语；处理仍有数秒延迟，不承诺零延迟。

## 功能

- 实时翻译、声音档案、音频设备、AI 服务和运行记录五个页面。
- 本地语音识别和声音克隆；文字翻译使用用户配置的 API。
- 可自填 Chat Completions 兼容接口的地址、模型与 Key。
- 接口 Key 仅用于当前运行；地址和模型等非密钥设置保存在本机。
- 可查看处理阶段、接口反馈、耗时与诊断记录。
- Windows 安装包自动创建桌面及开始菜单快捷方式。

当前语音流程为中文到英语；通用界面不表示已支持任意语言对。iPhone / TikTok 外部音频输入链路尚未完成实机验证。

## 使用与分发

普通用户在 Releases 下载 `VoiceBridge-Setup-0.9.1.exe`，安装后打开“声桥”。安装包包含模型与 Python 运行环境，无需另装 Python。安装包尚未进行企业代码签名。

本仓库用于托管源码；软件在 Windows 电脑本地运行。上传源码不会将桌面程序转换为网页应用。

个人声音档案、设置和日志保存在 `%LOCALAPPDATA%\TkTranslator`，不属于通用源码或安装包。请勿把真实 Key、个人录音、声音档案或运行日志提交到仓库。

安装包与模型等大型文件不加入 Git 源码目录。EXE 可单独作为 GitHub Release 附件分发；依赖和模型再分发须保留各自许可。

## 源码入口

| 文件 | 用途 |
| --- | --- |
| `desktop_ui.py` | 界面布局、主题与导航 |
| `speech_app.py` | 桌面交互与连续翻译流程 |
| `speech_engine.py` / `natural_voice.py` | 本地语音引擎与自然声音生成 |
| `voice_setup.py` / `voice_profiles.py` | 本人声音录制与档案管理 |
| `service_settings.py` / `text_gateway.py` | 自定义 AI 接口与文字翻译 |
| `diagnostics.py` | 日志及诊断 |
| `installer/` | Windows 原生启动器与 NSIS 安装脚本 |
| `assets/` | 品牌标识、图标及字标 |

## 开发与构建现状

**仅克隆本仓库不能直接运行完整语音程序或重建安装包。** Python 运行环境、模型权重和构建缓存未纳入源码。

`build_windows_installer.py` 支持通过 `--base-app` 指定已安装的 0.9.1 应用目录，通过 `--nsis-dir` 指定 NSIS 工具目录，并用 `--check-only` 在编译前校验完整基线。这样可复用 Releases 内已提供的模型和运行环境，无需取得原开发电脑的构建缓存。具体命令见 [开发与构建](docs/开发与构建.md)。

此外保留历史构建入口：

- `build_speech_bundle.py`：基础语音包构建。
- `build_employee_package.py`：加入自然声音模型与运行环境。
- `build_windows_installer.py`：使用指定的已安装应用或便携基线、Windows C# 编译器和 NSIS 构建安装包。

基础离线回归只需 Python 3.12 和 `requirements-dev.txt`；Windows 下先设置 `$env:PYTHONUTF8 = '1'`，再执行 `python -m pytest -q tests`。这类测试不消耗 API 额度，也不代表麦克风、硬件回传或真实模型已经实测。仓库暂未配置 GitHub Actions 自动打包。

`distribution/` 提供当前发行包依赖清单、30 个运行环境包版本、固定模型来源、安装包哈希及 9,121 个文件的校验清单。完整模型和运行环境在 Release 安装包内，不放入 Git 历史。旧版复现与测试文档保留作历史资料，以本 README 和 `docs/` 为当前说明。

## 许可与第三方内容

项目新编写代码的许可说明见 [LICENSE-research-tools.txt](LICENSE-research-tools.txt)。该文件不重新许可第三方代码、模型、词典、声音或服务。

依赖来源及模型许可记录见 [第三方与模型说明.md](第三方与模型说明.md) 和 `evidence/`。完整发行包还需保留其中的 `licenses/`、模型卡和依赖清单。
