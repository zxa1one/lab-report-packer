# 实验报告排序打包助手 (Lab Report Packer)

[![Build & Release](https://github.com/zxa1one/lab-report-packer/actions/workflows/build.yml/badge.svg)](https://github.com/zxa1one/lab-report-packer/actions/workflows/build.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-lightgrey.svg)](https://github.com/zxa1one/lab-report-packer/releases/latest)

一款面向班长、学习委员和助教的**跨平台（Windows / macOS）完全离线本地桌面程序**。用于批量收集整理班级的 Word（`.docx` / `.doc`）与 PDF（`.pdf`）实验报告，按学号自动识别并排序、统一规整重命名、班级名单核对，并一键打包成标注好班级的 ZIP 压缩包。

## 直接下载（免安装 Python，下载即用）

前往 **[GitHub Releases 最新版本页面](https://github.com/zxa1one/lab-report-packer/releases/latest)** 下载对应系统的安装包：

| 平台 | 下载文件 | 使用方式 |
| :--- | :--- | :--- |
| **Windows 10 / 11** | `LabReportPacker-Windows.exe` | 双击直接运行（如遇 SmartScreen 提示，点「更多信息 → 仍要运行」） |
| **macOS（Apple Silicon）** | `LabReportPacker-macOS.zip` | 解压后双击 `实验报告排序打包助手.app`（首次打开见下方说明） |
| **源码直接运行（含 Intel Mac）** | 克隆或下载源码 ZIP | 双击 `启动程序_macOS.command` 或 `启动程序_Windows.bat`，零第三方依赖离线运行 |

> **macOS 首次打开提示「无法验证开发者」或「已损坏」？**
> 因个人开源软件未购买 Apple 开发者公证证书，首次运行可执行以下任一方式放行：
> - 方法 1：右键点击 `实验报告排序打包助手.app` → 选择「打开」；
> - 方法 2：打开终端执行 `xattr -cr /你的路径/实验报告排序打包助手.app` 后即可正常双击打开。

## 核心功能

1. **多渠道智能识别学号与姓名**
   - 优先从文件名精确匹配班级名单中的学号或通过正则自动提取学号（自动规避日期与手机号干扰）；
   - 文件名漏写学号时，自动通过文件名中的姓名反查班级名单；
   - 文件名既无学号也无姓名时，自动读取 Word（`.docx` / `.doc`）和 PDF（`.pdf`）正文（含封面表格、页眉页脚）提取学号与姓名；
   - 仍无法识别的文件会在列表中醒目标注，支持在表格行内直接手动补填并自动联动名单姓名、重新排序。
2. **班级名单导入与提交核对**
   - 支持直接导入 `.xlsx`（Excel）、`.csv`（自动兼容 UTF-8 与 Windows GBK）、`.tsv`、`.txt`，或直接从 Excel / WPS / 群聊复制粘贴名单；
   - 自动统计**已交人数、未交名单、重复提交、名单外文件**；
   - 支持**一键复制未交名单催交文案**，直接粘贴到班级 QQ / 微信群；
   - 同一同学重复提交多份文件（如初版与终版）时，默认自动保留较新/终版并跳过旧版，可随时手动勾选切换。
3. **统一规整重命名与排序**
   - 支持按**学号升序**（默认）、学号降序、班级名单顺序排列；
   - 默认统一规整重命名为 `{学号}_{姓名}_{实验名}.docx/pdf`，也支持 `{序号}_{学号}_{姓名}_{实验名}` 等自定义模板；
   - 自动按班级名与实验名标注压缩包（如 `计科2301班_实验三.zip`），默认在压缩包内建同名文件夹，防止老师解压散落，并自动记住上次的班级名、模板与名单。
4. **苹果质感界面与暗色模式**
   - 完全离线本地运行，零外网依赖、无隐私上传；
   - 支持**自动跟随系统 / 浅色 / 苹果黑曜石深色模式**一键平滑切换，配备磨砂玻璃质感、分段弹性滑块、Apple Toggle 开关与丝滑交互动效。

## 源码直接运行（零第三方依赖）

核心引擎全部基于 Python 3 标准库实现，**无需联网、无需 `pip install`** 即可直接运行：

- **macOS**：双击 `启动程序_macOS.command`，或在终端运行：
  ```bash
  python3 app.py
  ```
- **Windows**：双击 `启动程序_Windows.bat`，或在命令行运行：
  ```bash
  python app.py
  ```

## 本地打包独立软件

- **macOS**：运行 `./scripts/build_mac.sh` 生成 `dist/实验报告排序打包助手.app` 与 `dist/LabReportPacker-macOS.zip`
- **Windows**：运行 `scripts\build_win.bat` 生成 `dist\LabReportPacker-Windows.exe`
- **GitHub Actions 自动发布**：推送任意 `v*` 标签（如 `git tag v1.0.1 && git push origin v1.0.1`）即可自动编译并发布双端安装包到 GitHub Releases。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
