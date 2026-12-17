# 架构说明

## 目标

把“工程意图”和“生产包事实”放在两个域中核对。生产包没有网名，因此不能直接比较网络名称；FabGate 比较的是 **pin-pair 同网关系矩阵**。

## 处理流水线

1. **输入解析**
   - `.eprj3`：只读，取得原生网表与焊盘坐标。
   - Gerber：解析 aperture、flash、draw、region。
   - Excellon：解析钻孔尺寸、坐标、镀覆属性。
   - CPL/BOM：建立位号、封装、旋转角与器件数量关系。

2. **生产包自洽核验**
   - 层映射完整性：文件名映射制造角色（`top_copper` / `bottom_copper` / `top_silkscreen` / `board_outline` / `drill` 等），必需层缺失报 `missing_layer`；无孔时不要求钻孔层。
   - CPL / BOM 位号集合、数量一致性。
   - 旋转角基准推导：`CPL rotation − COMPONENT.angle` 取中位数为整体基准偏移（±0.05° 内归零）；重算后个别器件偏离 ±0.01° 判 `rotation_mismatch`，整体非零偏移记 `rotation_basis_offset`。
   - 钻孔与焊盘对位：每个镀孔的全部端点（含 G85 槽孔两端）各自求到最近焊盘 flash 距离，容差 `max(1.2, 孔径 + 0.6)` mm，取最差端点判定；NPTH 不检查。
   - 以上三项由 `package_checks.py` 提供，不依赖连通性重建，单独写入 `probe-package` 报告。

3. **几何重建**（已实现）
   - 所有铜层共用同一原点、栅距与尺寸，保证镀孔能在两层寻址同一栅格单元。
   - 光栅化按源文件行序执行，因此 `LPD` / `LPC` 极性挖空是顺序敏感的；不支持的 aperture 形状写入告警，不静默忽略。
   - 8 连通域标记；圆孔与 `G85` 槽孔的**镀孔**把其覆盖区域内所有层的连通域并查集合并，非镀孔不参与。
   - 引脚中心（含小邻域容差）落在哪个连通域，就归入哪个分区；找不到铜的引脚记为悬空。
   - 无任何引脚的连通域计为铜皮孤岛。

   光栅是像素级近似（默认栅距 0.05 mm），不是精确几何布尔运算；判定目标是"两个焊盘是否在同一块铜上"。

4. **等价核对**
   - 真值：`.eprj3` 原生网表。
   - 实测：生产包反向重建的网络分区。
   - 比较每对引脚“同网/异网”的关系，而不是比较网名。

5. **差异定位**（已实现）
   - 平铺差异按几何根因归并：`open_circuit` 用并查集从 pin-pair 反推期望网络，`short_circuit` 按观测铜岛分区，单引脚类各自成簇；全程不读网名。
   - 每簇输出差异数、引脚、坐标包围盒与规则化建议，并从**判定用的同一栅格**裁剪出局部版图视图。
   - 视图是确定性 SVG：逐层分栏、连通域着色、引脚十字（只画在所属层）、镀孔/非镀孔、1 mm 比例尺与图例；不含时间戳，逐张记录 SHA-256。
   - 大模型不参与归并、判定与建议生成。

6. **报告与 CI**
   - 开路、短路、悬空、孤岛、能力边界、漏件/错件、缺层、旋转偏置、钻孔错位差异。
   - 每条差异带类型、位号脚号、坐标、簇编号与局部视图路径。
   - JSON 输出与非零退出码（`--require-clean` 差异时 1，`--require-connectivity` 输入无走线/铺铜时 2，`explain --require-all` 任一厂商未返回时 2）。

7. **解释层**（已实现）
   - 消费结构化差异报告与定位报告，生成一份厂商无关的规范提示（`prompt_sha256` 逐厂商一致）。
   - 适配 DeepSeek / MiniMax / OpenAI 的 OpenAI 兼容 `/chat/completions`；密钥仅从环境变量读取，不写入报告。
   - 无凭据记 `skipped_no_credentials` 且不发起请求；HTTP/超时/畸形响应如实记 `error`。
   - 报告固定 `contract.verdict_source = "deterministic_geometry"`、`model_participates_in_verdict = false`；模型返回文本不回写任何判定字段。

## 模块结构

