# 555 呼吸灯板制造包

赛事练习阶段自建的真实工程导出，用于 FabGate 的焊盘识别与后续等价性验证。

## 文件

| 文件 | SHA-256 |
|---|---|
| `Breath555-Gerber.zip` | `8ee26ec21032ab796fcf262af26e2dced7b8a06c82816b52f1c3c2d8b259e479` |
| `Breath555-PnP.csv` | `279f22d09e34e658abfe8e025403d82a4f9460e6cf61923fbbf1d38a468762f0` |
| `Breath555-BOM.xlsx` | `d48d1ac626170134bcb6e848524bcc367370be1f137255a13ddcda0811f5ccc8` |
| `project/Breath555.eprj3` | 工程清单（folder 格式） |
| `project/pcb/PCB1.epcb2` | PCB 文档，含权威 `PAD_NET` 网表 |
| `derived/pins.json` | 由工程派生的 55 个引脚绝对坐标 |
| `derived/netlist.json` | 由工程派生的 `pin → net` 真值 |
| `derived/calibration.json` | 坐标基准校准报告与逐引脚对齐残差 |
| `local-views/*.svg` | 14 张确定性差异定位视图，由 `fabgate localize` 生成 |

`derived/` 由 `fabgate make-pins` 确定性生成，可随时重建核对；它不是手工维护的数据。

`local-views/` 对应 185 条平铺差异归并出的 14 个根因簇（10 个反推的期望网络 + 4 个 `unsupported_pad_geometry` 能力边界），逐张 SHA-256、字节数、坐标包围盒与簇归属见 `reports/localization.json`。视图与判定使用同一栅格，只用于定位，不参与等价判定。

## 已知状态

- 14 个器件，55 条引脚记录（46 连通 + 9 空网络），10 个设计网络，181 个同网引脚对。
- Gerber ZIP 内共有 13 个制造/文档层。
- 钻孔：PTH 6 个 G85 槽孔、NPTH 2 个圆孔，共 8 孔。
- 当前铜层导出只包含焊盘 flash：Top 55、Bottom 6；没有走线和铺铜，因此**不用于连通性金标准验证**，仅用于焊盘识别、生产包自洽性核验，以及作为"未完成/旧版 Gerber"的真实工程负对照。
- 工程坐标系与导出 Gerber 同基准（零参数变换），55 个引脚全部对齐，最大残差 0.000174 mm；10 个 `padId` 被多个封装复用，通过几何对齐消歧。
- 4 个 Type-C 焊盘使用 `PolygonMacro` aperture，超出当前光栅器支持范围，已显式告警并单独标为 `unsupported_pad_geometry`，不计作漏件。
- PnP CSV 为 UTF-16 编码；BOM 为 OOXML 工作簿，两者均由标准库解析。
- 生产包自洽补充检查三项均通过：层映射完整（13 层齐全）、旋转基准偏移 0°、6 个镀孔全部端点距最近焊盘 flash 在容差内；注入缺层 / 旋转偏置 / 槽孔移位分别报 `missing_layer` / `rotation_basis_offset` 与 `rotation_mismatch` / `drill_off_pad`。
- `.eprj3` 工程文件按只读方式解析，工具不写回、不修改设计。
