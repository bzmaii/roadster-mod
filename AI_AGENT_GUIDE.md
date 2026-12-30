# AI Agent 操作指南（AI_AGENT_GUIDE）

> 本文件专为**接手操作用户车机的 AI Agent（Claude Code / Cursor / Codex / Antigravity 等）**编写。  
> 目标：在用户授权的前提下，**安全、无损、可验证、可一键回滚**地将特斯拉 AMD Ryzen（UE5 `UnrealApViz`）车机的 3D 车模替换为 Roadster。

---

## 硬性安全规则（务必遵守）

1. **绝不修改只读根文件系统**：禁止 `mount -o remount,rw /`，禁止直接覆盖 `/opt/unreal-apviz/` 或 `/etc/` 下的原厂文件，禁止修改任何车辆底层 `VAPI_*` 配置。所有改动必须留在 `/tmp/viz_test`（tmpfs）+ `mount --bind /etc/sandbox.d/vars/unreal-apviz.vars`，确保长按方向盘双滚轮重启即可 100% 恢复原厂。
2. **先体检，后部署**：必须先执行「阶段 1 只读体检」。如果车机不是 UE5 `unreal-apviz`（例如仍是 Intel MCU2 或旧版 Godot `apviz`），或者缺少 `/etc/sandbox.d/vars/unreal-apviz.vars`、缺少 `PoppyseedEgo.pak`、`/tmp` 可用空间不足 `40 MB`，**立即停止并如实告知用户**，不要强行覆盖。
3. **传输大文件用 gzip 流，不用裸 `scp`**：车机常通过反向 SSH 隧道连接（如 `127.0.0.1:2200`），直接 `scp` 24 MB 文件容易卡死（stalled）。务必优先使用本目录的 `deploy.sh`（内部采用 `gzip -1` 管道流式传输，23.8 MB 压缩后仅约 10.4 MB，且采用 `.new` + `mv` 原子写入）。
4. **车机端无 Python 环境**：车机 rootfs 通常没有 `python3`，所有车机侧脚本必须使用纯 POSIX `/bin/sh`（即本目录的 `roadster-car.sh`），所有 Python/Blender 重打包操作一律在**用户电脑**执行。
5. **非登录 SSH 注意 `PATH`**：在车机执行 `lv` / `sdv` 时必须使用 `/usr/local/bin/lv`、`/usr/local/bin/sdv` 或显式设置 `PATH=/usr/local/bin:/sbin:/usr/sbin:/bin:/usr/bin`。
6. **改动车漆/车衣前必须备份**：若用户希望切为银灰色并关闭自定义车衣（`--silver`），`roadster-car.sh` 会自动把原值备份到 `/tmp/viz_test/orig_paint.env`，执行 `revert` 时自动还原。若用户未明确要求改车漆，先询问或在体检发现 `GUI_carSkinActive=true` 时提醒用户（旧车衣 UV 与 Roadster 不匹配会导致表面贴图错位）。
7. **部署失败立即回滚**：如果重启 `unreal-apviz` 后进程反复崩溃、日志出现 `Fatal` / `Assert` / `LogStreaming: Error`，或车机 3D 区域黑屏，**第一时间执行 `revert` 恢复原厂车模**，再分析原因或走「阶段 4 跨固件重打包」。

---

## 原理速览（帮助 AI 排错）

- 特斯拉 AMD Ryzen 新固件的 3D 车模由 `/service/unreal-apviz`（Unreal Engine 5.5.3，运行在 `minijail0` + AppArmor 沙箱中）渲染。
- 沙箱的目录/文件绑定列表定义在 `/etc/sandbox.d/vars/unreal-apviz.vars`。
- `UnrealApViz` 启动时会读取 `Content/Paks/pakchunk0-Linux.pak` 中的 `PakRegistry.json`，并按评分选择车辆模型 pak（例如 Model Y 焕新版选 `BayberryEgo.pak`，Model 3 焕新版选 `PoppyseedEgo.pak`）。
- 本工具包通过临时 `mount --bind` 覆盖 `/etc/sandbox.d/vars/unreal-apviz.vars`，给 `minijail0` 追加两组只读绑定：
  1. `paks/pakchunk99-Linux_P.pak`（3 KB，内含移除 `Bayberry*` 条目的 `PakRegistry.json`）→ 注入到 `/opt/unreal-apviz/UnrealApViz/Content/Paks/`（同时保留原目录下 `pakchunk0-Linux.pak` 等原厂文件），让 **Model Y** 自动回退加载 `PoppyseedEgo.pak`；
  2. `paks/RoadsterEgo.pak`（23.8 MB，基于 UE 5.5.3 `PoppyseedEgo.pak` 替换车身/玻璃/灯组/内饰静态网格并隐藏原 Model 3 车壳，保留原厂 4 个真车轮）→ 直接绑定覆盖 `/opt/unreal-apviz/UnrealApViz/Content/TeslaPaks/PoppyseedEgo.pak`。
