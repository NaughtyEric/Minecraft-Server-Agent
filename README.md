# MCAgent · Minecraft 服务器管理

通过桌面窗口、终端或同机 Bot 管理一个 Minecraft Java 服务端。启停、日志摘要、玩家列表、快照和 Modrinth 安装都可以在没有大模型密钥的情况下使用。接入支持工具调用的模型后，还可以用自然语言提问和请求操作。

## 第一次开服

Windows 用户双击项目根目录中的 **MCAgent.exe**。打包版已包含 Python、Tk 和 LangGraph。你只需要安装与目标游戏版本匹配的 Java。若只有源代码，可按下方的开发者说明运行或构建程序。

![开服首页](docs/home.png)

桌面版采用蓝白配色，按 Windows 显示缩放和可用工作区调整窗口、文字和按钮。默认窗口为 1200 × 796 个逻辑像素，工作区较小时会自动收紧布局。

1. **选择服务器。** 程序会查找旁边 `minecraft/` 下唯一的 JAR。如果是你的 Fabric 测试服，直接在首页核对版本即可。已有服务器也可以在「设置 → 服务器」点「选择文件」。
2. **还没有服务器时**，到「设置 → 服务器」，选择或填写想玩的正式版本，留空表示最新版。点「新建原版服」并选择一个空文件夹。程序会检查官方版本清单和本机 Java，显示下载大小，等你确认后下载并校验文件。如需更新 Java，可点击「下载 Java」，安装后选中 `java.exe`。新建向导仅提供 Java 原版服。希望安装模组时，可点「Fabric 官网」下载对应加载器的服务端，再选择该 JAR。
3. **点击「保存并应用」。** 首次可保留 2G 内存。回到首页后，点击「阅读协议」。如果你同意条款，再点「我已阅读并同意」并确认。程序不会代你接受协议。
4. **点击「启动服务器」。** 等状态变为「运行中」，点击「复制地址」。在同一台电脑上打开相同版本的 Minecraft Java 版，选择「多人游戏 → 直接连接」并粘贴地址。`localhost` 仅供本机连接。其他电脑需要可访问的服务器地址，程序不会自动开放公网端口。
5. **退出时点「保存并关闭」。** 等待显示「已停止」再关机。若启动失败，打开「日志与助手」点「提取摘要」，检查 Java 版本、许可协议和端口占用。

## 不用记指令的常用操作

| 需要做什么 | 在哪里操作 |
| --- | --- |
| 查询玩家、保存、广播 | 开服首页 → 日常管理。广播框只填消息正文 |
| 调整游戏模式、难度、人数和端口 | 停服后到设置 → 游戏规则 → 保存游戏规则，确认后自动备份，下次启动生效 |
| 装模组（实验功能，暂停开发） | 模组中心 → 搜索 → 选中一行 → 停服后点「安装选中模组」并核对文件 |
| 恢复世界 | 停服后进入存档备份，按本地时间选中一行，点击「恢复选中备份」并确认 |
| 使用模型 | 首页 → 连接 AI，勾选启用，填写服务地址、模型名称和密钥，保存后在首页点「开始对话」 |
| 启用机器人 | 设置 → Bot 接口，生成令牌、指定端口、启用并保存。默认只读，开启控制需再次确认 |

「保存并应用」会一起应用服务器、AI 助手和 Bot 三组设置，切换服务端、Java 或内存前须先停服。游戏规则单独保存，只修改已应用的服务器。启动参数为空时会读取本机设置。使用命令行参数启动桌面版时，以本次参数为准。

Windows 的偏好设置位于 `%LOCALAPPDATA%\MCAgent\desktop.json`。默认不写入模型密钥和 Bot 令牌，重新打开后这两项服务默认关闭。可勾选「使用当前 Windows 账户加密记住模型密钥和 Bot 令牌」，程序使用 Windows DPAPI 加密，只有信任本机账户环境时才建议启用。更换模型服务地址后请核对密钥。AI 请求和日志摘要可能包含玩家信息，远程模型请使用 HTTPS。

## 开发者从源码启动