```text
fab_equivalence/
├── gerber.py       RS-274X 基础解析与 ZIP 探针
├── excellon.py     Excellon 钻孔解析（PTH/NPTH、圆孔/G85 槽孔）
├── assembly.py     CPL / BOM 解析与位号集合一致性核验
├── project.py      .eprj3 原生网表真值提取
├── pinmap.py       .eprj3 引脚绝对坐标派生、坐标基准校准与消歧
├── equivalence.py  pin-pair 分区比对、网表层故障注入与不变性变换
├── geometry.py     铜层光栅化、连通域、镀孔层间通道（纯标准库）
├── fixtures.py     确定性验证夹具与生产包几何级故障注入
├── rebuild.py      引脚分区重建、等价比对与报告组装
├── package_checks.py 层完整性、旋转角基准与钻孔对位检查
├── localize.py     差异根因归并、确定性 SVG 局部视图与定位报告
├── explain.py      解释层：规范提示、厂商适配、调用与契约校验
├── report.py       生产包自洽报告组装
├── realboards.py   真实开源工程取数、方言回归、分区指纹与受控变换
├── cli.py          fabgate 命令行入口
└── __main__.py     python -m fab_equivalence
scripts/demo.sh     6 步端到端演示（核验、负对照、定位、正对照、负例、解释层）
.github/workflows/fabgate.yml  全量测试 + 正负对照退出码断言
```

## 生产包自洽补充检查

`package_checks.py` 的三项检查只依赖生产包文本与工程引脚/角度元数据，不进入光栅化：

| 检查 | 输入 | 判据 |
|---|---|---|
| `check_layers` | Gerber/钻孔文件名与有孔标志 | 分类后必需 `top_copper`、`bottom_copper`、`board_outline`；有孔时必需 `drill`；缺失逐项报 `missing_layer` |
| `check_rotation_basis` | CPL 行 + 工程 `COMPONENT.angle` | 差值中位数为整体基准偏移；偏移在 ±0.05° 内归零；剩余偏差超 ±0.01° 报 `rotation_mismatch`；非零偏移报 `rotation_basis_offset` |
| `check_drill_alignment` | Excellon 孔 + Gerber 焊盘 flash | 每个镀孔全部端点到最近 flash 的距离均 ≤ `max(1.2, 孔径 + 0.6)` mm；无孔时 `applicable=False, ok=True` |

## 解释层契约

- `explain.build_task` 把判定摘要、差异类型计数与簇摘要（编号、类型、引脚、建议、差异数）拼成结构化任务；同一输入 ⇒ 同一提示字节 ⇒ 同一 `prompt_sha256`。
- 判定字段（`equivalent`、差异列表、簇归属）在调用模型前已经确定并写入报告；模型输出只放在 `providers[].response`。
- 传输可注入（测试用内存函数），超时、HTTP 非 2xx、非 JSON/缺字段都归类记录；环境变量覆盖（`FABGATE_<PROVIDER>_MODEL` / `FABGATE_<PROVIDER>_BASE_URL` / `FABGATE_MAX_TOKENS` / `FABGATE_REASONING_EFFORT`）只在显式设置时生效；默认 `max_tokens=4096`。
- 无凭据时 `reports/explain.json` 如实记录三家 `skipped_no_credentials`；有凭据后同一命令写入真实响应、`usage` 与 `elapsed_ms`，当前入库报告为经 OpenRouter 的三家实测记录（2026-12-17）。

## 确定性边界

- 等价判定只使用几何与图算法，除 Python 标准库外无任何依赖；无随机数、无时间戳、无网络请求。
- 大模型不进入判定链路，只消费结构化差异并生成解释。
- 所有报告保留输入 SHA-256，保证可复核。
- 夹具 ZIP 使用固定时间戳与固定文件顺序，同一版本生成器产出的字节完全一致。
- 层顺序、连通域编号、并查集合并顺序均由排序后的输入决定，同输入同输出。
- 判定只比较同网/异网关系，不比较网络名称；生产包侧永远看不到网名。

## 差异定位与局部视图

`localize.py` 消费 `check-equivalence` 已经算好的差异列表，**不重算判定**。分组只用几何身份：

| 差异类型 | 分组依据 |
|---|---|
| `open_circuit` | 把所有期望同网对的两端引脚并查集合并，得到「反推的期望网络」；网名从不参与 |
| `short_circuit` | 报告里记录的观测铜岛分区 |
| `floating_pin` / `unsupported_pad_geometry` / `pin_missing_*` | 每个引脚单独成簇，保证视图局部性 |

每簇按引脚坐标包围盒外扩 `radius_mm` 裁剪；窗口被钳制到判定栅格内，栅格过大时按块采样（块内任一铜即显示，不漏铜）。视图与判定使用同一 `pitch`（默认 0.05 mm），因此颜色、连通域与判定依据一致。y 轴翻转以匹配版图坐标，铜块按连通域 label 取模着色，引脚十字只在 `layer` 对应的分栏绘制。

