# 555 呼吸灯板制造包

赛事练习阶段自建的真实工程导出，用于 FabGate 的焊盘识别与后续等价性验证。

## 文件

| 文件 | SHA-256 |
|---|---|
| `Breath555-Gerber.zip` | `8ee26ec21032ab796fcf262af26e2dced7b8a06c82816b52f1c3c2d8b259e479` |
| `Breath555-PnP.csv` | `279f22d09e34e658abfe8e025403d82a4f9460e6cf61923fbbf1d38a468762f0` |
| `Breath555-BOM.xlsx` | `d48d1ac626170134bcb6e848524bcc367370be1f137255a13ddcda0811f5ccc8` |

## 已知状态

- 14 个器件，46 个引脚，10 个设计网络。
- Gerber ZIP 内共有 13 个制造/文档层。
- 当前铜层导出只包含焊盘 flash：Top 55、Bottom 6。
- 没有走线和铺铜，因此当前不能作为连通性金标准。
- PnP CSV 为 UTF-16LE 编码，后续解析需按 BOM 识别。
