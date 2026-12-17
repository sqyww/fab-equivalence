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
- 生产包自洽补充检查：层映射完整性、CPL ↔ `.eprj3` 旋转角基准推导、镀孔与焊盘对位。
- 真实完整布线工程**跨域等价正对照**（嘉立创 EDA CLI 新建并走线导出的 `.eprj3` 工程）。
- 模型解释层：`fabgate explain` 适配 DeepSeek / MiniMax / OpenAI 的 OpenAI 兼容接口，同一任务同一提示、无凭据如实跳过、不参与判定；三家已用同一任务完成真实调用（记录见 `reports/explain.json`）。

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

### 真实工程正对照：完整布线的跨域等价

555 板是 pad-only 导出，只能做负对照。为补齐**跨域等价正对照**，用嘉立创 EDA CLI（`lceda-pro` 4.1.128，半离线）新建了一块最小真实工程并完整布线：2 只 0603 10kΩ 电阻、2 个网络（`NETA`、`NETB`）、4 个引脚、顶层 6 段走线，同一 EDA 导出 Gerber / BOM / CPL。工程与生产包确定同源同版，判定必须等价。

| 指标（`examples/routed-positive/`） | 正对照 | 删一段走线（`cut_traces`） |
|---|---:|---:|
| 映射引脚 | **4 / 4**，最大残差 0.000006 mm | 4 / 4 |
| 期望同网引脚对 | 2 | 2 |
| 重建同网对 | **2 / 2** | 1 / 2 |
| Precision / Recall | **1.0 / 1.0** | 1.0 / 0.5 |
| 判定 | **`equivalent=True`**，差异 0 | `equivalent=False`，`open_circuit [R1.1, R2.1]`，FP=0 |
| `--require-clean` 退出码 | **0** | **1**（CI 阻断） |
| 自洽检查 | 层完整、旋转基准 0°、无孔（纯 SMD）均通过 | — |

报告：[`reports/routed-positive-equivalence.json`](reports/routed-positive-equivalence.json)、[`reports/routed-positive-negative.json`](reports/routed-positive-negative.json)、[`reports/routed-positive-package.json`](reports/routed-positive-package.json)；样例与生成方式：[`examples/routed-positive/`](examples/routed-positive/)；回归见 `tests/test_routed_positive.py`。删走线负例由 `realboards.mutate(..., "cut_traces")` 确定性生成，入库包 `FabGateRouted-Gerber-cut.zip` 可由同一变换逐字节复算。

### 生产包自洽补充检查

`probe-package` 在三件套位号集合、数量一致性之外，再做三项不依赖连通性重建的核对：

| 检查 | 判据 | 真实板上的注入验证 |
|---|---|---|
| 层映射完整性 | 文件名映射制造角色；必需 `top_copper`、`bottom_copper`、`board_outline`，有孔时必需 `drill`；缺层报 `missing_layer` | 删除 555 包内 `Gerber_BottomLayer.GBL` → 报 `missing_layer [bottom_copper]` |
| 旋转角基准推导 | `CPL rotation − COMPONENT angle` 取中位数为整体基准偏移（±0.05° 内归零）；个别离群 ±0.01° 判 `rotation_mismatch` | CPL 全量 +90° → `rotation_basis_offset 90°`；仅 `BT1` +90° → `rotation_mismatch [BT1]` |
| 钻孔与焊盘对位 | 每个镀孔的全部端点（含 G85 槽孔两端）到最近焊盘 flash ≤ `max(1.2, 孔径 + 0.6)` mm，否则 `drill_off_pad`；NPTH 不检查 | 555 板 6 个镀孔最大 0.8 mm 通过；把一条槽孔移出 16 mm → 报 `drill_off_pad` |

真实 555 板三项全部通过、差异 0；`tests/test_package_checks.py` 覆盖上述注入与边界，**旋转偏置**与**钻孔错**也因此进入 8 类故障注入清单。

### 模型解释层

差异由确定性几何算法判定，模型只把规则化建议扩写成排查步骤，**不参与等价结论**：

- 适配 DeepSeek / MiniMax / OpenAI 三家 OpenAI 兼容 `/chat/completions` 接口；同一任务生成**同一份**结构化提示，`prompt_sha256` 逐厂商一致、可对比。
- 凭据只从环境变量读取（`DEEPSEEK_API_KEY` / `MINIMAX_API_KEY` / `OPENAI_API_KEY`），报告不写入密钥；缺失时记 `skipped_no_credentials`，不调用、不编造。
- 报告 `contract.verdict_source = "deterministic_geometry"`、`model_participates_in_verdict = false`；模型返回任何文字都不改动判定字段。
- 内存中的测试用注入传输覆盖：三家同提示、超时/HTTP 错误/畸形响应、模型改判无效、密钥不泄露、`--require-all` 退出码、`--list-models` 发现。

三家已用同一任务、同一份规范提示（7382 字符，`prompt_sha256` 逐家一致）完成真实调用，记录写入 [`reports/explain.json`](reports/explain.json)。均经 OpenRouter 的 OpenAI 兼容端点调用：

