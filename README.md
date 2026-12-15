# FabGate 发板闸：生产包与工程等价

**生产包与工程的等价性核验引擎。**

> 发板前，证明你发给板厂的那包文件，确实就是你在 EDA 里设计的那块板。

#嘉立创EDA AI生态热身赛

---

## 当前实现状态

已实现「生产包反向重建引脚连通性 → 与工程原生网表核对」的完整链路：

- RS-274X 基础解析：`FS` / `MO` / `AD` / `LP`、aperture 选择、flash、draw、region，极性挖空按对象顺序生效。
- Excellon 钻孔解析：PTH / NPTH、圆孔与 G85 槽孔。
- 铜层光栅化（纯标准库、共用同一栅格）、8 连通域标记；**仅镀孔**作为层间通道，非镀孔不导通。
- 从 `.eprj3` **自动提取引脚绝对坐标与原生网表**（`COMPONENT` + `PAD` 模板 + `PAD_NET`），无需手工准备引脚表。
- 引脚级网络分区重建，与 `.eprj3` 原生网表比对 pin-pair 同网关系矩阵（不依赖网名）。
- 差异定位：`open_circuit` / `short_circuit` / `floating_pin` / `unsupported_pad_geometry`，附位号脚号、层与坐标，输出机器可读 JSON。
- CPL / BOM 读取与位号集合一致性核验。
- `fabgate` CLI 与可复核 JSON 报告；`--require-clean` 可直接挂 CI 阻断流水线。
- 三类验证样例：555 呼吸灯板真实制造包、确定性连通性夹具、oshwhub 真实已布线开源工程验证集。
- RS-274X 公制 / 英寸（`MOIN`）单位归一化；Excellon `METRIC` / `INCH` 与 `FILE_FORMAT` 小数位解析。
- 差异根因归并（不依赖网名）与确定性 SVG 局部版图视图，逐张可校验和复核。

### 真实数据探针结果

| 指标 | 结果 |
|---|---:|
| 铜层 | 2 |
| 焊盘 flash | 61（Top 55 / Bottom 6） |
| 未定义 aperture 引用 | 0 |
| 焊盘识别可行性 | **通过** |
| 该样例是否含走线 / 铺铜 | **否** |

**范围说明**：555 呼吸灯板样例的铜层导出仅包含焊盘，不含走线或铺铜，因此它用于验证焊盘识别与三件套自洽性，不充当连通性金标准。连通性重建的验证在 `examples/connectivity-fixture/` 上开展：该夹具由代码确定性生成，含走线、铺铜、clear 挖空、圆孔与槽孔镀孔、非镀孔、无引脚铜皮孤岛及独立网表真值，定位是**算法验证夹具，不是打板工程**。两类样例的用途严格区分，不互相冒充。

报告：[`reports/gerber-probe.json`](reports/gerber-probe.json)、[`reports/package-consistency.json`](reports/package-consistency.json)。

### 连通性重建验证结果

在验收集上（基线 1 例 + 几何故障 4 类 + 不变性变换 3 类）：

| 指标 | 结果 |
|---|---:|
| 期望 / 重建同网引脚对 | 7 / 7 |
| 分区 Precision / Recall | **100% / 100%** |
| 4 类几何故障（断路、短路、过孔缺失、层错位） | **4/4 检出** |
| 3 类不变性变换（aperture 重编号、钻孔重排、整板平移） | **误报 0** |
| 无引脚铜皮孤岛 | 1（正确识别） |

报告：[`reports/connectivity-rebuild.json`](reports/connectivity-rebuild.json)。

### 真实工程的坐标基准校准

`.eprj3` 把器件位置（`COMPONENT`）和封装焊盘模板（`PAD`）分开存，`PAD_NET` 用 `component_uuid + pin + padId` 把两者关联。实测发现工程坐标系与导出 Gerber **同基准、零参数变换**：

```text
absolute_mm = component_mm + pad_relative_mm     （两者均由 mil × 0.0254 得来）
```

