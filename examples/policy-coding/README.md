# 可配置的政策编码示例

四段虚构能源、卫生、教育文本演示三个领域共享证据接口，不提供模型准确性基准。字段、关系、审阅身份和规则均为示例。使用 Python 3.10+ 标准库即可运行，不需要模型、API、BERTopic 或第三方包。

```text
python scripts/validate_policy_bundle.py examples/policy-coding/bundle.json
python scripts/test_policy_bundle.py
```

示例包含单元多项编码、跨文件任务细化、已复核推断、未知、不适用和未提及。推断即使重复一致率为 1，也不进入直接描述性频次；跨文件联系要求保留双方证据。输出中的 eligible ID 表示符合登记的计数条件，不表示脚本验证了语义正确性。

原有 examples/policy-workflow 与 build_policy_evidence_tables.py 继续处理旧 CSV。新接口不改变旧字段、主题归属、图形或统计。
