# FabGate 发板闸

**生产包与工程的等价性核验引擎。**

> 发板前，证明你发给板厂的那包文件，确实就是你在 EDA 里设计的那块板。

#嘉立创EDA AI生态热身赛  
#嘉立创EDA CLI API AI硬件开发工具生态热身赛

---

## 当前进度：Day 1 / 10

今天完成的是**可行性探针与项目骨架**，不是完整产品：

- 实现 RS-274X 基础解析：`FS` / `MO` / `AD` / `LP`、aperture 选择、flash、draw、region。
- 实现 `fabgate probe-gerber`，支持单文件与 Gerber ZIP，输出可复核 JSON。
- 加入 555 呼吸灯板真实制造包作为样例。
- 5 个测试全部通过。

### 真实数据探针结果

| 指标 | 结果 |
|---|---:|
| 铜层 | 2 |
| 焊盘 flash | 61（Top 55 / Bottom 6） |
| 未定义 aperture 引用 | 0 |
| 焊盘识别可行性 | **通过** |
| 连通性金标准就绪 | **否** |

**重要限制**：当前 555 板导出的铜层只有焊盘，没有走线或铺铜。因此今天证明的是“焊盘可以被稳定识别”，还不是“10 个网络可以被反向重建”。后续会补布线导出或增加合成连通性样例，不会把这份 pad-only 文件冒充连通性金标准。

完整报告：[`reports/day1-gerber-probe.json`](reports/day1-gerber-probe.json)。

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

预期：`Ran 5 tests ... OK`。

运行真实数据探针：

```bash
fabgate probe-gerber examples/breath555/Breath555-Gerber.zip \
  --output reports/day1-gerber-probe.json
```

预期关键输出：

```text
pad_recognition_feasible=True
connectivity_fixture_ready=False
```

如果输入缺少走线或铺铜，可加 `--require-connectivity`，工具会以退出码 2 明确失败，适合 CI 使用。

---

## 10 天开发节奏

| Day | 内容 |
|---|---|
| 1 | 仓库骨架、立项文档、Gerber 解析与焊盘识别探针 |
| 2 | Excellon 钻孔解析、CPL/BOM 读取、引脚身份映射 |
| 3 | 铜层光栅化与连通域标记 |
| 4 | 钻孔层间通道与网络分区重建 |
| 5 | `.eprj3` 原生网表读取与 pin-pair 等价矩阵 |
| 6 | 差异定位、JSON 报告、故障注入测试 |
| 7 | CI 退出码、旋转角/BOM/CPL 一致性检查 |
| 8 | 大模型解释层与多厂商实测 |
| 9 | 第二块真实板验证、演示视频 |
| 10 |  hardening、文档、提交缓冲 |

---

## 适用范围

计划覆盖：2–4 层 FR4、正片铜（含 LPD/LPC）、PTH/NPTH、标准 SMD/THT 焊盘。

明确不含：埋盲孔、背钻、负片平面层、软硬结合板、异形 aperture 归属存疑的焊盘。

---

## 仓库结构

```text
fab_equivalence/         解析器与 CLI
tests/                   可运行测试
examples/breath555/      真实制造包样例
reports/                 可复核探针报告
docs/                    立项、验收、架构与开发日志
```

## 参赛信息

- 赛道：工具生态赛道
- 仓库：https://github.com/sqyww/fab-equivalence
- 立项目标：[`docs/PROPOSAL.md`](docs/PROPOSAL.md)
- 验收表：[`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md)