无需镜像、旋转或平移。部分 `padId` 被多个封装复用，通过几何对齐到 Gerber 焊盘 flash 消歧，每个引脚的对齐残差都会写进报告。

| 指标 | 结果 |
|---|---:|
| 匹配引脚 | **55 / 55** |
| 器件 / 模板 id / 模板记录 | 14 / 31 / 41（10 个复用歧义组） |
| Gerber 焊盘 flash | 61 |
| 最大对齐残差 | **0.000174 mm** |
| 超容差（0.15 mm） / 告警 | **0 / 0** |

派生文件可复核：[`examples/breath555/derived/calibration.json`](examples/breath555/derived/calibration.json)、`pins.json`、`netlist.json`。

### 真实工程负对照

把这份 pad-only 导出喂给完整核验链路，构成"版本错位 / 交了未完成 Gerber"的真实工程实例：

| 指标 | 结果 |
|---|---:|
| 判定 | `equivalent=False`（**正确拦截**） |
| 报出开路 | 181 / 181 个期望同网对 |
| 假连接（FP） | **0**，Precision = 1.0 |
| 无解释的缺失焊盘 | **0** |
| 能力边界标注 | 4 个 `unsupported_pad_geometry`（macro aperture，已单独告警） |

这里的 `recall=0.0` 描述的是**生产包相对工程真值缺少全部 181 个连通关系**，正是未完成导出的特征，不是工具漏报。报告：[`reports/real-board-equivalence.json`](reports/real-board-equivalence.json)。

### 真实开源工程验证集

为了不把结论建立在单块合成夹具上，另外从立创开源硬件平台选取 **5 块已完成布线的真实第三方工程**：2 层与 4 层、公制与英寸导出方言、不同年代与不同作者的 Gerber / Excellon 输出。它们不是合成数据，含数千个焊盘 flash、上千段走线与铺铜 region。

生产包不带网名，这些工程也没有公开的 `.eprj3` 网表，因此这里验证的是**重建器在真实 EDA 输出上的灵敏度与特异度**，而不是「工程 ↔ 生产包」跨域等价：从焊盘 flash 确定性采样 60 个锚点，重建同域锚点对、逐层连通域数、无锚点铜皮孤岛数与镀孔通道数，组成可复算的分区指纹；再用加注释、aperture 重编号、钻孔行重排三类不变性变换测误报，用成组移除走线、整层平移、移除一组镀孔通道三类注入故障测漏报。

| 指标（验收集：5 板 × 6 变换 = 30 例） | 结果 |
|---|---:|
| 不变性变换指纹一致 | **15 / 15**，误报 0 |
| 注入故障检出 | **15 / 15**，漏报 0 |
| 覆盖铜层数 | 2 层与 4 层（含内层平面） |
| 报告 | [`reports/real-boards.json`](reports/real-boards.json) |

来源、作者、许可证、附件直链与 SHA-256 见 [`examples/oshwhub-boards/SOURCES.md`](examples/oshwhub-boards/SOURCES.md)。**第三方制造包不作二进制再分发**：`fabgate fetch-realboards` 按直链取回并逐字节校验；仅一块 Public Domain 工程作为离线可复现样例入库。真实板同时暴露出需要明示的能力边界：圆弧走线按弦端点近似、`AM` macro aperture 不做几何重建，两者都写入报告告警而不是静默忽略。

### 差异定位与根因归并

平铺的差异列表不利于定位：185 条开路其实是同一批网络没导出。工具把差异按**几何根因**归并，再为每簇生成局部版图视图：

- `open_circuit` 按「从 pin-pair 反推的期望网络」并查集合并，全程不读网名；`short_circuit` 按观测铜岛分区；单引脚类差异各自成簇。
- 每簇给出差异数、引脚数、位号脚号、坐标包围盒、规则化建议，以及一张确定性 SVG 局部视图：同一栅格、逐层分栏、按连通域着色、红色十字标引脚、镀孔/非镀孔区分、1 mm 比例尺与图例。
- 视图与判定使用同一栅距；SVG 不含时间戳，逐张记录 SHA-256 与字节数，可复算、可核对。大模型不参与定位、判定与建议生成。

