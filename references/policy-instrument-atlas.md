# 政策工具多角度分析（v1.3）

本技能主要服务政策文本。整库政策分析默认同时完成主题概览与工具图谱；明确只要工具时，工具分支无需主题拟合。使用者不必预先编码。Agent负责语义判定，脚本负责证据一致性、统计与制图。不能把命令运行到待编码状态当作任务完成。

## 从原始材料到编码

使用已配置的本地 Python；统计与准备需标准库，制图需 Matplotlib、NumPy 和中文字体。不得上传语料到外部模型；默认由当前 Agent 分批阅读。模型与词频不直接产生工具真值。领域分类可由 Agent 根据条款修订，固定后记录版本，避免为图形好看调整类别。

```text
python -X utf8 -B scripts/run_policy.py INPUT --out RUN
# 粮食政策采用可替换的领域配置：
python -X utf8 -B scripts/run_policy.py INPUT --out RUN --config assets/grain-instrument-config.json
# --no-topics、--model 等参数转交既有 run_auto.py。
```

入口保留既有ZIP、TXT/PDF、清单和结构分段处理，在 RUN/corpus 保存不可变语料结果，在 RUN/coding 生成原文副本、bundle.json、coverage.json 和逐单元 coding-tasks.jsonl。准备后继续读完整单元、必要标题及相邻原文，分批更新编码；主题分支仍按 auto.md 回读并用 finish_auto.py 完成，不以工具图替代用户要求的主题图。

扫描件、附表及被预处理排除的内容按 corpus/preprocessing.json 回查。工具编码范围必须说明这些内容是否涵盖政策措施。发现正文被错误排除时先控制修复并重新建单元，不能宣称全文工具覆盖完整。

## 编码接口与判定

沿用 policy-coding/1 和 policy-coding-and-validation.md。五个字段：instrument（标签为配置工具ID）、goal（原文明示意图）、actor（行动主体）、stage（治理环节）、target（作用对象）。同单元每项识别分别建 assertion；未提及、不适用、待核均明确记录，不以缺行当零。原文字符偏移以包内TXT的Python字符串为准，BOM可去除，保留原有换行。

每条 present 断言保留 evidence_id、逐字quote、原文start/end、run_id、evidence_basis、review_status。Agent编码运行记 method=llm、实际model、prompt_version、codebook_version；复核 reviewer_id 可为 agent，不能冒充独立人工。未解决的 instrument/goal 待核或纯推断会阻止覆盖率发布，须补读、修正或明确另建范围受限的研究包，不默默删除难例。

关系方向固定：serves 为 instrument→goal；uses 为 actor→instrument；located_at 为 instrument→stage；targets 为 instrument→target。分别核查关系，禁止将同一条款的所有主体、工具、目标作笛卡尔组合。对当前图谱采用同一文件内的明示联系；跨文件传导保留原有通用关系分支，不混入这些计数。

财政保费补贴可以属于资源支持，保险保障属于风险安排；同一条款可记录两个行动。价格作为保险计价依据不自动等于价格调控。法规名称、文种、“加强管理”、原则倡议、否定和例外均结合上下文判断，避免监管类饱和。通用配置为起始框架；每个标签自带判定说明，结合研究对象增加正反例、边界例并冻结手册。

coverage.json 的 reviews 对每个实际读过的 unit_id 登记一条记录，含 reviewer_id、reviewed_fields（五字段）和 reviewed_relations（四关系类型）。只有确实核查了关系存在与不存在才能登记，不允许程序替 Agent 填满。代码检查登记完整性，不证明实际阅读或语义正确。

文件元数据 document.topic 为审核后的文件主导主题，不能直接用段落主题替代；document.period 为统一口径的时期，config.instrument_atlas.period_order 指定顺序。核对日期依据与分期，元数据缺失时保留缺项，禁止从文件名臆测。明确的年份和清单可用于回查。

## 统计和出图

```text
python -X utf8 -B scripts/policy_tools.py build RUN/coding/bundle.json --coverage RUN/coding/coverage.json --out ATLAS
python -X utf8 -B scripts/policy_tools.py verify ATLAS
```

图件依赖齐备时输出PNG、可编辑SVG、PDF、UTF-8 CSV、图表计划、可携带原文证据及HTML报告：

| 视角 | 图型与口径 |
|---|---|
| 工具、工具大类结构 | 文件覆盖率条形图；大类按文件并集去重 |
| 主题差异 | 文件主导主题×工具覆盖率热图，主题内文件作分母 |
| 时期配置 | 时期×工具覆盖率热图，各期文件作分母 |
| 目标指向 | 目标×工具明示服务率热图，明示目标文件作分母 |
| 目标关系变化 | 相邻时期服务率差值热图，百分点；底表保留两期原始率与分母 |
| 主体职责 | 主体×工具明示关系热图，明示主体文件作分母 |
| 环节、对象 | 分别与工具建关系热图，以明示环节/对象文件作分母 |
| 工具组合 | 完整工具集合的互斥组合条形图，无工具文件保留 |
| 工具共同出现 | 文件集合交并比Jaccard热图，共现不解释为协同 |

无适用分母记NA；多标签覆盖率不加总为100%。所有稀有类别保留，过长矩阵分页。statistics.csv 每格保留分子文件、分母文件和支持ID，atlas.json 保留统计快照。目标服务关系只纳入explicit证据，不拿共现替代。时间元数据不全时不静默丢掉缺失文件做完整年度推断。

## 原文解读与完整交付

build 输出是统计草稿。读图后从冻结包回查支持条款，写REVIEW.json：bundle_fingerprint 取 atlas.json；claims 对每个可用view至少一项，含view、disposition（supported/withhold）、statement、support_ids、countercheck、boundary。support_ids引用合格断言/关系。每项说明主要差异、适用对象/条件、反例检索范围与解释边界。无足够证据时withhold，不扩写成普遍判断。

```text
python -X utf8 -B scripts/policy_tools.py interpret ATLAS REVIEW.json --out DELIVERY
python -X utf8 -B scripts/policy_tools.py verify DELIVERY
```

交付 DELIVERY/report.html 及所需图、底表、证据；综合分析再链接主题报告。各视角是否生成及缺项见 figure-plan.json。解释完成器仅检查结构和证据引用资格，不证明解释正确。工具频繁不等于投入大或有效，需求型较少不自动等于政策缺陷；结合政策用途、文种构成及原文功能判断。定量研究另按独立验证规范取得人工标准，报告类别/关系精确率、召回率、F1、待核与人工分歧；不能将示例测试或Agent复核当准确性结果。
