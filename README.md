# 白银账簿 Silver Ledger v1.0.1

[![CI](https://github.com/Sage9203/Silver-Ledger/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sage9203/Silver-Ledger/actions/workflows/ci.yml)

白银账簿是《白银之城》国服的非商业、非官方抽卡记录工具。你可以在本机查看各卡池的保底进度、五星时间线和 UP 占比，也可以用 JSON、CSV 或 SPGF 交换破幕记录。

项目基于 [Wrhyija1379 的 SilverPalaceGachaStats](https://github.com/Wrhyija1379/SilverPalaceGachaStats) 独立开发。感谢原作者和贡献者提供国服同步、本地存储和统计功能。

从左侧导航查看总览、筛选破幕记录、录入珍宝活动或管理备份。「设置」可切换深色、浅色和跟随系统，折叠导航栏后也能通过图标切换页面。

## 下载与启动

[下载 Windows x64 便携版 v1.0.1](https://github.com/Sage9203/Silver-Ledger/releases/download/v1.0.1/Silver-Ledger-1.0.1-windows-x64.zip) · [发行说明与 SHA256](https://github.com/Sage9203/Silver-Ledger/releases/tag/v1.0.1)

v1.0.0 用户如遇五池均提示「无法连接游戏登录服务」，请升级到 v1.0.1 并将快捷方式指向新目录。无需调整代理或安装证书。

1. 完整解压 ZIP，保留 `_internal` 文件夹。无需安装 Python 或 Git。
2. 双击 **白银账簿.exe**。如果系统缺少 WebView2 或独立窗口打不开，请双击 **白银账簿（浏览器版）.exe**。
3. 两个入口共用当前 Windows 用户的账簿。更新前请在「数据管理」中立即备份，退出旧版后解压到新目录。换电脑请迁移整本备份，普通记录交换文件不含珍宝活动。

## 记录与统计

- 同一秒抽到多个相同物品时，保留实际次数。如果再次同步时同一组记录的顺序发生冲突，保留原顺序并提示暂时无法确定保底进度。
- 两段抽取历史无法确认衔接时，仍可查看记录，暂不显示精确保底和剩余抽数。后续同步补齐衔接信息，或出现新的有效保底重置后，可以恢复计算。
- 分批导入新旧记录时，两种导入顺序都能识别未衔接的区段。恢复 JSON、CSV 备份和删除区段首条记录时，保留影响统计判断的信息。

## 从源码运行（开发者）

准备好 Git 和 Python 3.13，在 PowerShell 中执行以下命令。

```powershell
git clone https://github.com/Sage9203/Silver-Ledger.git
cd Silver-Ledger
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

浏览器会自动打开本地页面。下次在项目目录运行最后一行即可。点击右上角「退出」或按 Ctrl+C 停止服务。只关浏览器标签页会保留服务。

### 从源码启动桌面版

在项目虚拟环境中运行 `python -m pip install -r requirements-desktop.txt`。两个快捷方式都指向项目内的 `.venv\Scripts\pythonw.exe`，在目标后加空格和带引号的 `desktop.py` 完整路径。

- **白银账簿**　直接启动，优先使用系统已有的 WebView2 Runtime，启动失败时自动改用默认浏览器。
- **白银账簿（浏览器版）**　在目标末尾再加 ` --browser`。优先使用默认浏览器的独立窗口，其他浏览器使用普通标签页。单独使用浏览器版只需安装 `requirements.txt`。
- **切换与退出**　两个入口共用 `%LOCALAPPDATA%\Silver Ledger\ledger.sqlite`、外观和备份，不会自动迁移命令行版数据。再次启动可恢复窗口。浏览器版已打开时会复用该服务，回到桌面版前先退出浏览器版。独立窗口可直接关闭。普通标签页请点右上角「退出」，这会停止所有共用窗口的服务。
- **窗口设置**　位置和大小保存在账簿目录的 `window.json`，WebView2 使用独立的 `WebView2` 子目录。桌面宿主使用 [pywebview](https://github.com/r0x0r/pywebview)（BSD-3-Clause）与 [pythonnet](https://github.com/pythonnet/pythonnet)（MIT），不附带浏览器运行时。

- **从游戏同步**　先在这台电脑上登录过国服 PC 客户端，再点击「同步记录」。同步时程序使用本机客户端登录状态访问游戏的破幕记录服务。
- **离线使用**　在「数据管理」中新建空白档案，导入 JSON、CSV 或手动补录。查看已保存的统计无需登录游戏。
- **珍宝活动**　在「拾星入夜」页粘贴、拖入或选择游戏抽取记录截图，核对后确认保存。优先使用 16∶9 完整画面或紧贴表格的裁剪图。Windows 本机中文 OCR 只在识别时运行，不保存截图。也可按顺序点选奖品，时间可留空。试算只使用勾选的奖品集合，不修改历史。
- **活动备份**　保存变更后自动备份整本账簿，单独保留最近 10 份。普通 SPGS JSON 和 CSV 只含破幕记录，迁移活动记录请使用整本备份。
- **整本账簿**　在「数据管理」中立即备份、打开目录或选择历史备份。确认恢复会替换所有档案，可选择「恢复前」撤回。桌面备份位于 `%LOCALAPPDATA%\Silver Ledger\backups`，换电脑时可将备份原名复制到新机的备份目录，刷新后恢复。
- **自动保护**　启动、同步、录入或导入时检查变化，每天最多一份日常备份。日常、导入前、删除档案前三类分别保留最近 10 份。手动、升级前和恢复前备份不自动清理。建议另存重要备份到其他磁盘。
- **备份记录**　命令行版默认数据库为 `data/gacha.db`。更新或更换目录前，建议先导出 JSON 并另存。数据库和备份可能含有账号信息，请勿公开上传。

## 和其他工具交换记录

在「数据管理」选择「导入文件」，核对目标档案和预计新增条数后确认。含账号的文件会关联未绑定的档案，已有其他账号的档案请勿混用。CSV 不含账号。手动补录时输入部分名称即可选择候选，选中后自动填写类型和星级。当期 UP 需自行确认。未收录的物品可以直接输入。

| 文件 | 支持范围 |
| --- | --- |
| [侦探手账 v1.0.7](https://github.com/Heluowen/SilverPalace-Toolkit/blob/v1.0.7/src/silver_palace/models/schema.py) SPGF 1.0 | 国服五池双向交换。多账号文件每次选一个。导出当前档案，无 UID 时临时填写。按来源顺序、批内序号升序排列，无法区分的同秒记录标为待核对。 |
| [AixLnyt](https://github.com/AixLnyt/silver-palace-toolkit/blob/8a39c19/docs/export-format.md) 1.0 / 1.1 | 导入单池或多池 JSON。保留服务器原时间和原语言。未提供区服，请为每个区服单独建档，避免混用不同语言。 |
| [NekoGame v2.4.2](https://github.com/Summer-Neko/NekoGame/blob/v2.4.2/src/utils/analysisGacha/silverRecords.js) | 导入国服 v4.0 的 silverpalace 段。反向可用账簿 JSON。 |

SPGF 的国服标记不区分具体服务器，导入前请核对 UID。同秒重复按出现次数合并，不将物品编号当成抽取编号。文件缺少 UP 时，限时四、五星显示待核对，未知五星不计为非 UP。迁移破幕记录优先使用账簿 JSON。白银账簿导出的 SPGF 在有争议的记录上使用可选字段 `silver_ledger.order_unknown` 和 `silver_ledger.gap_before`，两者均为本工具扩展。第三方工具可能忽略或删除这些信息，转存后无法凭空恢复，保底可能显示不准。SPGF 只保留已识别的标识、手动覆盖标志和可用顺序，不传递任意扩展字段。完整迁移所有档案和珍宝活动请使用整本备份。

本地候选表按[侦探手账词典](https://github.com/Heluowen/SilverPalace-Toolkit/blob/1b7cea5/configs/items.json)的名称、交换标识及星级整理（MIT，Copyright (c) 2026 SilverPalace-Toolkit Contributors，许可全文见 [LICENSE](LICENSE)），使用 [SilverPalaceWiki](https://github.com/mc-ctrl/SilverPalaceWiki/blob/1ffff38/README.zh-CN.md) 和 NekoGame 交叉核对。仅收录一致的 59 项。游戏数据及素材权利归原权利人所有。运行时无需访问这些网站。

## 开发与测试

安装上述依赖后，在项目根目录执行。前端测试只需 Node.js，无需安装 npm 包。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/test_web.js
```

开发时可在启动前设置 `$env:SPE_GACHA_DB = "$PWD\data\dev.sqlite"`，使用单独的测试库。参见[协作说明](AGENTS.md)和[长期方向](ROADMAP.md)。

## 构建 Windows x64 便携发行包

构建时检查 Python 的 TLS 初始化。若构建环境附带 `codex-rejected-cas.pem`，构建脚本会将该拒信清单原样打包，并在生成 SHA256 前校验 ZIP 中的内容。发布前请从最终 ZIP 解压，在隔离账簿上分别用两个入口完成五池同步和重复同步，确认未新增重复记录。

在 Windows x64 的独立 Python 3.12 虚拟环境中安装 `packaging/requirements-build.txt`，在项目根目录运行 `python packaging/portable.py <新的输出目录>`。构建脚本核对本机 `web/local-brand/` 下两个雾宁图标文件的 SHA256，再生成 ZIP 和校验文件。素材不随源码提交，没有这两份文件时仍可直接从源码运行原创图标版。

## 许可与致谢

代码采用 [MIT 许可证](LICENSE)，保留 SilverPalaceGachaStats 贡献者的版权声明。运行依赖 [Requests](https://github.com/psf/requests) 和 [cryptography](https://github.com/pyca/cryptography) 各自遵循其项目许可证。

白银账簿是非商业、非官方的玩家工具，与《白银之城》开发商、发行商无隶属关系。

Windows 便携版的雾宁图标取自[《白银纪事 Vol.3》官方表情](https://www.taptap.cn/moment/883308272482781504?group_id=955839)第二排第四张，经去背和尺寸适配制成。《白银之城》的角色、表情及相关美术归乐元素及其他原权利人所有。项目代码采用 MIT 许可，游戏素材及衍生图标不在该许可范围内。

如权利人对素材使用提出异议，维护者将立即移除或替换相关素材。

**切换到原创图标**　退出程序，将 `_internal/web/local-brand/` 移到包外并重新启动，窗口与页面会使用原创账簿图标。桌面快捷方式可手动选择 `_internal/web/ledger.ico`。EXE 内嵌图标固定。源码版默认使用原创图标。
