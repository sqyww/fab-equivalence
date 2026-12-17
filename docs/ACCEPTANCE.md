# 目标验收表

状态图例：✅ 已实现并有证据　🟡 部分实现　⬜ 待实现

所有带百分比的指标均标注**验收集与案例数**，不把单板结论表述为普适结论。

## 输入解析与自洽性核验

| ID | 验收项 | 目标 | 状态 | 证据 |
|---|---|---|---|---|
| A1 | 中文 README、安装步骤、运行命令、预期结果 | 完整 | ✅ | `README.md` |
| A2 | 可运行测试 | ≥5 个 | ✅ | `python3 -m unittest discover -s tests -v`：143 个用例全通过 |
| A3 | 真实工程样例 | 555 呼吸灯板制造包 | ✅ | `examples/breath555/` |
| A4 | Gerber aperture 与焊盘识别 | 61/61 flash 可解析，0 未定义引用 | ✅ | `reports/gerber-probe.json` |
| A5 | Excellon 钻孔解析 | PTH/NPTH、圆孔/G85 槽孔正确区分 | ✅ | `reports/package-consistency.json`：8 孔（6 PTH 槽 / 2 NPTH 圆） |
| A6 | CPL / BOM 读取 | 14 器件、位号集合一致 | ✅ | `reports/package-consistency.json`：14/14，差异 0 |
| A7 | `.eprj3` 原生网表真值 | 55 条 pad-net、46 连通引脚、10 网络 | ✅ | `reports/package-consistency.json`：55 / 46 / 9 / 10，181 同网对 |
| A8 | 三件套自洽核验 | 位号集合、数量一致 | ✅ | `tests/test_assembly.py`，含故障注入 |
| A9 | 验证证据（网表层灵敏度） | 故障注入可检出 | ✅ | `tests/test_verification_evidence.py`：断路 / 短路 / 全 10 网络 |
| A10 | 验证证据（网表层特异度） | 不变性变换零误报 | ✅ | `tests/test_verification_evidence.py`：网络改名、顺序重排 FP=0 |
| A11 | `.eprj3` 引脚坐标提取 | 55/55 引脚自动定位 | ✅ | `tests/test_pinmap.py`、`examples/breath555/derived/pins.json` |
| A12 | 工程 ↔ Gerber 坐标基准校准 | 可复核、残差可查 | ✅ | `examples/breath555/derived/calibration.json`：55/55 匹配，最大残差 0.000174 mm，超容差 0 |
| A13 | 两种输入模式一致性 | `--pins/--netlist` 与 `--project/--cpl` 等价 | ✅ | `tests/test_real_board.py`、`fabgate make-pins` |
| A14 | RS-274X 英寸方言 | `MOIN` + `FSLAX36Y36` 归一化为 mm | ✅ | `tests/test_realboards.py`：坐标与 aperture 尺寸同步换算 |
| A15 | Excellon 小数位与孔径换算 | `FILE_FORMAT` / 掩码推断、`INCH` 孔径 ×25.4 | ✅ | `tests/test_realboards.py`：METRIC 3:3 与 INCH 2:4 两组断言 |
| A16 | 真实开源工程验证集 | 多来源、多层数、许可证与 SHA-256 可查 | ✅ | `examples/oshwhub-boards/SOURCES.md`：5 块已布线工程，2/4 层，公制/英寸 |
| A17 | 取数可复现 | 一键下载并逐字节校验 | ✅ | `fabgate fetch-realboards`；离线样例入库（Public Domain） |
| A18 | 层映射完整性 | 文件名映射制造角色，缺必需层报 `missing_layer` | ✅ | `tests/test_package_checks.py`；删 555 包 `GBL` 检出；有孔才要求钻孔层，纯 SMD 正对照通过 |
| A19 | 旋转角基准推导 | CPL rotation − 工程器件角，中位数归零、离群报 `rotation_mismatch` | ✅ | `tests/test_package_checks.py`；555 板全量 +90° 报 `rotation_basis_offset`，单件 `BT1` +90° 报 `rotation_mismatch` |
| A20 | 钻孔与焊盘对位 | 每个镀孔全部端点（含槽孔两端）到最近焊盘 flash ≤ 容差 | ✅ | `tests/test_package_checks.py`；555 板 6 孔通过，槽孔移出 16 mm 报 `drill_off_pad`；NPTH 不检查 |

## 连通性重建与等价核对