需要 Python 3.11+、Tkinter 和与服务端匹配的 Java。以下命令在项目根目录的 PowerShell 中执行。已有虚拟环境时跳过第一行。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
.\.venv\Scripts\python.exe -m app gui
```

默认使用当前目录 `minecraft/` 中唯一的服务端 JAR。程序会从官方 Fabric 启动器文件名识别版本和加载器。项目里的测试服可直接识别为 Fabric 1.21.11。其他命名可显式指定参数。

```powershell
.\.venv\Scripts\python.exe -m app gui .\minecraft\server.jar --mc-version 1.21.11 --loader fabric --memory 2G
```

加载器支持 `fabric`、`forge`、`neoforge` 和 `quilt`。参数只用于筛选 Mod，不会安装加载器。用 `--java` 指定 Java。请自行阅读并处理服务端 EULA。每个目录只运行一个管理实例，程序只能向自身启动的子进程发送指令。

## 可选的文字指令

在「日志与助手」页面，左侧可切换「服务器日志」和「操作记录」，查看摘要、指令结果、安装回执及备份编号。首页底部的「查看记录」也可直接打开操作记录。

右侧只展示你主动发送的提问和 AI 回复，分别使用浅蓝色与白色。点击「填入日志分析问题」只会准备草稿，按 Enter 或点击「发送」才会请求模型。输入本地指令和使用管理按钮都不会在对话中添加消息。上下键可调出最近 50 条输入。

![日志与助手界面，使用模拟对话演示](docs/assistant.png)

| 目的 | 输入 |
| --- | --- |
| 查询状态、启动、正常保存关服 | `/status`、`/start`、`/stop` |
| 在线玩家、立即保存、广播 | `/list`、`/save`、`/say 五分钟后维护` |
| 查看摘要、难度、游戏时间 | `/logs`、`/difficulty`、`/time query daytime` |
| 检查已安装的 JAR | `/mods` |
| 搜索 Modrinth 项目 | `/search lithium` 或 `搜索模组 lithium` |
| 安装指定项目 | `/install lithium` 或 `下载模组 lithium` |
| 停服备份、列出快照、恢复 | `/backup`、`/backups`、`/restore 快照编号` |
| 查看帮助 | `/help` |

只需要终端时可运行 `.\.venv\Scripts\python.exe -m app --manage`。管理模式初始为停服，输入 `quit` 会请求正常关服。原始控制台模式保留在 `python -m app [JAR]`，直接启动服务端并转发本地标准输入。此模式拥有完整控制台权限，不能把聊天、Bot 或模型输出接到它的标准输入。旧入口 `python -m minecraft_server_agent` 仍然可用。

## 搜索、安装和回退

模组中心目前暂停开发，已有搜索和安装功能仍可使用。请自行核对模组版本、依赖和备份。

已安装列表按 JAR 内声明的模组 ID 合并。含多份文件的项目会置顶标黄，选中后点「查看文件」可核对全部版本和文件名。无法可靠确定身份的文件单独列出。合并仅影响显示，程序不会移除、覆盖或停用已有 JAR。Bot 的文件列表接口仍逐个返回文件名。

1. 输入 `/search lithium`。公开的 [Modrinth API](https://docs.modrinth.com/api/) 无需注册密钥，最多显示五个匹配项目。第一列是安装所用的项目标识。
2. 等待 `/stop` 正常结束。输入 `/install lithium`，核对项目 ID、加载器、文件、大小、SHA-512 和必需依赖，再决定是否批准。模型发起的搜索或项目查询会先请求本机授权。
3. 程序只下载匹配的最新公开正式版主 JAR，限制 64 MiB，校验来源、长度、SHA-512 和 ZIP 结构。校验成功后先备份，再把新文件发布到 `mods/`，拒绝覆盖同名文件。依赖和旧版冲突需自行核对，程序不会自动下载依赖或删除旧版。
4. 用 `/start` 加载。若出现错误，停服后执行安装回执中的 `/restore 编号`。恢复前的状态也会保留，回执会显示撤销恢复的指令。模型后续回复失败也能看到本机安装回执。

**请只安装信任的项目。** 哈希校验只能验证下载内容和平台元数据一致。第三方 JAR 启动时拥有 Java 进程的操作系统权限。建议用独立低权限账户运行服务端，保管好备份和模型密钥。

快照包含 `world/`、`mods/`、`config/`、`server.properties`、`ops.json`、`whitelist.json` 和两个封禁名单。仅支持默认 `level-name=world`，单份最多 64 GiB。恢复会替换这些数据，包括快照之后的游戏进度。服务端启动器、库、日志、外部数据库和其他自定义目录不在范围内。广播无法撤回。快照保存在 `minecraft/.mcagent/backups/`，不自动清理，建议定期将重要快照复制到其他磁盘。恢复异常处理见 [架构与恢复说明](docs/architecture.md)。

## 可选的自然语言助手

图形界面可直接填写配置或导入原有文件。若使用文件，请把下面两行保存到仓库和服务端目录之外的 UTF-8 文件，例如用户目录里的 `mcagent-model.txt`。替换成服务商提供的配置。

```text
api_key=替换为模型密钥
base_url=https://example.com/v1
```

```powershell
.\.venv\Scripts\python.exe -m app gui --api-config "$HOME\mcagent-model.txt" --model "你的模型名称"
```

模型需兼容 OpenAI Chat Completions 工具调用。可输入“最近是否有模组依赖错误”或“帮我搜索兼容的 Lithium”。本地指令走固定解析器，其余自然语言、有限的历史及按需获取的工具结果会发往配置的模型服务。建议使用 HTTPS 或本机模型。摘要会尝试过滤聊天、凭据、IP 与路径，仍可能含玩家名和插件自定义信息。禁止在输入框或日志中粘贴密钥。

## 同机 Bot API

默认关闭。以下命令生成一个本次 PowerShell 会话使用的随机令牌，并启动桌面版及只读接口。可在同一个会话里先启动 Bot 让它继承环境变量，或用安全方式向 Bot 提供同一令牌。重新生成后两端都要更新。

```powershell
$env:MCAGENT_TOKEN = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
.\.venv\Scripts\python.exe -m app gui --port 8765
```

给可信的管理 Bot 开启写操作时，加上 `--allow-control`。也可以用以下命令独立运行服务，初始为停服，Ctrl+C 请求正常关闭。两种启动方式选一种。

```powershell
.\.venv\Scripts\python.exe -m app --headless --port 8765 --allow-control
```

只监听 `127.0.0.1`。由同机 QQ Bot 接收远程消息并检查发送者权限，再将白名单指令映射到下列端点。不要对外转发端口，不要把令牌发进群聊。每个请求都要带 `Authorization: Bearer <MCAGENT_TOKEN>`。JSON 请求体最多 4096 字节，使用 `Content-Type: application/json`。

| 方法 | 路径 | 结果或参数 |
| --- | --- | --- |
| GET | `/v1/status` | 进程状态和 PID |
| GET | `/v1/players` | 在线人数、上限和最多 100 个名字，无法解析时提示查看日志 |
| GET | `/v1/logs` | 本地提取的日志摘要 |
| GET | `/v1/mods` | 最多 100 个已装 JAR 文件名 |
| POST | `/v1/start` | 等待就绪，默认最长 180 秒 |
| POST | `/v1/stop` | 正常保存关服，检查返回的 `outcome` |
| POST | `/v1/save` | 发送 `save-all flush` |
| POST | `/v1/say` | `{"message":"即将维护"}` |

所有 POST 都需要开启控制权限。除广播外，POST 可用空请求体或 `{}`。返回 `{"ok":true,"result":...}` 或 `{"ok":false,"error":"..."}`。常见错误包括 401 令牌错误、403 只读或浏览器来源、400 参数不合法、409 操作冲突或执行失败。保存和广播的成功响应表示指令已写入控制台，实际结果请查日志。没有任意命令、模型对话、下载安装和恢复接口。

同机 Python Bot 可以这样读取状态，实际接入时在 Bot 自己的权限检查之后调用。

```python
import json
import os
from urllib.request import Request, urlopen

