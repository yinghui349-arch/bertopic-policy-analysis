# bertopic-policy-analysis

**给它一批政策文件，读出政策在谈什么、谁来做、用什么办法。**

v1.1.0 支持从原文提出研究问题、试算主题、回查反例，并按证据选择图表。也可以从其他领域语料开始，无需先给出论文题目或主题数。

[下载发行版](https://github.com/yinghui349-arch/bertopic-policy-analysis/releases/latest) · [中文说明](SKILL.zh-CN.md)

> 用 $bertopic-policy-analysis 无人值守分析这个文件夹。请自主选题并完成分析，给出原文解读、反例、图表、底表和暂时不能判断的事项。

使用支持本地技能的 Agent 时，将解压后的 `bertopic-policy-analysis` 文件夹放在项目的 `.agents/skills/` 中，确认 `SKILL.md` 位于技能目录第一层。使用上面的提示并附文件路径即可。已有问题、清单或模型时也可以直接提供。

## 试跑

进入含 `SKILL.md` 的目录。基础流程使用 Python 3.10+ 标准库，不调用外部 API。结果写入指定的新目录，不能放在输入目录内。

```text
python -X utf8 -B scripts/run_auto.py examples/auto/corpus.csv --out ../studio-demo
python -X utf8 -B scripts/run_auto.py --verify ../studio-demo
```

打开 `../studio-demo/report.html`。演示材料为 [18 条虚构记录](examples/auto/corpus.csv)。换成自己的文件或目录时，另选结果目录。若直接运行脚本，只生成统计、候选问题、可用的机器分簇、复核队列和图表。通过 Agent 调用时，它还会[回读原文并撰写解读](references/auto.md)，用 `check_interpretation.py` 核对引文和来源，再交付单独的 `interpretation.html` 与 `evidence.json`。

| 需要的能力 | 准备条件 |
| --- | --- |
| 文本与表格 | TXT、MD、DOCX、CSV、TSV、JSON、JSONL、NDJSON。表格每行一条，可用“正文”“文本”或 `text` 等列名，歧义时用 `--text-column` 指定。可附年份、地区或机关。 |
| PDF 与 Excel | 在选定环境执行 `python -m pip install -r requirements-input.txt`。扫描件需要另行 OCR，表格公式不作为原文。 |
| 离线 BERTopic | 预先安装 `python -m pip install -r requirements-topics.txt`，准备可信的本地 SentenceTransformer 模型并用 `--model` 指定目录。中文默认尝试本地缓存中的 BAAI/bge-small-zh-v1.5。其他语言可指定匹配的编码器和自行核实的分词配置。运行时不会下载模型。 |
| 只做文字诊断 | 使用 `--no-topics`。模型不可用或样本不足时也会保留文字分析和原因。 |
| 复核运行环境 | 在技能目录运行 `python -X utf8 -B -m unittest discover -s scripts -p "test*.py"`。部分测试依赖可选库，PDF 测试还使用 reportlab。 |

## 如何使用结果

脚本按原文去重并保留来源。条形图标出实际分母，字段一致且各组有足够记录时可生成检索词覆盖热图。每次运行会记录原文、片段、底表、处理提示和文件校验值。报告目录包含输入文本，请与软件源码分开保存。

自动流程支持探索性描述。两份文件用了相同措辞，承担的职责可能不同。政策规定了行动，也无法单凭条文证明已经执行。资料不足时，报告会说明能支持哪些判断、哪些问题还缺证据。正式建模、独立验证和投稿复现按[研究流程](SKILL.md)另行开展。

## 政策研究可以回答哪些问题

| 你想知道什么 | 你会拿到什么 |
| --- | --- |
| **政策主题** · 文件主要谈什么？ | 主题清单和分布图，例如最低收购价、粮食储备、高标准农田建设。 |
| **政策主体** · 谁发文、谁执行、谁监督？ | 按职责整理的机构清单，能回查相应政策条款。 |
| **政策工具** · 文件规定了什么办法？ | 贷款、补贴、检查等措施清单。条款明确分工时，可以画出主体与工具的关系。 |
| **政策比较与要点** · 内容怎样变化、哪些任务相互承接？ | 经复核的条款对照、变化及结论证据表。 |
| **匹配或文本评价** · 政策对应哪些需求、覆盖哪些指标？ | 按需开展条件匹配、分层指标及独立验证，不把文本评分当实际效果。 |

### 一句话启动

> 用 `$bertopic-policy-analysis` 分析这批政策，围绕我的研究问题选择主题、条款编码和比较步骤，提供结论、图表与原文依据。

### 基础概览怎么做

1. **整理文件**。核对文件和日期，按条款划分正文，保留回查位置。
2. **找主题**。用 BERTopic 找出讨论相近的段落，回读原文确定主题名称和边界。
3. **查主体与工具**。逐条核对谁负责、采取什么措施，区分发文、实施、监督等职责。
4. **核验并出图**。核对原文、文件数和统计口径，再按研究问题和已有数据选择图型。可以看议题如何随时间变化、不同部门各自关注什么，或哪些主体负责哪些措施。更多图型及所需数据见[论文制图指南](references/paper-figures.md)。

例如，最低收购价政策规定由中储粮直属企业承贷。**最低收购价**是议题，**中储粮直属企业**是实施主体，**收购贷款**是工具。图中一条关系可以回到这条规定。

### 从哪里开始

- [任务入口](references/policy-text-workflow.md)按研究问题选择流程；只编码或制图无需先拟合主题。
- [通用编码示例](examples/policy-coding/README.md)用能源、卫生与教育虚构文本验证多标签和关系证据，无需模型或第三方包。
- [四篇研究的迁移依据](references/policy-method-evidence.md)说明匹配、知识抽取、分层评价及可选轻量模型的来源与边界。
- [离线小例子](examples/policy-workflow/README.md)演示如何从复核后的条款生成三类结果及图表。
- [完整政策分析流程](references/policy-text-workflow.md)记录每一步的输入、产出和核验办法。
- [技能入口](SKILL.md)与[中文说明](SKILL.zh-CN.md)保留 BERTopic 调参、原文复核、词典和论文制图流程。

调参与验证流程派生自 [Roblis0n/Bertopic-tuning](https://github.com/Roblis0n/Bertopic-tuning)，保留 [MIT 许可证](LICENSE)。
