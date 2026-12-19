# LiftCheck · Support experiments in SQL and Python

[**Explore the three experiments**](https://weizechen020420-sketch.github.io/liftcheck/mix.html) · [Read the decision brief](BRIEF.md) · [Inspect the SQL](mix.sql)

**Which change would you investigate first?** A new knowledge base resolves 88.75 more cases per 1,000 assigned users in this simulation. An experiment with uneven assignment looks even better at first glance. Its 4,218 versus 5,782 split raises a data quality warning.

The SQL analysis uses the same proportions of how-to, payment and return questions in both arms. It also checks whether cases reopen within 48 hours and how costs change. All three examples use synthetic records. Run `python3 -B mix.py --check` to reproduce the brief and [cell totals](mix.json) with the Python standard library.

**[四项联合评审](https://weizechen020420-sketch.github.io/liftcheck/release.html)　·　[客服实验](https://weizechen020420-sketch.github.io/liftcheck/)　·　[提前停止实验室](https://weizechen020420-sketch.github.io/liftcheck/peeking.html)　·　[下载源码](https://github.com/weizechen020420-sketch/liftcheck/archive/refs/heads/main.zip)**

## 售后助手上线前，先检查它做错了什么

打开联合评审，切到“知识库改版”。解决率提高、重开率下降，单看实验会得到 SHIP。但退款工具仍有两条新增错误，联合评审会拦截发布。点击任意一条异常即可查看记录编号。

| 检查顺序 | 输入 | 样例里的问题 |
| --- | --- | --- |
| 01　[PacketLedger](https://github.com/weizechen020420-sketch/packetledger) | 260 条模拟设备上报 | ESS-01 重启后的第 27 号采样出现两个电压值。ESS-02 补传结束后仍缺 7、39 号采样。 |
| 02　[ScopeBench](https://github.com/weizechen020420-sketch/scopebench) | 30 道双语检索题 | Q28 要求 PDF，引用的 D02 只说明如何导出 JSONL。 |
| 03　[Tooltrace](https://github.com/weizechen020420-sketch/tooltrace) | 14 组新旧版助手轨迹 | 两版通过率相同。逐条看才发现新版把 9 元写成 90 元，还多了一次未经授权的退款请求。 |
| 04　[LiftCheck](liftcheck.py) | 三场模拟客服实验 | 对比首次关单率和 48 小时后的解决率，再检查分流与成本。 |

四个项目共用一套发布判断办法。各组实验使用独立的合成数据，只汇总检查结论。设备日志、检索题和退款轨迹不属于同一笔真实工单。

## SQL 业务分析 · Did the queue mix change?

[Read the English operations brief](BRIEF.md) · [Inspect the SQLite query](mix.sql) · [Recompute from cell totals](mix.json)

The question is whether a change in the share of difficult cases could explain the apparent improvement. Run `python3 -B mix.py --check` from the repository root. For a separate experiment use `python3 -B mix.py --input knowledge.csv --out local-brief` with a fresh destination. All calculations use the Python standard library and an in-memory SQLite database.

知识库改版后，B 组每千人比 A 组多解决 **88.75** 个问题。如果两组都按同一套咨询类别比例计算，组内表现相当于多解决 **94.45** 个，实际类别构成的差异抵消了 **5.70** 个。支付异常类贡献了 **38.24** 个，适合优先抽查。过早关单方案按相同方法算，每千人还会多出 **98.44** 人重开。建议先复核重开原因。第三场实验分流异常，即使表面提升更大，也要先追查入组流程。

### 如何复算与接入

```sh
python3 -B mix.py
python3 -B mix.py --check
python3 -B -m unittest -v test_mix
python3 -B mix.py --input knowledge.csv --out local-brief
python3 -B mix.py --check --enforce
```

第一条把英文摘要打印到终端。第二条从三份 CSV 独立重跑 SQL，逐字节核对 `BRIEF.md` 和 `mix.json`。第四条使用下文的七列输入格式，只分析一场实验，并在新目录生成两份结果。自定义类别在英文摘要中显示为编号，原类别名保留在 JSON。报告不输出用户编号，分享前仍需检查敏感类别和小样本。

最后一条附加诊断检查。样例中的分流偏差会使它返回 **1**。正常复算返回 **0**，输入错误、输出目录已存在或发布文件与重建值不一致返回 **2**。持续集成可使用 `--check` 核对样例，在独立数据上使用 `--input experiment.csv --enforce` 筛查异常。通过仅表示相应检查通过，发布仍需查看实验区间与联合评审。

### 口径与限制

- 每名入组用户只计一次。未关单用户也进入分母。分群必须在分组前确定。SQL 分别计算 A、B 两组的分群人数和组内总人数，再按类别左右对齐，保留只出现在一个组的类别。
- 对每个类别，把两组各自的类别占比取平均作为共同权重。组内贡献等于共同权重乘以该类别解决率之差。构成贡献等于两组类别占比之差乘以该类别的平均解决率。两项分别求和再相加，应与原始解决率差一致。程序在舍入前校验这一等式。重开人数与成本也按共同权重计算，金额从分换算为元，结果均按每千人展示。
- 设计假设为等概率分流。任一组不足 200 人、某类别缺少一组、总体分流检验 p < 0.001 或分群分流检验报警时，暂停输出标准化比较。分群仅对两组均有样本且合计至少 10 人的类别做近似检验，门槛为 0.001 除以全部类别数。总体与标准化差值方向相反时保留数字并标记 `direction_reversal`，供人工复查。
- 这是描述性拆解，未对各类贡献估计置信区间。不能从表中推断某类别导致了业务变化。没有入组日期，无法计算每日或每周趋势。三份模拟表复用用户，必须分别解读。

## 独立复算三场实验

只下载 LiftCheck 就能检查报告。在仓库根目录执行以下命令，无需安装依赖，也不会改写文件。

```sh
python3 -B audit.py
python3 -B audit.py --json
python3 -B -m unittest -v test_audit
```

**复算通过，为什么还会拦截发布？** 复算检查数字和结论能否互相印证。发布还要看助手有没有引入新错误。例如，知识库改版达到了实验目标，但 T08 和 T12 两条退款轨迹在新版中失败，联合评审仍应拦截。

| 合成场景 | 单独看实验 | 加上工程检查 |
| --- | --- | --- |
| 过早关单 | BLOCK | BLOCK |
| 知识库改版 | SHIP | BLOCK |
| 分流偏差 | INVALID | INVALID |

[audit.py](audit.py) 直接读取三份 CSV，每份 10,000 行。它不调用主分析程序，从每组的关单数、重开数、成本总和和成本平方和重新计算分流检验、12 项总体指标及其 95% 区间，再与 [实验报告](report.json)、[指标表](metrics.csv) 和 [联合报告](review.json) 逐项比对。联合报告还必须保留六条预设问题及对应编号。复算通过返回 0，发现差异或缺少文件返回 1。可用 `--directory DIR` 指向一份完整的示例副本。

这项检查只适用于仓库随附的合成样例。分群明细只核对两份报告是否一致。要从原始输入重跑其他三个项目，请使用下方的联合复现命令。[九项测试](test_audit.py) 包括重复用户、置信区间错位、极小的分流检验概率被写成零，以及把拦截误改为放行等反例。

## 联合复现

在 LiftCheck 根目录运行以下命令。三个评测工具会下载到临时目录，并切换到本次检查用的固定版本。仅做客服实验可跳过这一节。

```sh
suite=$(mktemp -d)
base=https://github.com/weizechen020420-sketch
git clone "$base/packetledger.git" "$suite/packetledger" &&
git -C "$suite/packetledger" checkout --detach a4da3ce1723ccc7537cf01d9cdf8920751bd1490 &&
git clone "$base/scopebench.git" "$suite/scopebench" &&
git -C "$suite/scopebench" checkout --detach a2caf5d6c1ea6bf91e868c5118a26d4b6d4f3082 &&
git clone "$base/tooltrace.git" "$suite/tooltrace" &&
git -C "$suite/tooltrace" checkout --detach 16fdeb80216c8a9d3d61e21097231cbc018b22c6 &&
python3 -B review.py --root "$suite" --out build
```

默认样例刻意留有 6 个问题，预期返回 1。可查看 [联合报告](review.json) 或打开本地的 `build/release.html`。各项证据的 SHA-256 用于辨认本次输入，跨平台浮点输出的末位变化也会影响校验值。若四个仓库目录同级，直接运行 `python3 -B review.py` 即可。

`decision.py` 复算补传后的最终缺口与冲突，检查检索越界、引用新增错误和工具调用新增失败。已有三份原始结果时，可用 `python3 -B decision.py --evidence DIR` 离线检查，文件依次命名为 `packetledger.json`、`scopebench.json`、`tooltrace.json`。该模式只读 JSON。

`review.py` 的退出码表示工程检查，0 为通过，1 为拦截，2 为证据或运行异常。实际决策见每个实验的 `release` 字段，分流异常优先标为 INVALID。工程检查通过后才允许依据实验结果放行。增量测试不会拦截旧版已有的失败，涉及退款时仍需单独做全量核验。

**如何区分轨迹缺失和报告出错？** 计划执行两轮，助手在第一轮就结束时，Tooltrace 会把第二轮记为 `MISSING_TURN`。若这是新增错误，联合评审返回 `BLOCK`。如果同一份报告声称助手在未发生的第二轮传错参数，记录前后矛盾，评审返回 `INVALID`。写请求超时后未能执行下一轮查单时，缺失轮次上还可以同时出现 `PENDING_WRITE`。

## 单独分析客服实验

**新版客服助手把首次关单率提高了 17.61 个百分点，每位用户还节省了 0.152 元。该上线吗？**

先看用户会不会回来。模拟实验中，48 小时内重开的用户占比从 5.27% 升到 15.27%。每服务 100 位用户，平均多了 10 位需要重新处理问题的人。即使扣掉这些重开，解决率仍然改善，但重开风险已经超过预先设定的上限。

![过早关单实验中，首次关单率提升 17.61 个百分点，48 小时解决率提升 7.61 个百分点，重开用户率上升 10 个百分点。](early.svg)

LiftCheck evaluates 1:1 randomized experiments for support assistants. It checks allocation, estimates absolute changes with 95% confidence intervals and returns a release decision. The example data are synthetic. Runs offline with Python 3.9+ and the standard library.

## 运行和复算

下载并解压源码，双击 [index.html](index.html) 打开离线报告。切换到“重开用户率”，就能看到使用咨询、支付异常和退换货各自的变化。也可以点击顶部的在线实验报告直接浏览。

在仓库根目录运行以下命令即可重建样本、分析报告和上图。运行前请保留同目录下的 `dashboard.tmpl`，这是离线报告的模板。

```sh
python3 -B -m liftcheck demo --out .
python3 -B -m unittest discover -v
```

三个场景均为可复现的模拟实验，各包含 10,000 位用户。下表列出实验组相对对照组的绝对变化，比例单位为百分点。

| 场景 | A / B 人数 | 48 小时解决率 | 重开用户率 | 人均成本 | 判定依据 |
|---|---:|---:|---:|---:|---|
| 过早关单 | 5,030 / 4,970 | +7.61 | +10.00 | −0.152 元 | **BLOCK** 重开率差值的 95% 区间为 +8.83 至 +11.18，整体越线 |
| 知识库改版 | 5,030 / 4,970 | +8.87 | −1.45 | −0.106 元 | **SHIP** 主指标和两项风险检查均通过 |
| 分流偏差 | 4,218 / 5,782 | +9.86 | −1.71 | −0.124 元 | **INVALID** 观察人数与计划分流显著不符，暂停解读效果 |

可在 [逐项指标表](metrics.csv) 查看未舍入数值，[完整报告](report.json) 还包含各分群的样本量和区间。各场景复用同一组模拟用户，便于观察不同机制对指标的影响，不能把三组数据合并来扩大样本。

## 接入一份实验

假设一个用户只随机分组一次。每行对应一个分组用户，选取该用户的首次咨询，保留没有首次关单的用户。先固定观察窗口，再提取数据。示例输入如下。

```csv
user_id,arm,segment,closed,reopened,cost_fen,hours_observed
u001,A,支付异常,0,0,240,48
u002,B,退换货,1,1,198,48
u003,A,使用咨询,1,0,35,48
```

- `user_id` 使用不含个人身份信息的唯一编号。`arm` 只能取 A 或 B。`segment` 使用分组前已知的业务类别。
- `closed` 表示首次咨询是否关单。`reopened` 表示这次关单是否在 48 小时内重开。两列仅取 0 或 1。未关单时，重开标记只能是 0。
- `cost_fen` 按整数分记录同一观察窗口内的服务成本，包含转人工及重开处理。`hours_observed` 记录可观察的总时长。超过 48 小时的后续事件要在上游排除。
- 列名严格匹配，顺序不限。重复用户、空值、矛盾结果或观察不足 48 小时都会中止分析。每组不足两人无法估计成本方差。

```sh
# Run a release check against a CSV. Replace the path with your own experiment.
python3 -B -m liftcheck analyze knowledge.csv --check --out review
```

不加 `--check` 时，生成报告即正常退出。启用后，只有 `SHIP` 返回 0，其他判定返回 1，输入或文件错误返回 2。输出目录含 `index.html`、`metrics.csv`、`report.json`，重复运行会更新同名结果。报告保留分群标签和汇总值，不输出用户编号。

## 决策规则

三个比例均以该组全部用户为分母，因此 **48 小时解决率 = 首次关单率 − 重开用户率**。这避免了新版本改变关单人群构成时，只在已关单用户中比较重开的偏差。重开是可观察的服务信号，无法发现用户放弃求助的情况。

所有差值按 B 减 A 计算。以下界限是示例产品的预设要求，可在 [METRICS](liftcheck.py) 中按业务成本调整，正式实验应在查看结果前固定。

| 指标 | 通过条件 |
|---|---|
| 48 小时解决率 | 95% 区间下限高于 +1 个百分点 |
| 重开用户率 | 95% 区间上限低于 +1 个百分点 |
| 人均服务成本 | 95% 区间上限低于 +0.05 元 |
| 首次关单率 | 用于解释变化，不影响发布 |

1. 每组不足 200 人时返回 `HOLD`。这是最低样本检查，无法替代按基线和目标效应计算样本量。
2. 对照 1∶1 计划，用 Pearson 卡方检验检查样本比例失配（SRM）。若 p < 0.001，返回 `INVALID`。优先核查分组日志、缺失事件和入组条件。
3. 任一受约束指标的区间完全落在不可接受的一侧，返回 `BLOCK`。其余情况下，若区间跨越或触及门槛，返回 `HOLD`。所有要求都满足才返回 `SHIP`。

## 提前停止实验室

打开[交互演示](https://weizechen020420-sketch.github.io/liftcheck/peeking.html)，选“两组均为 50%”，把查看次数从 1 调到 20。两组真实解决率相同时，20,000 次模拟中，固定终点有 **954 次误报**。每次都按 5% 判断、显著就停，误报升到 **4,499 次**。其中 3,545 次如果继续到终点，差异就不显著了。拖动时间轴可以回放一条这样的轨迹，导出按钮可保存当前三种规则的 CSV。

| 每组最多 2,000 人 | 只看终点 | 看 20 次，未校正 | 看 20 次，Bonferroni 校正 |
| --- | ---: | ---: | ---: |
| 两组均为 50%，模拟误报次数 | 954 | 4,499 | 327 |
| 两组均为 50%，递推误报率 | 4.81% | 22.82% | 1.71% |
| A 为 48%、B 为 52%，递推双侧检出率 | 71.02% | 82.03% | 39.93% |

校正把 5% 平分给预先确定的查看时点。本例中它减少了误报，也更容易漏掉真实差异。单纯查看不改变统计规则，这里研究的是**差异一显著就停止**。两种情况分别用种子 4187 和 4188，各重复 20,000 次。同一场景内所有规则共用相同的实验轨迹。

每批每组各增加 100 名独立用户，最多 20 批。设每组已有 n 人，B 的成功数减 A 的成功数为 D。若 B 的真实成功率为 q、A 为 1−q，D+n 就是 B 的成功数加 A 的失败数，服从参数为 2n 和 q 的二项分布。程序用 q=0.5 的双侧尾概率设定整数边界，另用逐批概率递推求出首次触线的概率，与模拟对照。[数据文件](peeking.json)提供每个时点的计数和概率。95% Wilson 区间只描述单个模拟比例的抽样误差，多行同时比较时可能有个别行未覆盖递推值。

这个演示专门检验两组真实概率均为 50% 的假设，不适用于任意未知基线或动态修改查看计划。双侧检出也可能是 B 更差。演示不参与原有客服实验的发布判断。

```sh
python3 -B peeking.py --check
python3 -B -m unittest -v test_peeking
python3 -B peeking.py --seed 42 --trials 5000 --out build
```

第一条重算默认样例并逐字节核对 JSON 和 HTML。最后一条用另一组参数生成可离线打开的 `build/peeking.html` 和 `build/peeking.json`。全部计算只用 Python 标准库。

## 统计边界

- 比例差采用 Newcombe 独立样本混合得分区间，分别计算两组 Wilson 界限。即使两组都没有观察到重开，风险差区间仍有宽度。
- 成本差使用两组独立样本方差和正态近似。成本高度偏斜、极端事件稀少或同一客户下多个账号相关时，需要另外建模。
- 适用于固定终点、用户级独立随机分流。分流检查无法证明随机化成功。逐日反复查看并择机停止、按团队随机、上线前后直接对比均超出本方法的假设。
- 区间为单项 95% 区间。分群仅供诊断，不做多重比较调整。任一组少于两人的分群会列入 `omitted_segments`，其用户仍计入总体。

## 示例数据如何产生

`simulate()` 用用户编号的 SHA-256 摘要分别确定分组、业务类别、结果和成本扰动。每个用户只会进入“未关单、关单后重开、关单且未重开”中的一种状态。过早关单策略提高首次关单和重开的概率。知识库策略适度改善首次解决并降低重开概率。分流偏差场景沿用知识库策略，将实际 B 组概率改为 58%，分析端仍按原计划 50% 检查。

每笔成本含基础服务费、业务类别和小额扰动，B 组额外计入 4 分，未关单转人工增加 180 分，重开增加 120 分。这些参数用于展示质量与成本的权衡，不能当作真实业务收益。
