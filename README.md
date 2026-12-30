# Tesla 车机 3D 车模替换为 Roadster（无损可逆）

将特斯拉车机屏幕里的 3D 车辆模型替换为 **2020 Tesla Roadster**（纯净无喷气版）：
- 支持车机动态车漆改色（推荐金属银灰色，关闭自定义车衣）
- 半透明反光玻璃 + 白色 LED 前大灯 / 红色尾灯
- 完整内饰（白色运动座椅、黑色 Yoke 方向盘、镀铬饰条）
- 保留原厂 4 个真车轮实时转动、无穿模、远景与智驾俯视角不消失
- **完全无损**：全部改动都在车机内存 `/tmp/viz_test` + `mount --bind`，**不碰只读系统分区、不改任何车辆底层 `VAPI_*` 配置**，随时一键还原，长按方向盘双滚轮重启车机也会自动恢复原厂。

![Roadster 车模效果预览](preview.png)

> 实测环境：Model Y 焕新版（AMD Ryzen / MCU3 / HW4）· 固件 `2026.26.200`（UE 5.5.3 `UnrealApViz`）。  
> ⚠️ 仅限个人名下车辆研究与娱乐使用，修改车机软件请自行评估风险。

---

## 给 AI 看（最省事，推荐用法）

如果你打算让 AI（Claude Code / Cursor / Codex / Antigravity 等）直接帮你装到车上，克隆本仓库（或解压压缩包）后，让 AI 打开这个文件夹，把下面这段话发给它即可：

```text
请先完整阅读本目录里的 AI_AGENT_GUIDE.md，然后严格按照里面的阶段 1～3 流程帮我把车机 3D 车模替换成 Roadster（先做只读体检，确认车型与固件兼容后再部署；若我的车型/轮毂/固件需要适配，按阶段 4 调整后再部署，部署完务必检查渲染日志）。
我的车机 root SSH 连接方式是：……（填你的 ssh 命令，例如 ssh -i /路径/id_tesla -p 2200 root@127.0.0.1）
关于车漆：[保持原车漆 / 顺便帮我切成金属银灰色并临时关闭自定义车衣]
```

完整 AI 自动化操作手册见 👉 **[AI_AGENT_GUIDE.md](AI_AGENT_GUIDE.md)**。

---

## 文件清单

| 文件 | 大小 | 说明 |
|---|---|---|
| [AI_AGENT_GUIDE.md](AI_AGENT_GUIDE.md) | 文本 | 给 AI Agent 看的完整 SOP（安全红线、体检、部署、验收、跨固件适配、回滚） |
| [deploy.sh](deploy.sh) | 脚本 | 电脑端一键脚本（含 `check` / `install` / `status` / `revert`，使用 `gzip` 流式传输防卡死） |
| [roadster-car.sh](roadster-car.sh) | 脚本 | 车机端纯 POSIX `sh` 挂载/还原脚本（自动备份并在还原时恢复原车漆与车衣设置） |
| [paks/RoadsterEgo.pak](paks/RoadsterEgo.pak) | 23.8 MB | 纯净版 Roadster UE 5.5.3 车模替换包 |
| [paks/pakchunk99-Linux_P.pak](paks/pakchunk99-Linux_P.pak) | 3 KB | `PakRegistry.json` 补丁包（让 Model Y 自动回退加载被替换的 `PoppyseedEgo.pak`） |
| [preview.png](preview.png) | 366 KB | 本地渲染效果预览图 |
| [tools/ue5_mesh_builder.py](tools/ue5_mesh_builder.py) | 14 KB | 进阶工具：UE 5.5.3 StaticMesh 二进制重建与 Pak v11 打包库 |
| [tools/build_roadster_pak.py](tools/build_roadster_pak.py) | 11 KB | 进阶工具：跨固件重打包或替换其他 3D 车型用的 Blender + Python 脚本 |

---

## 适用条件与不同车型 / 车模调整说明

### 基本前提
1. 车机已获取 **root SSH** 权限，且电脑当前可连通车机 SSH；
2. 车机硬件为 **AMD Ryzen（MCU3 / infoz）**，且正在运行 **Unreal Engine 5（`/service/unreal-apviz`）** 3D 可视化服务（旧 Intel MCU2 或老版 Godot `/service/apviz` 无法使用）；
3. 本成品包基于 **Model Y 焕新版 · `2026.26.200`（UE 5.5.3）** 的 `PoppyseedEgo.pak` 制作。

### 不同实车车型的兼容与调整

