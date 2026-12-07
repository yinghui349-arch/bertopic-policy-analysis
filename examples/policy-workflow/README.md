# 一个可运行的政策分析示例

这个示例用三条虚构政策演示从原文审读记录到表和图的过程。主题归属和主体工具编码已作为输入提供，便于在没有 BERTopic 或模型权重的环境中运行。

在技能目录执行以下命令。基础表格只需要 Python 3.10 或更新版本；选用 `--figures` 时还需安装 Matplotlib 和 NumPy，并准备中文字体。

```text
python scripts/build_policy_evidence_tables.py --input examples/policy-workflow/inputs --out policy-demo
python scripts/build_policy_evidence_tables.py --input examples/policy-workflow/inputs --out policy-demo-figures --figures
```

输出包含主题、主体、工具和关系统计表，并保留原文证据。例中收购贷款和库存检查各有一对明确的主体与工具。第三份文件中的公共支出补助仍待核，不计入工具频数。主题表中的未归类段落则仍计入总量。

发文、实施、监督等字段和实际项目的核验口径见[完整流程](../../references/policy-text-workflow.md)。
