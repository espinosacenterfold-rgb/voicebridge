# 声桥 VoiceBridge

Windows 桌面实时语音翻译工具，当前交付版本为 **0.9.1**。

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

普通用户应使用配套的 `VoiceBridge-Setup-0.9.1.exe`，安装后打开“声桥”。安装包尚未进行企业代码签名。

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

现有构建脚本保留了本地交付目录结构：

- `build_speech_bundle.py`：基础语音包构建。
- `build_employee_package.py`：加入自然声音模型与运行环境。
- `build_windows_installer.py`：以同级目录中的 `TkTranslator-employee-test-0.8` 已校验发行包为基线，使用 `local-build-cache/installer-tools` 中的 NSIS 构建 0.9.1 安装包；还需要 Windows C# 编译器。

这些脚本目前需要已有基线和缓存；仓库暂未配置 GitHub Actions 自动打包。旧版本的基础复现命令见 [语音源码复现.md](语音源码复现.md)，该文档不代表当前自然声音安装包已能在全新机器上一键构建。

## 许可与第三方内容

项目新编写代码的许可说明见 [LICENSE-research-tools.txt](LICENSE-research-tools.txt)。该文件不重新许可第三方代码、模型、词典、声音或服务。

依赖来源及模型许可记录见 [第三方与模型说明.md](第三方与模型说明.md) 和 `evidence/`。完整发行包还需保留其中的 `licenses/`、模型卡和依赖清单。