- 若目标车辆本身就是 **Model 3 焕新版**（原生直接加载 `PoppyseedEgo.pak`），可使用 `--direct` 模式跳过 `pakchunk99-Linux_P.pak`，仅绑定 `RoadsterEgo.pak`。

---

## 阶段 1：本地校验 + 车机只读体检（必做）

### 1.1 校验本地文件完整性（在用户电脑执行）

确认以下两个核心包存在且未损坏（MD5 参考值）：
- `paks/RoadsterEgo.pak`：`2e91fb62a7ce46f64116369e320611f9`（24,991,948 字节）
- `paks/pakchunk99-Linux_P.pak`：`248fec3f4799699fb4f5f54b0e99945e`（3,029 字节）

```bash
# macOS:
md5 paks/RoadsterEgo.pak paks/pakchunk99-Linux_P.pak
# Linux:
md5sum paks/RoadsterEgo.pak paks/pakchunk99-Linux_P.pak
```

### 1.2 执行车机只读体检

拿到用户的 SSH 连接参数后（例如 `-i /path/to/id_tesla -p 2200 root@127.0.0.1`），先运行只读体检：

```bash
./deploy.sh check <用户的SSH参数>
```

> 若用户在 Windows PowerShell 且无 `bash`，可直接把 `roadster-car.sh` 通过 SSH stdin 喂给车机：
> `Get-Content -Raw roadster-car.sh | ssh <用户的SSH参数> "sh -s check"`

### 1.3 体检判定标准

| 检查项 | 期望结果 | 异常处理 |
|---|---|---|
| `/service/unreal-apviz` | `run: /service/unreal-apviz: (pid ...)` | 若为 `down` 或不存在、正在运行旧版 `apviz`，说明不是 UE5 渲染，**中止并告知用户不兼容** |
| `/etc/sandbox.d/vars/unreal-apviz.vars` | 存在 | 缺失则中止，检查 `/service/unreal-apviz/run` 确认沙箱配置位置 |
| `PoppyseedEgo.pak` | 存在于 `Content/TeslaPaks/` | 缺失则中止（非 3/Y 车系镜像） |
| `/tmp` 可用空间 | ≥ 40 MB（推荐 ≥ 60 MB） | 不足先确认是否有残留大文件，空间不够不要强传 |
| 现有车模（`Spawned Ego Model`） | `BP_Bayberry_*` / `BP_E80_*` / `BP_E41_*`（Model Y 系） | 使用默认模式（`--with-registry`，会同时上传 `pakchunk99-Linux_P.pak`） |
| 现有车模（`Spawned Ego Model`） | `BP_Poppyseed_*`（Model 3 焕新版） | 推荐使用 `--direct` 模式（只覆盖 `PoppyseedEgo.pak`，最干净；默认模式也兼容） |
| 现有车模（`Spawned Ego Model`） | 既不是 `Bayberry` 也不是 `Poppyseed`（如老款非焕新 3/Y） | **先提醒用户**：默认 `pakchunk99-Linux_P.pak` 只屏蔽了 `Bayberry*`，可能需要按阶段 4.2 根据本车 `PakRegistry.json` 调整后再装 |
| `GUI_carSkinActive` | `true`（开着自定义车衣） | 提醒用户：旧车衣贴图与 Roadster UV 不匹配会发花，建议部署时加 `--silver`（自动备份，还原时自动恢复） |

---

## 阶段 2：一键部署到车机

确认体检通过，且和用户确认了是否加 `--silver` 后，执行部署：

```bash
# Model Y（或通用）：保留原车漆
./deploy.sh install <用户的SSH参数>

# Model Y（或通用）：同时切换金属银灰车漆并临时关闭旧车衣（推荐，还原时自动恢复原设置）
./deploy.sh install --silver <用户的SSH参数>

# Model 3 焕新版（原生就是 PoppyseedEgo）：仅覆盖车模包
./deploy.sh install --direct --silver <用户的SSH参数>
```