| ID | 验收项 | 目标 | 状态 | 证据 |
|---|---|---|---|---|
| B1 | 铜层光栅化与连通域 | 确定性输出、零第三方依赖 | ✅ | `tests/test_geometry.py`、`reports/connectivity-rebuild.json` |
| B2 | 钻孔层间通道 | PTH 连层、NPTH 不连 | ✅ | `tests/test_geometry.py`：圆孔 PTH / 槽孔 PTH / NPTH 三组断言 |
| B3 | 引脚级网络分区重建 | 验收集上 Precision/Recall 100% | ✅ | `reports/connectivity-rebuild.json`：7/7 同网对，P=1.0、R=1.0 |
| B4 | pin-pair 同网关系矩阵 | 与独立网表逐对比对，不依赖网名 | ✅ | `tests/test_connectivity_rebuild.py` |
| B5 | 几何级故障检出 | 4 类注入故障全部检出 | ✅ | `tests/test_connectivity_rebuild.py`：断路 / 短路 / 过孔缺失 / 层错位，4/4 |
| B6 | 几何级不变性 | 3 类变换零误报 | ✅ | `tests/test_connectivity_rebuild.py`：aperture 重编号 / 钻孔重排 / 整板平移，FP=0 |
| B7 | 差异定位 | 类型、位号脚号、层、坐标、局部视图 | ✅ | `reports/localization.json` + 14 张确定性 SVG（`examples/breath555/local-views/`），每条差异回填 `cluster` / `local_view` |
| B8 | 铜皮孤岛计数 | 无引脚连通域可识别 | ✅ | `reports/connectivity-rebuild.json`：1 个孤岛 |
| B9 | 真实工程上的连通性重建与跨域正对照 | 在带完整布线的 `.eprj3` 工程上核验 | ✅ | `examples/routed-positive/`：由嘉立创 EDA CLI（4.1.128）新建并完整布线、同一工程导出制造包；`reports/routed-positive-equivalence.json`：4/4 引脚、2/2 同网对、P=R=1.0、`equivalent=True`、差异 0 |
| B10 | 真实工程负对照 | 坏包被拦截、零假连接 | ✅ | `reports/real-board-equivalence.json`：181/181 开路报出、FP=0、`equivalent=False` |
| B11 | 能力边界与真实缺陷分离 | 不支持的焊盘几何单独标注 | ✅ | `reports/real-board-equivalence.json`：4 个 `unsupported_pad_geometry`，无未解释的缺失焊盘 |
| B12 | 真实开源工程上的分区重建与故障检出 | 多板、多方言下的灵敏度与特异度 | ✅ | `reports/real-boards.json`：5 板 × 6 变换 = 30 例，不变性 15/15、故障 15/15、FP=0、FN=0 |
| B13 | 差异根因归并 | 不依赖网名，按期望网络 / 观测铜岛 / 单引脚分组 | ✅ | `tests/test_localization.py`：185 差异 → 14 簇（10 期望网络 + 4 能力边界），`assignment` 覆盖全部差异 |
| B14 | 局部视图确定性与可复核性 | 同输入同字节、视图与判定同栅格 | ✅ | 14 张 SVG 逐张记录 SHA-256 / 字节数 / bbox；XML 合法，两次生成逐字节一致；`--max-clusters` 截断行为有回归断言 |
| B15 | 跨域等价正对照的派生负例 | 删一段走线必须被检出并阻断 | ✅ | `reports/routed-positive-negative.json`：`FabGateRouted-Gerber-cut.zip`（与 `mutate(..., "cut_traces")` 逐字节一致）→ `equivalent=False`、`open_circuit [R1.1, R2.1]`、FP=0、`--require-clean` 退出码 1 |

## 交付与集成

| ID | 验收项 | 目标 | 状态 | 证据 |
|---|---|---|---|---|
| C1 | CI 退出码 | 差异存在时非零退出 | ✅ | `probe-gerber --require-connectivity`（2）、`probe-package --require-clean`（1）、`check-equivalence --require-clean`（1）、`explain --require-all`（2）；`.github/workflows/fabgate.yml` 对正负对照断言退出码 |
| C2 | 大模型解释层 | 同一任务多厂商实测记录 | ✅ | 已实现 `fabgate explain`：DeepSeek / MiniMax / OpenAI 三家 OpenAI 兼容适配、同一任务同一提示（`prompt_sha256` 逐厂商一致）、`verdict_source=deterministic_geometry`、模型不参与判定、无凭据如实跳过；`tests/test_explain.py` 13 例以注入传输覆盖（含错误路径与密钥不泄露）。**三家已实测**：`reports/explain.json` 记录同一任务经 OpenRouter 的真实调用（DeepSeek `deepseek/deepseek-v4.1-flash-1214` 15.8 s / MiniMax `minimax/minimax-m4` 47.9 s / OpenAI `openai/gpt-oss-120b` 12.2 s，均 HTTP 200、含响应文本与 usage）；OpenAI 官方 `gpt-4.1-mini` 在国内出口网络下返回 403 地区限制，改用 OpenAI 开源权重模型并如实标注 |
| C3 | 演示视频 | 真实输入到可核验结果 | 🟡 | 已录制 1080p / 2 分 35 秒中文旁白与字幕演示片，画面取自 `scripts/demo.sh` 6 步真实输出、C000/C001 局部视图与三家模型实测记录；**待上传公开视频平台并回填表单链接**（评审期间可正常查看） |
| C4 | 端到端演示脚本与公开 CI | 一条命令复演正负对照 | ✅ | `scripts/demo.sh` 实跑通过；`.github/workflows/fabgate.yml` 全量测试 + 正对照退出码 0 + 删走线/555 负例退出码 1 |