| 指标（真实 555 板负对照） | 结果 |
|---|---:|
| 平铺差异 | 185 |
| 归并根因簇 | **14**（10 个期望网络 + 4 个能力边界） |
| 生成局部视图 | **14 / 14**，无截断 |
| 视图字节可复现 | 同输入两次生成逐字节一致 |
| 单簇最大差异数 | 136（17 引脚的大网） |

报告：[`reports/localization.json`](reports/localization.json)；视图：[`examples/breath555/local-views/`](examples/breath555/local-views/)；确定性、XML 合法性、裁剪边界、截断与 CLI 退出码见 `tests/test_localization.py`。局部视图是**定位辅助**，不承担等价判定，也不改变判定结果。

---

## 它解决什么问题

板厂 DFM 回答“这块板能不能造”，不回答“这块板是不是你要的”。以下事故的生产包自身完全自洽，制造端检查看不出来：

1. **版本错位**：改了板，却交了上一次导出的 Gerber。
2. **旋转角偏置**：CPL 的 rotation 基准与封装原点约定不一致，贴片机按 90°/180° 贴反。
3. **三件套不同源**：Gerber、坐标、BOM 分次导出，漏贴、错料或多贴。
4. **覆铜未重铺**：改板后 GND 被残留孤岛切断；工程 DRC 通过，因为它检查工程对象，不检查实际导出的铜。

FabGate 的判据不是工艺能力，而是**设计意图**。

---

## 技术路线

```text
.eprj3 + Gerber + Excellon + CPL + BOM
                 │
                 ▼
      生产包解析与自洽性核验
                 │
                 ▼
  逐层光栅化 → 连通域 → 钻孔层间通道
                 │
                 ▼
        引脚级网络分区重建
                 │
                 ▼
  与 .eprj3 原生网表比对 pin-pair 同网关系
                 │
                 ▼
     差异定位 + JSON + CI 退出码
```

这里的“等价”指**引脚级连通性等价**，不是铜形一致。

判定逻辑全部为确定性几何算法；大模型只负责把结构化差异解释成中文修复建议，不参与“是否等价”的结论。

---

## 安装与运行

要求 Python 3.10+，当前实现只使用标准库。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

运行测试：

```bash
python3 -m unittest discover -s tests -v
```

预期：全部测试用例通过。

运行真实数据探针：

```bash
fabgate probe-gerber examples/breath555/Breath555-Gerber.zip \
  --output reports/gerber-probe.json
```

预期关键输出：

```text
pad_recognition_feasible=True
connectivity_fixture_ready=False
```

运行生产包自洽性核验：

```bash
fabgate probe-package examples/breath555/Breath555-Gerber.zip \
  --pnp examples/breath555/Breath555-PnP.csv \
  --bom examples/breath555/Breath555-BOM.xlsx \
  --project examples/breath555/project/Breath555.eprj3 \
  --output reports/package-consistency.json \
  --require-clean
```

预期输出：

```text
61 flash(es), 8 hole(s), 14 CPL designator(s), 55 pin(s), 10 net(s)
assembly_consistent=True
package_ok=True
difference_count=0
```

运行连通性等价核验：

```bash
fabgate check-equivalence examples/connectivity-fixture/fixture-Gerber.zip \
  --pins examples/connectivity-fixture/pins.json \
  --netlist examples/connectivity-fixture/netlist.json \
  --output reports/connectivity-rebuild.json \
  --require-clean
```

预期输出：

```text
2 copper layer(s), 2 plated / 1 non-plated hole(s), 10/10 pin(s) mapped
same_net_pairs=7/7 precision=1.0000 recall=1.0000
copper_islands_without_pins=1
equivalent=True
difference_count=0
```