request = Request(
    "http://127.0.0.1:8765/v1/status",
    headers={"Authorization": "Bearer " + os.environ["MCAGENT_TOKEN"]},
)
with urlopen(request, timeout=5) as response:
    print(json.load(response)["result"])
```

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Windows 单文件构建使用项目根目录的 `MCAgent.spec`。以下命令会在项目根目录生成或更新 `MCAgent.exe`。程序不会打包用户密钥、服务端 JAR 或世界。

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[desktop-build]'
.\.venv\Scripts\python.exe -m PyInstaller --distpath . --noconfirm MCAgent.spec
```

自动化测试使用临时目录、模拟模型和模拟服务端，HTTP 测试使用本机动态端口。桌面测试需要可用的 Tk 显示环境。参见 [模块划分](docs/architecture.md) 和 [开发阶段](docs/development_plan.md)。

## 后续开发方向

LangGraph 基础编排已接入。默认自动优先选用 LangGraph，未安装时使用基础循环。可在「设置 → AI 助手 → 运行方式」切换，也可使用 `--engine auto`、`--engine langgraph` 或 `--engine simple`。图状态与会话只保存在本次进程内，保存桌面设置会重建会话。固定指令和管理按钮不需要调用模型。

SQLite 任务恢复、持久化审批和 MCP 属于后续阶段。现有 Bot HTTP 接口继续保留，Docker 已移出计划。详细实施顺序、权限边界和验收标准见 [开发计划](docs/development_plan.md)。第三方 Mod 仍需使用可信来源及适当的宿主机权限。