## 验证方法

本项目是文件域命题（生产包是否忠实于工程），不以打板实测作为主要裁判。证据分四层，逐层可复算：

1. **真值（Oracle）**：`.eprj3` 导出的原生网表由 EDA 生成，不由本工具生成；连通性夹具的真值表独立于几何重建，避免自证。
2. **灵敏度（检出能力）**：对已知良好输入注入受控故障，每例带确定的期望差异，统计 TP / FN。分网表层与生产包文件层两档。
3. **特异度（误报）**：对不应改变结论的变换要求判定不变，统计 FP。
4. **泛化**：5 块真实已布线开源工程（2 层与 4 层、公制与英寸方言）+ 1 份算法夹具 + 1 块带 `.eprj3` 工程的真实制造包 + 1 块由 EDA CLI 新建并完整布线的工程正对照，避免 n=1 的结论。真实开源板层以生产包自身的分区指纹为 oracle，验证**重建器的灵敏度与特异度**，不冒充跨域等价金标准；跨域等价正对照由 `examples/routed-positive/` 提供（同一工程导出，正例等价、删一段走线负例检出开路）。
5. **补充自洽核验**：层映射完整性、旋转角基准推导、钻孔与焊盘对位三项独立于连通性重建，在真实 555 板上通过，并用删层、旋转偏置、钻孔移位注入验证检出。

打板实测作为**外部负对照**：一块实测功能正常的板，其生产包必须被判为等价；它证明工具不对真实良品误报，但不承担检出率证明。

### 验收集规模与结果

| 层次 | 验收集 | 案例数 | 实测结果 |
|---|---|---:|---|
| 真值 | 555 板 `.eprj3` 原生网表 | 55 引脚 / 10 网络 / 181 同网对 | 与解析结果一致 |
| 三件套自洽 | 555 板 CPL / BOM / 工程 | 1 例 + 位号篡改负例 | 基线差异 0；篡改后精确报出缺失/多出位号 |
| 灵敏度（网表层） | 10 个网络逐一注入断路 + 短路注入 | 11 例 | 全部检出 |
| 灵敏度（几何层） | Gerber / 钻孔文本注入：删除走线、跨网络桥接、删除镀孔、整层平移 | 4 例 | **4/4 检出**，差异类型分别为 open / short / open / floating |
| 特异度（网表层） | 网络改名、引脚顺序重排 | 2 例 | FP = 0 |
| 特异度（几何层） | aperture 重编号、钻孔顺序重排、整板平移 | 3 例 | FP = 0 |
| 基线重建 | 连通性夹具 | 1 例 | 7/7 同网对，P/R = 100% / 100% |
| 坐标校准 | 真实 `.eprj3` 工程 55 引脚 | 55 例 | 55/55 匹配，最大残差 0.000174 mm，超容差 0 |
| 真实工程负对照 | 555 板 pad-only 导出 | 1 例 | 181/181 开路报出、FP=0、`equivalent=False`；4 个能力边界单独标注 |
| 真实板特异度 | 5 板 × 3 类不变性变换 | 15 例 | FP = 0/15 |
| 真实板灵敏度 | 5 板 × 3 类注入故障 | 15 例 | 15/15 检出（走线组、层错位、镀孔通道组） |
| 泛化 | 5 块真实开源工程（2/4 层，公制/英寸）+ 1 份算法夹具 + 1 块 `.eprj3` 工程 | 7 类对象 | 30 例受控变换全部符合预期 |
| 差异定位 | 555 板负对照的 185 条平铺差异 | 14 簇 / 14 视图 | 全部差异归入簇并回填 `local_view`；视图逐张 SHA-256 可验、两次生成逐字节一致 |
| 自洽补充检查 | 555 板 + 缺层 / 旋转偏置 / 单件旋转 / 槽孔移位注入 | 1 基线 + 4 注入 | 基线差异 0；注入分别报 `missing_layer [bottom_copper]`、`rotation_basis_offset 90°`、`rotation_mismatch [BT1]`、`drill_off_pad` |
| 跨域等价正对照 | `examples/routed-positive/` 完整布线工程（2 器件 4 引脚 2 网络，同一 EDA 导出） | 1 正例 + 1 负例 | 正例 4/4 引脚、2/2 同网对、`equivalent=True`、退出码 0；删首段走线负例 `open_circuit [R1.1, R2.1]`、FP=0、退出码 1 |
| 解释层契约 | 3 家厂商适配、同提示、错误路径与退出码（注入传输） | 13 例 | 全部通过；注入传输覆盖成功、超时、HTTP 错误、畸形响应、改判无效与密钥不泄露 |
| 解释层实测 | 同一任务（555 板 185 差异 / 14 簇）经 OpenRouter 调用 DeepSeek / MiniMax / OpenAI | 3 家 | 3/3 HTTP 200，逐簇给出核对步骤且未改判定；用时 12.2–47.9 s，费用合计约 $0.012 |
| 方言回归 | `MOIN`、`INCH` 2:4、`METRIC` 3:3、macro aperture 包围盒 | 4 例 | `tests/test_realboards.py` 全通过 |