> ⚠️ **注意：不同车型、不同轮毂或跨大版本固件不能无脑照搬，通常需要对应调整挂载模式或重新对齐打包**（详见 [AI_AGENT_GUIDE.md](AI_AGENT_GUIDE.md#阶段-4故障排查不同车型--不同-3d-车模适配调整)）：

| 车型 / 情况 | 能否直接用现成 `.pak` | 需要做什么调整 |
|---|---|---|
| **Model Y 焕新版 / Model Y L / E41**（`Bayberry*`） | ✅ 同系列固件可直接用 | 使用默认模式（`--with-registry`，配合 `pakchunk99-Linux_P.pak` 屏蔽 `Bayberry*` 回退到 `PoppyseedEgo`）。若轮毂规格不是 19 寸导致轮拱间隙略有偏差，可微调 `tools/build_roadster_pak.py` 的 `SCALE` / `Z_CLEARANCE` 后重打 |
| **Model 3 焕新版**（`PoppyseedEgo`） | ✅ 同系列固件可直接用 | 原生加载 `PoppyseedEgo.pak`，建议加 `--direct` 仅覆盖车模包；若轮拱高度有细微偏差同样按需微调参数 |
| **老款 Model 3 / 老款 Model Y**（非焕新，AMD + UE5） | ⚠️ 需先体检确认 | 车机默认加载的 Descriptor 可能不是 `Bayberry*` / `PoppyseedEgo`，需先查 `Spawned Ego Model` 日志，根据本车 `PakRegistry.json` 重新生成 `pakchunk99-Linux_P.pak` 或针对本车原厂 Ego `.pak` 重打包 |
| **Model S / Model X / Cybertruck** | ❌ 不可直接套用 | 车机镜像不同（无 `PoppyseedEgo.pak`，轴距/轮距/骨骼/资产路径完全不同），必须提取本车原厂 Ego `.pak` 并修改 `tools/build_roadster_pak.py` 中的资产路径与坐标对齐参数后重打包 |
| **跨大版本固件**（非 UE 5.5.3 或资产结构变动） | ⚠️ 若报错需重打包 | 若出现 `LogStreaming: Error` 或隐身，先 `revert` 还原，再拉取本车原厂 `PoppyseedEgo.pak` 和 `PakRegistry.json` 用 `tools/` 重打 |

### 换成其他 3D 车模（非本 Roadster 模型）时的调整
如果你想把车模换成别的跑车/车型（任意 `.glb` / `.gltf`），**每个 3D 模型的朝向、缩放比例、原点位置和材质名都不同**，必须同步调整 [tools/build_roadster_pak.py](tools/build_roadster_pak.py) 中的：
1. **朝向与轮拱对齐**：`to_ue()` 坐标轴映射及 `SCALE` / `X_MID` / `Y_MID` / `Z_ROCKER` / `X_U_MID` / `Z_CLEARANCE`（确保车身精准套在原厂 4 个真车轮上且无穿模）；
2. **材质槽映射**：`MAT_MAP`（把新模型的材质名映射到车漆 / 哑光黑 / 玻璃 / 前灯 / 尾灯 / 内饰）；
3. **减面比例**：`DECIMATE_RATIO`（控制总面数，防止超过车机约 600 MB 渲染内存限制导致卡顿或崩溃）。

---

## 手动快速开始（macOS / Linux / Git Bash / WSL）

> 先确保你在终端里能正常 SSH 连上车机。以下命令中的 `-i <私钥> -p 2200 root@127.0.0.1` 请替换成你自己的 SSH 参数。

### 1. 只读体检（推荐先跑）
```bash
./deploy.sh check -i <私钥> -p 2200 root@127.0.0.1
```

### 2. 一键安装 Roadster 车模
```bash
# 通用安装（Model Y / Model 3 均适用，保留当前车漆）：
./deploy.sh install -i <私钥> -p 2200 root@127.0.0.1

# 如果你当前开着自定义车衣，建议加 --silver（自动备份原车漆/车衣，并切为金属银灰）：
./deploy.sh install --silver -i <私钥> -p 2200 root@127.0.0.1

# 如果你是 Model 3 焕新版（原生就是 PoppyseedEgo），也可加 --direct 仅覆盖车模包：
./deploy.sh install --direct --silver -i <私钥> -p 2200 root@127.0.0.1
```

### 3. 查看运行状态与渲染日志
```bash
./deploy.sh status -i <私钥> -p 2200 root@127.0.0.1
```

### 4. 一键恢复原厂车模
```bash
# 方式 1（不重启车机，约 4 秒恢复原厂车模与原车漆/车衣）：
./deploy.sh revert -i <私钥> -p 2200 root@127.0.0.1

# 方式 2：长按方向盘双滚轮重启车机，所有临时挂载自动清空恢复原厂。
```

---

## 致谢与免责声明

- Roadster 3D 车身基础模型来源于开源项目 [`Jaagrav/Roadster`](https://github.com/Jaagrav/Roadster)。
- 本工具包仅供个人对名下车辆的技术研究与交流使用，请勿在行车途中操作车机 SSH；修改车机软件可能违反服务条款或带来未知风险，请自行评估并承担责任。