直接从 `.eprj3` 工程核验（推荐，无需手工引脚表）：

```bash
fabgate check-equivalence examples/breath555/Breath555-Gerber.zip \
  --project examples/breath555/project/Breath555.eprj3 \
  --cpl examples/breath555/Breath555-PnP.csv \
  --output reports/real-board-equivalence.json
```

预期关键输出（当前样例为 pad-only 导出，因此应被拦截）：

```text
2 copper layer(s), 6 plated / 2 non-plated hole(s), 51/55 pin(s) mapped
same_net_pairs=0/181 precision=1.0000 recall=0.0000
equivalent=False
difference_count=185
unsupported_pad_geometry_count=4 (tool capability boundary)
```

想把引脚表与真值落成可复核文件：

```bash
fabgate make-pins examples/breath555/project/Breath555.eprj3 \
  --cpl examples/breath555/Breath555-PnP.csv \
  --gerber examples/breath555/Breath555-Gerber.zip \
  --output-dir examples/breath555/derived
```

`check-equivalence` 的两种输入模式二选一：`--pins` + `--netlist`（文件），或 `--project` + `--cpl`（工程自动派生）。`--pitch` 可调整光栅分辨率（默认 0.05 mm）；`--require-clean` 在不等价时返回退出码 1，在 `probe-package` 下用于跨源差异，`probe-gerber --require-connectivity` 则在输入缺少走线或铺铜时以退出码 2 失败。夹具可用 `fabgate make-fixture examples/connectivity-fixture` 重新生成，生成字节稳定。

取回真实开源工程附件并跑泛化验证：

```bash
fabgate fetch-realboards --dest examples/oshwhub-boards/cache
fabgate verify-realboards --source examples/oshwhub-boards/cache \
  --output reports/real-boards.json --require-clean
```

对已有等价报告做差异定位（不重跑判定）：

```bash
fabgate localize examples/breath555/Breath555-Gerber.zip \
  --report reports/real-board-equivalence.json \
  --output-dir examples/breath555/local-views \
  --output reports/localization.json
```

预期关键输出：

```text
real-board-equivalence.json: 185 difference(s) -> 14 cluster(s), 14 view(s)
C000: open_circuit [BT1.1] 21 difference(s), 7 pin(s), 42 island(s) -> C000-open_circuit-BT1_1.svg
```

也可在核验时内联生成，并把 `cluster` / `local_view` 回填到每条差异：

```bash
fabgate check-equivalence examples/breath555/Breath555-Gerber.zip \
  --project examples/breath555/project/Breath555.eprj3 \
  --cpl examples/breath555/Breath555-PnP.csv \
  --local-views examples/breath555/local-views \
  --output reports/real-board-equivalence.json
```

`--view-radius`（默认 1.5 mm）控制裁剪外扩，`--max-clusters` 限制视图数量；被截断的簇仍计入 `cluster_count` 与 `assignment`，但对应差异不写 `local_view`，报告标记 `truncated`。干净夹具 `--local-views` 会生成 0 张视图，且不改变退出码。

离线样例可单独验证：

```bash
fabgate verify-realboard examples/oshwhub-boards/brushless-esc.zip
```

预期关键输出：

```text
brushless-esc.zip: 326 same-domain pair(s), invariance 3/3, faults 3/3
```

---

## 验证方法

本项目是文件域命题：判断生产包是否忠实于工程设计，而不是判断板子的电气性能。因此**不以打板实测作为主要裁判**，证据分四层：

