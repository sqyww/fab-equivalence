# FabGate 发板闸：生产包与工程等价

**生产包与工程的等价性核验引擎。**

> 发板前，证明你发给板厂的那包文件，确实就是你在 EDA 里设计的那块板。

#嘉立创EDA AI生态热身赛

---

## 当前实现状态

已实现生产包输入解析层与工程真值层：

- RS-274X 基础解析：`FS` / `MO` / `AD` / `LP`、aperture 选择、flash、draw、region。
- Excellon 钻孔解析：PTH / NPTH、圆孔与 G85 槽孔。
- CPL / BOM 读取与位号集合一致性核验。
- `.eprj3` 原生网表提取，形成引脚级 `pin → net` 真值表。
- `fabgate` CLI 与可复核 JSON 报告。
- 555 呼吸灯板真实制造包样例与自动化测试。

### 真实数据探针结果

| 指标 | 结果 |
|---|---:|
| 铜层 | 2 |
| 焊盘 flash | 61（Top 55 / Bottom 6） |
| 未定义 aperture 引用 | 0 |
| 焊盘识别可行性 | **通过** |
| 连通性金标准就绪 | **否** |

**范围说明**：555 呼吸灯板样例的铜层导出仅包含焊盘，不含走线或铺铜。该样例用于验证焊盘识别与三件套自洽性核验；连通性重建的验证在带完整布线与铺铜的工程上开展，不会把 pad-only 文件描述为连通性金标准。

完整报告：[`reports/gerber-probe.json`](reports/gerber-probe.json)。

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

`--require-clean` 在发现任何跨源差异时返回非零退出码，可直接用于 CI 卡口。`probe-gerber --require-connectivity` 则在输入缺少走线或铺铜时以退出码 2 失败。

---

## 验证方法

本项目是文件域命题：判断生产包是否忠实于工程设计，而不是判断板子的电气性能。因此**不以打板实测作为主要裁判**，证据分四层：

1. **真值（Oracle）**：`.eprj3` 导出的原生网表由 EDA 生成，不由本工具生成，避免自证。当前样例可提取 55 条引脚记录（46 连通 + 9 空网络）、10 个命名网络、181 个同网引脚对。
2. **灵敏度（检出能力）**：对已知良好的网表注入受控故障（断路、短路等），每例带确定的期望差异，统计 TP / FN。已覆盖全部 10 个网络。
3. **特异度（误报）**：对不应改变结论的变换（网络改名、引脚顺序重排）要求判定不变，统计 FP。
4. **泛化**：后续在更多不同层数、不同来源的板卡上扩展验收集，避免单板 n=1 的结论。

打板实测作为**外部负对照**：一块实测功能正常的板，其生产包必须被判为等价；它证明工具不对真实良品误报，但不承担检出率证明。

自动化证据见 `tests/test_verification_evidence.py`。

---

## 适用范围

计划覆盖：2–4 层 FR4、正片铜（含 LPD/LPC）、PTH/NPTH、标准 SMD/THT 焊盘。

明确不含：埋盲孔、背钻、负片平面层、软硬结合板、异形 aperture 归属存疑的焊盘。

---

## 仓库结构

```text
fab_equivalence/         Gerber / Excellon / CPL / BOM / .eprj3 解析与 CLI
tests/                   可运行测试（含故障注入与不变性验证）
examples/breath555/      真实制造包与 .eprj3 工程样例
reports/                 可复核的探针与自洽性报告
docs/                    立项目标、验收表、架构与变更记录
```

## 参赛信息

- 项目名称：FabGate 发板闸：生产包与工程等价
- 赛道：工具生态赛道（插件 / CLI / SDK / 脚本）
- 仓库：https://github.com/sqyww/fab-equivalence
- 立项目标：[`docs/PROPOSAL.md`](docs/PROPOSAL.md)
- 验收表：[`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)
- 参赛话题：#嘉立创EDA AI生态热身赛
