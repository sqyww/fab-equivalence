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
- 引脚级网络分区重建，与 `.eprj3` 原生网表比对 pin-pair 同网关系矩阵（不依赖网名）。
- 差异定位：`open_circuit` / `short_circuit` / `floating_pin`，附位号脚号、层与坐标，输出机器可读 JSON。
- CPL / BOM 读取与位号集合一致性核验；`.eprj3` 原生网表真值提取。
- `fabgate` CLI 与可复核 JSON 报告；`--require-clean` 可直接挂 CI 阻断流水线。
- 两类验证样例：555 呼吸灯板真实制造包、确定性连通性夹具。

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

`--pitch` 可调整光栅分辨率（默认 0.05 mm）；`--require-clean` 在不等价时返回退出码 1。`--require-clean` 在 `probe-package` 下用于跨源差异，`probe-gerber --require-connectivity` 则在输入缺少走线或铺铜时以退出码 2 失败。夹具可用 `fabgate make-fixture examples/connectivity-fixture` 重新生成，生成字节稳定。

---

## 验证方法

本项目是文件域命题：判断生产包是否忠实于工程设计，而不是判断板子的电气性能。因此**不以打板实测作为主要裁判**，证据分四层：

1. **真值（Oracle）**：`.eprj3` 导出的原生网表由 EDA 生成，不由本工具生成；连通性夹具的真值表也是独立于几何重建的输入，避免自证。555 样例可提取 55 条引脚记录（46 连通 + 9 空网络）、10 个命名网络、181 个同网引脚对。
2. **灵敏度（检出能力）**，两个层次：网表层对全部 10 个网络逐一注入断路、短路；生产包文件层直接在 Gerber / 钻孔文本上注入 4 类几何故障（删除走线、增加跨网络桥接、删除镀孔、整层平移），走完整条「解析 → 光栅化 → 连通域 → 重建 → 比对」链路。每例带确定的期望差异，统计 TP / FN。
3. **特异度（误报）**：对不应改变结论的变换要求判定不变——网表层的网络改名、引脚顺序重排，文件层的 aperture 重编号、钻孔顺序重排、整板平移，统计 FP。
4. **泛化**：当前验收集含 1 块真实工程（解析层）与 1 份算法夹具（重建层）；更多层数、更多来源的板卡仍在扩展中。**这一层尚未完成，不宣称已达成分板泛化。**

打板实测作为**外部负对照**：一块实测功能正常的板，其生产包必须被判为等价；它证明工具不对真实良品误报，但不承担检出率证明。

自动化证据见 `tests/test_verification_evidence.py`（网表层）与 `tests/test_connectivity_rebuild.py`（生产包几何层）。

---

## 适用范围

**已验证**：2 层 FR4 正片铜（含 LPD/LPC 极性挖空）、走线与铺铜 region、矩形/圆形/椭圆形 aperture 焊盘、PTH 圆孔与 G85 槽孔、NPTH 不导通、无引脚铜皮孤岛。

**计划覆盖**：3–4 层板、更多 EDA 来源的 Gerber / Excellon 方言、真实工程上的引脚坐标基准校准。

**明确不含**：埋盲孔、背钻、负片平面层、软硬结合板、macro / 异形 aperture 归属存疑的焊盘。圆弧走线当前按端点弦近似并显式告警；不支持的 aperture 会写入报告告警，不会被静默忽略。

光栅化是像素级近似：默认栅距 0.05 mm，小于一个像素的 aperture 会被钳制到一个像素。它回答「这两个焊盘是否在同一块铜上」，不回答「这条线宽是否精确」。

---

## 仓库结构

```text
fab_equivalence/                 解析、几何重建、等价比对、夹具生成与 CLI
tests/                           可运行测试（网表层 + 生产包几何层证据）
examples/breath555/              真实制造包与 .eprj3 工程样例
examples/connectivity-fixture/   确定性连通性验证夹具（非打板工程）
reports/                         可复核的探针、自洽性与等价性报告
docs/                            立项目标、验收表、架构与变更记录
```

## 参赛信息

- 项目名称：FabGate 发板闸：生产包与工程等价
- 赛道：工具生态赛道（插件 / CLI / SDK / 脚本）
- 仓库：https://github.com/sqyww/fab-equivalence
- 立项目标：[`docs/PROPOSAL.md`](docs/PROPOSAL.md)
- 验收表：[`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)
- 参赛话题：#嘉立创EDA AI生态热身赛
