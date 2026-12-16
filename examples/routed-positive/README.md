# 完整布线的真实工程正对照

由嘉立创 EDA 专业版（`lceda-pro` 4.1.128，半离线模式）通过 CLI 创建并导出的最小真实工程，用于补齐「生产包 ↔ `.eprj3` 工程」的**跨域等价正对照**：工程有完整布线，生产包由同一工程导出，判定必须为 `equivalent=True`。

## 工程内容

- 2 只 0603 10kΩ 电阻 `R1`、`R2`（立创编号 C21190），原理图放置于 (200, 300) 与 (480, 300)。
- 两个网络：`NETA` 连 `R1.1`–`R2.1`，`NETB` 连 `R1.2`–`R2.2`（各有 1 个同网引脚对）。
- PCB 顶层（layer 1）6 段走线，线宽 10 mil：
  - `NETA`：(27.9, −225.9) → (27.9, −180) → (162.6, −180) → (162.6, −225.9)
  - `NETB`：(87.2, −225.9) → (87.2, −280) → (221.9, −280) → (221.9, −225.9)
  - 两条走线分别从焊盘上方 / 下方绕行，避免经过另一网络的焊盘。
- 板框 270 × 170 mil；纯 SMD 无钻孔，因此 Gerber 包内无 Excellon 文件（层完整性检查按「有孔才要求钻孔层」处理）。

## 文件

| 文件 | 说明 |
|---|---|
| `FabGateRouted-Gerber.zip` | 由 EDA「制造文件」导出的 Gerber 包（GTL/GBL/丝印/阻焊/钢网/GKO） |
| `FabGateRouted-BOM.xlsx` | EDA 导出 BOM |
| `FabGateRouted-PnP.csv` | EDA 导出坐标文件（UTF-16） |
| `FabGateRouted-Gerber-cut.zip` | 派生负例：`realboards.mutate(..., "cut_traces")` 移除首段走线，确定性可复算 |
| `project/FabGate Routed.eprj3` | 工程清单（folder 格式，只读解析） |
| `project/pcb/PCB1.epcb2` | PCB 文档：`COMPONENT`、`PAD`、`PAD_NET`、`LINE`（6 段走线） |

## 生成方式（可复核）

1. `createProject('FabGate Routed', ..., 'eprj3')`，放置两只 `0603WAF1001T5E` 电阻并读取引脚几何。
2. `sch_SourcePrimitiveAttribute.addNetLabel` 在 4 个引脚端点打 `NETA` / `NETB` 标签，等待落盘屏障。
3. 打开 PCB，`importChanges` 导入器件，读取 `pcb_PrimitivePad` 坐标；画板框并 `pcb_PrimitiveLine.create(net, 1, ...)` 创建 6 段顶层走线。
4. `pcb_ManufactureData.getGerberFile` / `getBomFile` / `getPickAndPlaceFile` 导出并经 `saveFileToFileSystem` 落盘。

## 预期结果

```text
# 正对照
same_net_pairs=2/2 precision=1.0000 recall=1.0000
equivalent=True
# 负例（cut_traces）
same_net_pairs=1/2 precision=1.0000 recall=0.5000
equivalent=False
difference: open_circuit [R1.1, R2.1]
```

坐标基准校准：4/4 引脚匹配，最大残差 0.000006 mm（`reports/routed-positive-equivalence.json`）。本工程由本项目自行用 EDA 生成，随仓库分发。