SVG 由标准库字符串拼接生成，无时间戳、无随机数、无排序不稳定来源；文件名含簇号、类型与组名。报告 `reports/localization.json` 记录每簇的 `file` / `sha256` / `bytes` / `bbox_mm` / `islands_in_view` 与 `assignment`（差异索引 → 簇），`annotate_report` 把 `cluster` 与 `local_view` 回填进等价报告。`--max-clusters` 截断时 `assignment` 仍完整，超出部分只缺视图并标 `truncated`。

局部视图是定位辅助，不承担检出率或误报率证明；建议文案是规则化中文文本，不是模型输出。

## 坐标基准与引脚身份

`.eprj3` 工程把器件位置、封装焊盘模板和引脚网络分开存：

- `COMPONENT`：器件原点（`x` / `y`，单位 mil）。
- `PAD`：封装内焊盘模板（`centerX` / `centerY`，单位 mil，相对器件原点）。同一个 `padId` 可被多个封装复用，因此一个 id 可能有多条记录。
- `PAD_NET`：id 形如 `["PAD_NET", component_uuid, pin, pad_id]`，body 的 `padNet` 是权威网名；它把前两者关联到具体引脚。

实测该工程的坐标系与导出的 Gerber **同基准**，无需镜像、旋转或平移：

```text
absolute_mm = component_mm + pad_relative_mm     （mil × 0.0254）
```

复用模板的选择通过与 Gerber 焊盘 flash 的几何对齐消歧，逐引脚残差写入 `calibration.json`。这一步是**输入准备**：它只决定"哪个引脚身份属于哪个坐标"。等价判定仍由独立的光栅化与连通域重建完成，判定链路不读取网名、也不读取消歧结果以外的工程信息。

若焊盘 flash 使用了光栅器不支持的 aperture 形状，该引脚会被标为 `unsupported_pad_geometry`，与真正的 `floating_pin`（漏件）分开报告，不把工具能力边界伪装成工程缺陷。

## 验证对象分层

- `examples/breath555/`：真实制造包 + `.eprj3` 工程，用于输入解析、三件套自洽、原生网表真值与引脚坐标校准；`derived/` 保存可复核的派生引脚表、网表与校准报告。其铜层导出为 pad-only（仅焊盘），不作为连通性金标准，但作为"未完成/旧版 Gerber"的**真实工程负对照**。
- `examples/connectivity-fixture/`：确定性算法验证夹具，含走线、铺铜、极性挖空、镀孔/非镀孔与独立真值表，用于连通性重建的检出率与误报率验证。**不是打板工程。**
- `examples/oshwhub-boards/`：5 块已完成布线的真实第三方工程，覆盖 2/4 层与公制/英寸方言。仅一块 Public Domain 工程入库作离线样例，其余按 SHA-256 校验后由 `fetch-realboards` 取回，**不重新分发第三方制造包**。
- `examples/routed-positive/`：由嘉立创 EDA CLI（`lceda-pro` 4.1.128）新建并完整布线的 2 器件最小工程，含 `.eprj3`（`COMPONENT` / `PAD` / `PAD_NET` / 6 段 `LINE`）与同一工程导出的制造包；用于跨域等价**正对照**，其制品化删走线负例由 `mutate(..., "cut_traces")` 逐字节复算。

真实工程上的连通性重建分两种口径，严格区分：

1. **跨域等价核验**（`check-equivalence`）：需要 `.eprj3` 原生网表作独立真值。`examples/breath555/` 是 pad-only 导出的**负对照**（181/181 开路、FP=0）；`examples/routed-positive/` 是完整布线的**正对照**（4/4 引脚、2/2 同网对、`equivalent=True`），删一段走线即报 `open_circuit [R1.1, R2.1]`。
2. **重建器灵敏度 / 特异度**（`verify-realboards`）：以生产包自身的分区指纹为 oracle。指纹由确定性采样的焊盘锚点同域对、逐层连通域数、无锚点铜皮孤岛数与镀孔通道数组成；3 类不变性变换测误报，3 类注入故障测漏报。已在 5 块真实板上完成，但它不冒充第 1 种的跨域证明。

真实板也暴露并修复了四类方言缺陷：`MOIN` 英寸坐标与 aperture 尺寸未归一化、Excellon 小数位推断错误（掩码与 `FILE_FORMAT`）、英寸孔径未换算、macro aperture 的旋转角参数被误当作焊盘尺寸撑大包围盒。回归断言见 `tests/test_realboards.py`。
