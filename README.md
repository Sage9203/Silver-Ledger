# 白银账簿 Silver Ledger

[![CI](https://github.com/Sage9203/Silver-Ledger/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sage9203/Silver-Ledger/actions/workflows/ci.yml)

白银账簿是《白银之城》国服的非官方抽卡记录工具。你可以在本机查看各卡池的保底进度、五星时间线和 UP 占比，也可以用 JSON 或 CSV 备份、恢复记录。

项目基于 [Wrhyija1379 的 SilverPalaceGachaStats](https://github.com/Wrhyija1379/SilverPalaceGachaStats) 独立开发。感谢原作者和贡献者提供国服同步、本地存储和统计功能。项目仍处于早期开发阶段。

从左侧导航查看总览、筛选破幕记录、录入珍宝活动或管理备份。「设置」可切换深色、浅色和跟随系统，折叠导航栏后也能通过图标切换页面。

## 这一版改进了什么

- 同一秒抽到多个相同物品时，保留实际次数。如果再次同步时同一组记录的顺序发生冲突，保留原顺序并提示暂时无法确定保底进度。
- 两段抽取历史无法确认衔接时，仍可查看记录，暂不显示精确保底和剩余抽数。后续同步补齐衔接信息，或出现新的有效保底重置后，可以恢复计算。
- 分批导入新旧记录时，两种导入顺序都能识别未衔接的区段。恢复 JSON、CSV 备份和删除区段首条记录时，保留影响统计判断的信息。

## 在 Windows 上运行

准备好 Git 和 Python 3.13，在 PowerShell 中执行以下命令。

```powershell
git clone https://github.com/Sage9203/Silver-Ledger.git
cd Silver-Ledger
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

浏览器会自动打开本地页面。下次在项目目录运行最后一行即可。点击右上角「退出」或按 Ctrl+C 停止服务。只关浏览器标签页会保留服务。

**Windows 桌面模式**　也可将项目内的 `.venv\Scripts\pythonw.exe` 建为快捷方式，在目标后加一个空格和用双引号括起的 `desktop.py` 完整路径。双击优先打开 Brave、Edge 或 Chrome 的独立应用窗口，再次双击可恢复窗口。未找到兼容浏览器时使用系统默认浏览器。关闭独立窗口或按 Alt+F4 会在当前写入结束后停止服务。普通浏览器标签页请使用「退出」。桌面模式单独使用 `%LOCALAPPDATA%\Silver Ledger\ledger.sqlite`，不会自动迁移命令行版的数据。

- **从游戏同步**　先在这台电脑上登录过国服 PC 客户端，再点击「同步记录」。同步时程序使用本机客户端登录状态访问游戏的破幕记录服务。
- **离线使用**　在「数据管理」中新建空白档案，导入 JSON、CSV 或手动补录。查看已保存的统计无需登录游戏。
- **珍宝活动**　在「拾星入夜」页粘贴、拖入或选择游戏抽取记录截图，核对后确认保存。优先使用 16∶9 完整画面或紧贴表格的裁剪图。Windows 本机中文 OCR 只在识别时运行，不保存截图。也可按顺序点选奖品，时间可留空。试算只使用勾选的奖品集合，不修改历史。
- **活动备份**　保存变更后自动备份整本账簿，单独保留最近 10 份。普通 SPGS JSON 和 CSV 只含破幕记录，迁移活动记录请使用整本备份。
- **整本账簿**　在「数据管理」中立即备份、打开目录或选择历史备份。确认恢复会替换所有档案，可选择「恢复前」撤回。桌面备份位于 `%LOCALAPPDATA%\Silver Ledger\backups`，换电脑时可将备份原名复制到新机的备份目录，刷新后恢复。
- **自动保护**　启动、同步、录入或导入时检查变化，每天最多一份日常备份。日常、导入前、删除档案前三类分别保留最近 10 份。手动、升级前和恢复前备份不自动清理。建议另存重要备份到其他磁盘。
- **备份记录**　命令行版默认数据库为 `data/gacha.db`。更新或更换目录前，建议先导出 JSON 并另存。数据库和备份可能含有账号信息，请勿公开上传。

## 开发与测试

安装上述依赖后，在项目根目录执行。前端测试只需 Node.js，无需安装 npm 包。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/test_web.js
```

开发时可在启动前设置 `$env:SPE_GACHA_DB = "$PWD\data\dev.sqlite"`，使用单独的测试库。参见[协作说明](AGENTS.md)和[长期方向](ROADMAP.md)。

## 许可与致谢

代码采用 [MIT 许可证](LICENSE)，保留 SilverPalaceGachaStats 贡献者的版权声明。运行依赖 [Requests](https://github.com/psf/requests) 和 [cryptography](https://github.com/pyca/cryptography) 各自遵循其项目许可证。

本项目与游戏官方无隶属关系。《白银之城》的名称、商标和游戏内容归原权利人所有。