> **Windows PowerShell 无 bash 时的手动等价步骤**：
> 1. `ssh <SSH参数> "mkdir -p /tmp/viz_test/paks && chmod 755 /tmp/viz_test /tmp/viz_test/paks"`
> 2. 上传 `paks/pakchunk99-Linux_P.pak` 到车机 `/tmp/viz_test/paks/pakchunk99-Linux_P.pak`（`--direct` 模式可跳过）
> 3. 上传 `paks/RoadsterEgo.pak` 到车机 `/tmp/viz_test/RoadsterEgo.pak`（大文件建议本地 gzip 压缩后管道传到车机 `gunzip`）
> 4. `Get-Content -Raw roadster-car.sh | ssh <SSH参数> "sh -s install --silver"`

---

## 阶段 3：端到端验收清单（禁止跳过，不要口头宣称成功）

部署命令执行完约 5 秒后，运行状态检查（或直接核对部署命令末尾的输出）：

```bash
./deploy.sh status <用户的SSH参数>
```

**逐项核对以下指标**：
1. **挂载生效**：输出 `[ACTIVE] /etc/sandbox.d/vars/unreal-apviz.vars 已绑定覆盖`。
2. **服务稳定**：`sv status /service/unreal-apviz` 显示 `run` 且运行时间持续增长（不是 `0s`/`1s` 循环重启）。
3. **车模加载成功**：日志中出现：
   - `Spawned Ego Model: BP_Poppyseed_C_... with Descriptor: PoppyseedEgoPakDescriptor`（`[W0]` 主屏世界与 `[W1]` 缩略图世界均正常生成）；
   - `PerformanceManager: Changing FPS from 0 to 60`；
   - **无** `Fatal`、`Assert`、`Crash`、`LogStreaming: Error`。
4. **请用户实车目视确认**：
   - 中控屏 3D 区域已显示 Roadster，银灰色/原车漆、半透明玻璃、发光前大灯与红尾灯、车内白色座椅与 Yoke 方向盘正常；
   - 拖动旋转流畅、轮拱与 4 个车轮无明显穿模；
   - 拉远视角或切至行驶/智驾视角时车身不会消失。

> **休眠保活说明**：全部改动在 `/tmp`（tmpfs）+ `mount --bind`。正常**下车锁车休眠再上车继续有效**；**长按方向盘双滚轮重启车机**后会全部清空并自动恢复原厂车模。

---

## 阶段 4：故障排查、不同车型 / 不同 3D 车模适配调整

> ⚠️ **重要原则**：本包内置的 `RoadsterEgo.pak` 与 `pakchunk99-Linux_P.pak` 是针对 **Model Y 焕新版（19 寸轮毂 `Crossflow19`）· `2026.26.200`（UE 5.5.3）** 调校的。遇到**不同车型、不同轮毂、不同固件版本，或用户想换成其他 3D 车模**时，AI 必须根据体检结果做对应调整，切勿硬套。

### 4.1 出现崩溃、隐身、穿模或 `LogStreaming: Error` 怎么办？
1. **第一时间执行回滚**，保证用户屏幕恢复正常：
   ```bash
   ./deploy.sh revert <用户的SSH参数>
   ```
2. 常见原因与对应处理：
   - **原因 A（车型或 `PakRegistry.json` 差异）**：例如老款非焕新 3/Y 的原生 Descriptor 评分压过 `PoppyseedEgo`，或目标固件的 `PakRegistry.json` 条目列表与 `2026.26.200` 不同 → 走 **4.2**；
   - **原因 B（UE 大版本或原厂资产路径差异，如 Model S / X / Cybertruck 或跨大版本固件）**：目标车机不含 `PoppyseedEgo.pak`，或 StaticMesh 二进制布局/资产路径不同 → 走 **4.3**；
   - **原因 C（不同车型/轮毂导致轮拱略偏或穿模）**：不同车型的轴距、轮距、离地高度或轮毂直径（18/19/20/21 寸）存在差异 → 走 **4.4** 微调对齐参数并重打。

### 4.2 适配不同车型的 `PakRegistry.json`（重新生成 `pakchunk99-Linux_P.pak`）
适用于：**固件版本不同**，或**老款非焕新 Model 3 / Model Y** 原厂 Descriptor 没被默认补丁屏蔽的情况。
1. 从体检日志找到目标车机当前加载的 Descriptor 名称（`Spawned Ego Model: ... with Descriptor: <当前Descriptor>`）；
2. 在用户电脑上，用 Python 读取目标车机 `/opt/unreal-apviz/UnrealApViz/Content/Paks/pakchunk0-Linux.pak` 里的原厂 `UnrealApViz/Content/AutoGenPackagedContent/PakRegistry.json`；
3. 确认目标车机 `Content/TeslaPaks/` 存在 `PoppyseedEgo.pak`，并在 `PakRegistry.json` 中移除当前车辆原生高分 Ego 条目（如 `BayberryEgo`、`BayberryE41`、`BayberryE80` 或该车型对应的其他高分项），确保 `PoppyseedEgo` 留在列表里；
4. 调用 `tools/ue5_mesh_builder.py` 的 `build_pak_v11("../../../", [("UnrealApViz/Content/AutoGenPackagedContent/PakRegistry.json", json_bytes)])` 生成适配本车的新 `pakchunk99-Linux_P.pak` 替换 `paks/pakchunk99-Linux_P.pak`。