| 厂商 | 模型 | 状态 | 耗时 | 输出 | token（输入 / 输出 / 推理） | 费用 |
|---|---|---|---:|---:|---|---:|
| DeepSeek | `deepseek/deepseek-v4.1-flash-1214` | ✅ | 15.8 s | 1854 字 | 2630 / 1781 / 441 | $0.00048 |
| MiniMax | `minimax/minimax-m4` | ✅ | 47.9 s | 1501 字 | 2731 / 3354 / 2537 | $0.01057 |
| OpenAI | `openai/gpt-oss-120b` | ✅ | 12.2 s | 4373 字 | 2792 / 2525 / 21 | $0.00077 |

- 三家均返回 `HTTP 200`，按 C000–C013 逐簇给出核对步骤，未改动判定；合计约 $0.012。
- OpenAI 条目为 OpenAI 开源权重模型 `openai/gpt-oss-120b`（第三方端点托管）；`openai/gpt-4.1-mini` 等官方模型在国内出口网络下经 OpenRouter 返回 `403 not available in your region`，未能调用。报告 `base_url` 如实记录为 `openrouter.ai`。
- 无凭据时同一命令仍如实记 `skipped_no_credentials`；`--prompt-only` 可离线复核提示字节与哈希。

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
layers_ok=True
rotation_basis_offset=0.0 rotation_basis_ok=True
drill_alignment_ok=True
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

完整布线工程的跨域正对照（`examples/routed-positive/`，由同一 EDA 工程导出，应判等价）：

```bash
fabgate check-equivalence examples/routed-positive/FabGateRouted-Gerber.zip \
  --project "examples/routed-positive/project/FabGate Routed.eprj3" \
  --cpl examples/routed-positive/FabGateRouted-PnP.csv \
  --output reports/routed-positive-equivalence.json \
  --require-clean
```

预期关键输出：

```text
4/4 pin(s) mapped
same_net_pairs=2/2 precision=1.0000 recall=1.0000
equivalent=True
difference_count=0
```

同一命令换 `examples/routed-positive/FabGateRouted-Gerber-cut.zip`（由 `cut_traces` 删除首段走线）应输出 `same_net_pairs=1/2`、`equivalent=False`、`open_circuit [R1.1, R2.1]`，`--require-clean` 返回 1。

模型解释层（同一任务同一提示；无凭据时如实记 `skipped_no_credentials`，不调用、不虚构）：

```bash
fabgate explain reports/real-board-equivalence.json \
  --localization reports/localization.json \
  --output reports/explain.json
```

未设置凭据时的预期关键输出：

```text
deepseek deepseek-flash: skipped_no_credentials (DEEPSEEK_API_KEY is not set)
minimax MiniMax-M4: skipped_no_credentials (MINIMAX_API_KEY is not set)
openai gpt-4.1-mini: skipped_no_credentials (OPENAI_API_KEY is not set)
explained=0/3 skipped=3 failed=0
```

配置对应环境变量（`DEEPSEEK_API_KEY` / `MINIMAX_API_KEY` / `OPENAI_API_KEY`）后，同一命令会把差异簇扩写成排查步骤；`reports/explain.json` 即上述三家实测记录，复现方式如下（凭据只在环境变量中）：

```bash
export DEEPSEEK_API_KEY=... MINIMAX_API_KEY=... OPENAI_API_KEY=...   # 可为同一个 OpenRouter key
export FABGATE_DEEPSEEK_BASE_URL=https://openrouter.ai/api/v1
export FABGATE_MINIMAX_BASE_URL=https://openrouter.ai/api/v1
export FABGATE_OPENAI_BASE_URL=https://openrouter.ai/api/v1
export FABGATE_DEEPSEEK_MODEL=deepseek/deepseek-v4.1-flash-1214
export FABGATE_MINIMAX_MODEL=minimax/minimax-m4
export FABGATE_OPENAI_MODEL=openai/gpt-oss-120b
export FABGATE_REASONING_EFFORT=low FABGATE_MAX_TOKENS=4096
```

`--prompt-only` 只打印规范提示与 `prompt_sha256` 不联网，`--list-models` 列出各端点可用模型（需凭据），`--require-all` 在任一厂商未返回解释时退出 2，`--model deepseek=MODEL` 可覆盖模型 id，`--max-clusters` 限制写入提示的簇数。默认 `max_tokens` 为 4096，`FABGATE_MAX_TOKENS` 可覆盖；`FABGATE_REASONING_EFFORT` 仅在显式设置时随请求发送。

一键端到端演示：

```bash
bash scripts/demo.sh
```