1. **真值（Oracle）**：`.eprj3` 导出的原生网表由 EDA 生成，不由本工具生成；连通性夹具的真值表也是独立于几何重建的输入，避免自证。555 样例可提取 55 条引脚记录（46 连通 + 9 空网络）、10 个命名网络、181 个同网引脚对。
2. **灵敏度（检出能力）**，两个层次：网表层对全部 10 个网络逐一注入断路、短路；生产包文件层直接在 Gerber / 钻孔文本上注入 4 类几何故障（删除走线、增加跨网络桥接、删除镀孔、整层平移），走完整条「解析 → 光栅化 → 连通域 → 重建 → 比对」链路。每例带确定的期望差异，统计 TP / FN。
3. **特异度（误报）**：对不应改变结论的变换要求判定不变——网表层的网络改名、引脚顺序重排，文件层的 aperture 重编号、钻孔顺序重排、整板平移，统计 FP。
4. **泛化**：验收集含 5 块真实已布线开源工程（2 层与 4 层、公制与英寸方言）、1 份确定性算法夹具、1 块带 `.eprj3` 工程的真实制造包。真实工程上以分区指纹为 oracle 跑 3 类不变性变换与 3 类注入故障，逐板记录误报与漏报。该层验证的是**重建器的灵敏度与特异度**，不冒充跨域等价金标准。

打板实测作为**外部负对照**：一块实测功能正常的板，其生产包必须被判为等价；它证明工具不对真实良品误报，但不承担检出率证明。

另有一份**真实工程负对照**：555 板的 pad-only 导出是"交了未完成/旧版 Gerber"的真实实例，工具必须判为不等价且不产生任何假连接（`reports/real-board-equivalence.json`：181 个开路全部报出、FP=0）。它证明的是"不会把坏包误判为好包"，同样不承担检出率证明。

自动化证据见 `tests/test_verification_evidence.py`（网表层）、`tests/test_connectivity_rebuild.py`（生产包几何层）、`tests/test_pinmap.py`（坐标校准）、`tests/test_real_board.py`（真实工程端到端）、`tests/test_realboards.py`（真实开源工程方言与泛化证据）与 `tests/test_localization.py`（差异根因归并、局部视图确定性与 CLI）。

---

## 适用范围

**已验证**：2 层与 4 层 FR4 正片铜（含内层平面、LPD/LPC 极性挖空）、走线与铺铜 region、矩形/圆形/椭圆形 aperture 焊盘、PTH 圆孔与 G85 槽孔、NPTH 不导通、无引脚铜皮孤岛；RS-274X 公制 / 英寸（`MOIN`）与 Excellon `METRIC` / `INCH` 方言；真实 `.eprj3` 工程的 55 个引脚坐标自动提取与零参数基准校准；5 块真实开源工程上的分区重建与故障检出。

**计划覆盖**：更多 EDA 来源的 Gerber / Excellon 方言、带完整布线且公开 `.eprj3` 网表的真实工程正对照。

**明确不含**：埋盲孔、背钻、负片平面层、软硬结合板、macro / 异形 aperture 归属存疑的焊盘。圆弧走线当前按端点弦近似并显式告警；不支持的 aperture 会写入报告告警，不会被静默忽略。

光栅化是像素级近似：默认栅距 0.05 mm，小于一个像素的 aperture 会被钳制到一个像素。它回答「这两个焊盘是否在同一块铜上」，不回答「这条线宽是否精确」。

---

## 仓库结构

```text
fab_equivalence/                 解析、几何重建、等价比对、夹具生成与 CLI
tests/                           可运行测试（网表层 + 生产包几何层证据）
examples/breath555/              真实制造包、.eprj3 工程、派生引脚表与局部视图
examples/connectivity-fixture/   确定性连通性验证夹具（非打板工程）
examples/oshwhub-boards/         真实开源工程验证集：来源、许可、离线样例
reports/                         可复核的探针、自洽性、等价性与真实板报告
docs/                            立项目标、验收表、架构与变更记录
```

## 参赛信息

- 项目名称：FabGate 发板闸：生产包与工程等价
- 赛道：工具生态赛道（插件 / CLI / SDK / 脚本）
- 仓库：https://github.com/sqyww/fab-equivalence
- 立项目标：[`docs/PROPOSAL.md`](docs/PROPOSAL.md)
- 验收表：[`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)
- 参赛话题：#嘉立创EDA AI生态热身赛