### 4.3 跨大版本固件 / Model S / X / Cybertruck 重打包（替换目标车机原厂 Ego `.pak`）
1. 确认目标车机实际加载的 Ego `.pak`（3/Y 车系一般为 `PoppyseedEgo.pak`；S/X/Cybertruck 或不含 `PoppyseedEgo.pak` 的固件则拉取本车实际加载的对应 Ego `.pak`）；
2. 拉取该原厂 `.pak` 到用户电脑并解包到 `unpacked_ego/`；
3. **核对资产路径与材质槽**：
   - 如果是 `PoppyseedEgo.pak`（3/Y 同系），检查 `tools/build_roadster_pak.py` 里的 `replace_map` 路径是否全部存在；
   - 如果是 **Model S / X / Cybertruck 或其他非 Poppyseed 车模包**，必须根据解包出的实际 `Content/Ego/<车型>/...` 文件名与材质槽索引修改 `replace_map` 和 `MAT_MAP`，并核对原厂车轮位置坐标（可从原厂轮子静态网格或蓝图提取前后轴距与轮距），同时修改 `roadster-car.sh` 中被覆盖的 `.pak` 目标路径（不再是 `PoppyseedEgo.pak`）。
4. 获取开源 Roadster 3D 模型（GitHub [`Jaagrav/Roadster`](https://github.com/Jaagrav/Roadster) 里的 `chassis.gltf`，或用户提供的其他 `.glb`/`.gltf`），确保电脑已安装 Blender 和 Python 3.10+，运行：
   ```bash
   python3 tools/build_roadster_pak.py \
     --gltf /path/to/jaagrav_chassis.gltf \
     --unpacked /path/to/unpacked_ego \
     --out paks/RoadsterEgo.pak \
     --preview ./preview_new.png
   ```
5. 先目视检查生成的 `preview_new.png`（确认车头朝向、轮拱对齐和材质无异常），再执行阶段 2 部署与阶段 3 验收。

### 4.4 更换其他 3D 车模或微调轮拱对齐（必调项清单）
当用户想把 Roadster 换成**其他 3D 车型**（如其他超跑、Cybertruck、个性化模型），或因**轮毂尺寸/底盘高度不同**出现轻微偏位/穿模时，必须在 `tools/build_roadster_pak.py` 中调整以下 4 处：
1. **坐标系与朝向（`to_ue()` / `norm_to_ue()`）**：UE5 为左手系（单位 `cm`，`+X` 车头向前、`+Y` 车右侧、`+Z` 向上），不同 `.glb`/`.gltf` 导出轴向不同，必须先在 Blender 预览图里确认车头朝向与模拟车轮重合；
2. **轴距、轮距与离地间隙**：调整 `SCALE`（整体缩放）、`X_MID` / `Y_MID` / `X_U_MID`（前后左右居中对齐原厂 4 个轮拱）、`Z_ROCKER` / `Z_CLEARANCE`（车身离地高度，避免压胎或悬浮）；
3. **材质映射（`MAT_MAP`）**：新 3D 模型的材质名一定和 `Jaagrav/Roadster` 不同，需先在 Blender 打印原模型所有材质名，再逐一映射到 `fascia`（车漆/哑光黑）、`glass_translucent`（半透明玻璃）、`light_front`（前灯）、`light_rear`（尾灯）、`interior`（内饰）；
4. **减面比例（`DECIMATE_RATIO`）**：控制最终 `.pak` 体积与顶点数（建议控制在 ~20–30 MB 以内），避免车机渲染服务因超内存（约 600 MB 上限）闪退或掉帧。

---

## 阶段 5：一键回滚（恢复原厂）

```bash
# 方式 1：命令行热回滚（不重启车机，自动恢复原厂车模 + 备份的原车漆/车衣）
./deploy.sh revert <用户的SSH参数>

# 方式 2：车机端长按方向盘双滚轮重启，所有 /tmp 与 bind-mount 自动清空。
```