脚本依次执行：555 板自洽核验、pad-only 负对照（退出码 1）、185 差异定位出图、完整布线正对照（退出码 0）、删走线负例（退出码 1）、解释层（无凭据时跳过）；报告写到 `/tmp/fabgate-demo/`，可传参数指定输出目录。同一套入口也写在 `.github/workflows/fabgate.yml`。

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
4. **泛化**：验收集含 5 块真实已布线开源工程（2 层与 4 层、公制与英寸方言）、1 份确定性算法夹具、1 块带 `.eprj3` 工程的真实制造包，以及 1 块由嘉立创 EDA CLI 新建并完整布线的真实工程正对照（`examples/routed-positive/`）。真实开源工程上以分区指纹为 oracle 跑 3 类不变性变换与 3 类注入故障，逐板记录误报与漏报；该层验证的是**重建器的灵敏度与特异度**，不冒充跨域等价金标准。跨域等价正对照由同一工程导出的生产包给出：正对照 `equivalent=True`、删一段走线后 `equivalent=False` 并精确报出 `open_circuit [R1.1, R2.1]`。
5. **生产包自洽补充**：层映射完整性、CPL 旋转角基准推导、镀孔与焊盘对位三项不依赖连通性重建，在 555 真实板上全部通过；注入缺层（删 `GBL`）、CPL 全量 +90°、单件 +90°、槽孔移出焊盘 16 mm 均被对应类型报出（`tests/test_package_checks.py`）。

打板实测作为**外部负对照**：一块实测功能正常的板，其生产包必须被判为等价；它证明工具不对真实良品误报，但不承担检出率证明。

另有一份**真实工程负对照**：555 板的 pad-only 导出是"交了未完成/旧版 Gerber"的真实实例，工具必须判为不等价且不产生任何假连接（`reports/real-board-equivalence.json`：181 个开路全部报出、FP=0）。它证明的是"不会把坏包误判为好包"，同样不承担检出率证明。

自动化证据见 `tests/test_verification_evidence.py`（网表层）、`tests/test_connectivity_rebuild.py`（生产包几何层）、`tests/test_pinmap.py`（坐标校准）、`tests/test_real_board.py`（真实工程端到端）、`tests/test_realboards.py`（真实开源工程方言与泛化证据）、`tests/test_localization.py`（差异根因归并、局部视图确定性与 CLI）、`tests/test_package_checks.py`（层完整性、旋转基准、钻孔对位及其注入）、`tests/test_routed_positive.py`（完整布线工程跨域正对照与删走线负例）、`tests/test_explain.py`（解释层契约、同提示、错误路径与退出码）。

---

## 适用范围

**已验证**：2 层与 4 层 FR4 正片铜（含内层平面、LPD/LPC 极性挖空）、走线与铺铜 region、矩形/圆形/椭圆形 aperture 焊盘、PTH 圆孔与 G85 槽孔、NPTH 不导通、无引脚铜皮孤岛；RS-274X 公制 / 英寸（`MOIN`）与 Excellon `METRIC` / `INCH` 方言；真实 `.eprj3` 工程的 55 个引脚坐标自动提取与零参数基准校准；5 块真实开源工程上的分区重建与故障检出；嘉立创 EDA CLI 新建的完整布线工程跨域正对照（含删走线负例）；555 板上的层完整性、旋转角基准与钻孔对位自洽检查。

**计划覆盖**：更多 EDA 来源的 Gerber / Excellon 方言、更多真实工程的跨域等价正对照（当前正对照为 CLI 新建的 2 器件最小工程）。

**明确不含**：埋盲孔、背钻、负片平面层、软硬结合板、macro / 异形 aperture 归属存疑的焊盘。圆弧走线当前按端点弦近似并显式告警；不支持的 aperture 会写入报告告警，不会被静默忽略。

光栅化是像素级近似：默认栅距 0.05 mm，小于一个像素的 aperture 会被钳制到一个像素。它回答「这两个焊盘是否在同一块铜上」，不回答「这条线宽是否精确」。

---

## 仓库结构

```text
fab_equivalence/                 解析、几何重建、等价比对、自洽检查、定位、解释层与 CLI
tests/                           可运行测试（网表层 + 生产包几何层 + 正对照 + 解释层）
examples/breath555/              真实制造包、.eprj3 工程、派生引脚表与局部视图
examples/connectivity-fixture/   确定性连通性验证夹具（非打板工程）
examples/routed-positive/        完整布线工程跨域正对照（.eprj3 工程 + 制造包 + 删走线负例）
examples/oshwhub-boards/         真实开源工程验证集：来源、许可、离线样例
scripts/demo.sh                  一键端到端演示（核验、负对照、定位、正对照、解释层）
reports/                         可复核的探针、自洽性、等价性、解释层与真实板报告
docs/                            立项目标、验收表、架构与变更记录
.github/workflows/fabgate.yml    公开 CI：全量测试 + 正负对照退出码断言
```

## 参赛信息

- 项目名称：FabGate 发板闸：生产包与工程等价
- 赛道：工具生态赛道（插件 / CLI / SDK / 脚本）
- 仓库：https://github.com/sqyww/fab-equivalence
- 立项目标：[`docs/PROPOSAL.md`](docs/PROPOSAL.md)
- 验收表：[`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)
- 参赛话题：#嘉立创EDA AI生态热身赛
