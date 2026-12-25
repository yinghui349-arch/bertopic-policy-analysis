# 政策编码与独立验证

## 类别、证据与原文

在版本化手册中登记字段、标签、纳入排除条件、正反例、边界例及不适用情形。主题可提出内容类别，但出现频繁不自动成为评价指标。领域、文种和任务可使用不同工具框架。修改后保留交叉表并复核受影响记录。

输入完整条款、必要标题/上下文、手册和输出结构；LLM 输出值、引文位置、简短判定依据和待核状态，不要求冗长思维过程。保留原文，区分未提及、不适用、无法判断和已识别；没有证据不补写常识。缺失判断须说明检查范围，部分文本无结果不证明整份文件不存在。

按研究需要启用目标、任务、工具、主体、角色、行动、对象、规范表达、条件、范围、期限、资源和反馈。原则、定义和倡导不因没有预算或处罚而自动判低质量。机关简称要核对，标题机关不自动成为实施主体。

同一单元允许多标签与多行动；关系独立核验。明确服务、执行职责、资源传递、署名、共现分别定义，不把各主体与各工具作笛卡尔组合。否定、条件、例外和适用范围进入编码与统计规则。

## 独立验证与运行

先核对旧编码的来源；词典、LLM、教师模型和旧结果不自动成为金标准。定量研究按真实范围分层抽样，覆盖时期、文种、类别、稀有项和难例。独立人工编码并裁决分歧；按父文件、修订组、近重复来源隔离校准与最终测试，数量和停止规则根据目标精度校准。

报告字段/关系精确率、召回率和 F1、端点及条件错误、人工分歧、待核比例与覆盖。语义相似指标不能验证地域、数字、资格或否定。重复运行一致性、自报置信度与人工准确性分别报告；重复投票频率仅用于复核排序，不当作正确概率。互斥和层级约束须预先声明，保存违反约束的原输出。

按问题比较词典、不同模型、示例/上下文/证据约束等基线或消融。冻结提示词、手册和测试集；用测试错误调参后，该集转为校准材料，重新取得独立测试。模型、提示词、手册、配置和输入版本一并保存；按单元缓存、断点续跑，只重跑受影响部分。上下文长度与重试策略本地配置，禁止静默截断。

只有规模、成本或部署需求支持时才训练轻量模型。LLM 教师标签须人工校正，学生需要独立人工标准及简单基线，报告分类、稀有项、成本与漂移。学生拟合教师不证明语义正确；提示优化、训练和测试保持来源隔离。

## 编码包接口

JSON 包包含 schema_version、config、documents、units、evidence、runs、assertions、relations，可选 claims。原文为包内 UTF-8 TXT；偏移基于去除 BOM、归一化换行后的 Python 字符串，从零开始、右端不含。

- config.codebook.fields / relations 以稳定 ID 为键定义语义，字段可配 labels。
- assertions 含 assertion_id、unit_id、field_id、state、value、evidence_ids、evidence_basis、review_status、run_id。state 为 present、not_mentioned、not_applicable 或 uncertain。
- evidence_basis 为 explicit、contextual 或 inferred；review_status 为 unreviewed、confirmed、uncertain 或 rejected。confirmed 记录 reviewer_id；它表示登记的复核身份，不证明完成了独立人工评测。已复核推断不混入直接描述性频次。
- present 须有证据；not_mentioned 列 coverage_unit_ids；not_applicable 写 rationale；uncertain 不标 confirmed。
- relations 含配置类型、两个断言端点、证据、运行与复核状态，跨文件保留双方原文。
- runs.method 为 human、rule、llm 或 student；人工有 reviewer_id，规则有 rule_version；LLM 有 model、prompt_version、codebook_version；学生另有 teacher_run_id 与 gold_evaluation_artifact。

validate_policy_bundle.py 只将 present、confirmed、explicit/contextual 的断言列为可计数；关系还需合格端点。待核、推断与拒绝记录保留。结构与引文通过不等于语义正确，也不等于已完成独立准确性评测。
