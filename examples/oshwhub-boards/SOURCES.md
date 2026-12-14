# 真实开源工程验证集

本目录记录用于验证 FabGate 几何重建能力的**已完成布线的真实第三方工程**，全部来自立创开源硬件平台 oshwhub.com。这些板不是合成夹具：它们由不同作者在不同年份、用不同版本的嘉立创 EDA 导出，覆盖 2 层 / 4 层、公制 / 英寸、圆孔 / 槽孔、正片铜与极性挖空等真实方言。

## 许可与再分发说明

制造包是第三方作品，**本仓库不重新分发**它们的二进制文件。每项都附原始项目页、作者、许可证、附件直链与 SHA-256，可用下面的命令一键取回并校验。仓库内 `reports/` 下的数值是本工具对它们产生的测量结果，不是作品副本。

唯一例外是 `brushless-esc.zip`（无刷电调 PN 双层 v2，作者 Maker-Lee，Public Domain），作为**可离线复现的样例**入库，用于让测试和演示在无网络环境下也能运行。其余四块板只留元数据与校验值。

## 验证集

| key | 项目 | 作者 | 许可 | 铜层 | 导出方言 |
|---|---|---|---|---:|---|
| `sfp-gbe` | [SFP 接口的千兆光电转换器 V1.2](https://oshwhub.com/Kirito/SFPjie-kou-de-qian-zhao-guang-di) | Kirito | GPL 3.0 | 4 | MOMM / FSLAX46Y46，Excellon METRIC 3:3 |
| `desktop-charger-main` | [六路 249W 桌面充电器（母板 2.2）](https://oshwhub.com/zzzzzzzzz/zhuo-mian-chong-dian-qi-2-0_copy) | 周洁玉 | CC-BY-NC 3.0 | 4 | **MOIN / FSLAX36Y36（英寸）**，Excellon INCH 2:4 |
| `si4844-main` | [si4844 全波段收音机（上板）](https://oshwhub.com/xxdz12345/si4844-ji-xie-diao-xie-shuo-zi-xian-shi-quan-bo-duan-shou-yin-ji) | xxdz12345 | GPL 3.0 | 2 | 约 100×100 mm，889 段走线 / 465 个铺铜 region |
| `brushless-esc` | [无刷电调 PN 双层 v2](https://oshwhub.com/maker-lee/luo-li-wu-shua-dian-diao-2020-ban-pn-shuang-ceng-v1_copy) | Maker-Lee | Public Domain | 2 | 零解析告警，入库离线样例 |
| `desktop-charger-sw3526` | [桌面充电器 SW3526 模块](https://oshwhub.com/zzzzzzzzz/zhuo-mian-chong-dian-qi-2-0_copy) | 周洁玉 | CC-BY-NC 3.0 | 2 | 含圆弧，用于标注能力边界 |

附件的原始直链与 SHA-256 固化在 `fab_equivalence/realboards.py` 的 `BOARDS` 中，取数脚本会逐字节校验，不一致即报错退出。

## 复现

```bash
# 1. 取回原始附件并校验 SHA-256
fabgate fetch-realboards --dest examples/oshwhub-boards/cache

# 2. 对全部可用板跑不变性 + 故障注入验证，生成可复核报告
fabgate verify-realboards --source examples/oshwhub-boards/cache \
  --output reports/real-boards.json

# 3. 只想验证一块本地包
fabgate verify-realboard examples/oshwhub-boards/brushless-esc.zip
```

`fetch-realboards` 与 `verify-realboards` 支持 `--keys` 指定单块或多块板。`--require-clean` 在出现任何误报或漏报时返回退出码 1，可挂 CI。

## 验证方法与边界

生产包不带网名，且这些工程没有公开的 `.eprj3` 网表，因此**不能**把它们当作"工程 ↔ 生产包跨域等价"的金标准。这里做的是**重建器在真实 EDA 输出上的灵敏度与特异度验证**：

1. 从焊盘 flash 中确定性采样 60 个锚点，反向重建其连通域归属，得到与网名无关的同域锚点对集合，作为该包自身的可复算指纹。
2. **特异度**：加注释、aperture 重编号、钻孔行重排三类不应改变结论的变换，指纹必须逐对一致，否则计一次误报。
3. **灵敏度**：成组移除走线、整层平移、移除一组镀孔层间通道三类注入故障，指纹必须改变，否则计一次漏报。

跨域等价核验仍是 `check-equivalence` 的职责，其真值来自 `.eprj3` 原生网表，见 `docs/ACCEPTANCE.md`。

真实板还暴露出需要明示的能力边界：圆弧走线按弦端点近似、`AM` macro aperture 不做几何重建（相关焊盘会被单列为 `unsupported`，不与真实漏件混同）。告警数量在报告中逐板保留，不做静默忽略。