> 说明：`examples/connectivity-fixture/` 是**算法验证夹具**，不是打板工程；`examples/breath555/` 是真实制造包但铜层导出为 pad-only，只作负对照；`examples/routed-positive/` 是为跨域正对照由嘉立创 EDA CLI 新建并完整布线的最小工程，不是第三方项目。三者用途严格区分，互不冒充。

## 性能目标

| 场景 | 目标 | 实测 |
|---|---|---|
| 验证夹具端到端 | 同输入同输出 | 报告逐字节可复现，ZIP 生成字节稳定 |
| 14 器件板端到端（真实 555 板） | < 60 s | ✅ 0.26 s（含引脚派生与完整核验链路） |
| 真实开源工程单板指纹 | < 60 s | ✅ 0.4–33 s（2 层小板到 4 层英寸方言母板，栅距 0.1 mm） |
| 判定一致性 | 100% 可复算 | ✅ 143 个自动化测试 + 10 份可复核报告 |
| 185 差异的定位与出图 | < 60 s | ✅ 14 簇 / 14 张 SVG，端到端 1.69 s（含同栅格光栅化与写盘） |
| 正对照端到端核验 | < 60 s | ✅ 1.42 s（含工程解析、光栅化、连通域、重建与 pin-pair 比对，4 引脚工程） |

## 范围约束

- 已验证：2 层与 4 层正片铜（含内层平面、LPD/LPC）、走线与铺铜 region、矩形/圆形/椭圆形 aperture、PTH 圆孔与 G85 槽孔、NPTH、无引脚铜皮孤岛；RS-274X 公制 / 英寸、Excellon `METRIC` / `INCH` 方言；真实 `.eprj3` 工程的 55 个引脚坐标自动提取与零参数基准校准；5 块真实开源工程上的分区重建与故障检出；嘉立创 EDA CLI 新建的完整布线工程跨域正对照与删走线负例；层完整性、旋转角基准与钻孔对位三项自洽检查。
- 计划覆盖：更多 EDA 来源的 Gerber / Excellon 方言、更多真实工程的跨域等价正对照、macro / 异形 aperture 焊盘几何。
- 解释层只把结构化差异扩写为排查建议，不参与等价判定；三家实测经 OpenRouter 完成（同一任务、同一提示、同一 key），其中 OpenAI 条目为开源权重模型 `openai/gpt-oss-120b`：官方 `gpt-4.1-mini` 在国内出口网络下返回 403 地区限制，未冒充官方模型调用记录。
- 不含：埋盲孔、背钻、负片平面层、软硬结合板、macro / 异形 aperture 归属存疑的焊盘。圆弧按端点弦近似并告警；不支持的 aperture 写入报告告警。
- "等价"指**引脚级连通性等价**，不覆盖铜形、阻抗、载流、散热、EMC 与装配良率。
- 差异根因归并、规则化建议与 SVG 局部视图是**定位辅助**，不参与等价判定，也不改变判定结果；视图与判定使用同一栅距但只做展示。
- 光栅化为像素级近似（默认栅距 0.05 mm），回答"是否同一块铜"，不回答线宽精度。
