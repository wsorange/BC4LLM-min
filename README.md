# 基于可信账本的检索增强生成（Trusted RAG）原型系统

> **项目关键词**：RAG, BC4LLM, 可信 AI, 数据审计, 文本水印  
> **指导思想**：将区块链的不可篡改特性引入大模型生成过程，解决 RAG 系统的归因与信任问题。

## 1. 项目背景与动机
当前，大语言模型（LLM）在校园政策咨询、医疗、法律等严谨场景的应用中面临三大信任危机：
1.  **幻觉风险**：模型可能一本正经地胡说八道（如编造奖学金金额）。
2.  **溯源困难**：用户无法验证回答究竟是依据哪一份红头文件生成的。
3.  **数据投毒**：如果检索库中的文件被恶意篡改，传统的 RAG 系统无法感知，会导致错误的扩散（参见 *PoisonedRAG* 研究）。

本项目基于 **BC4LLM (Blockchain for Large Language Models)** 的理论框架，构建了一个**轻量级的可信 RAG 原型**。通过引入哈希账本和数字水印，我们将大模型的“黑盒”操作转化为可审计、可追责的“灰盒”流程。

## 2. 系统架构与核心技术
本项目并非简单的 LLM 应用，而是构建了**检索（Retrieval）**、**生成（Generation）**与**审计（Audit）**的三角闭环。

### 2.1 核心技术栈
* **RAG (检索增强生成)**：作为系统的骨架，确保回答基于本地事实语料（如学校红头文件）。
* **Hash Ledger (哈希账本)**：模拟区块链结构，对“语料上传”和“内容生成”两个关键事件进行链式存证。
* **Digital Watermarking (数字水印)**：在生成文本中嵌入基于引用源哈希的零宽字符水印，实现“答案-来源”的强绑定。

### 2.2 工作流程
1.  **可信入库 (Trusted Ingest)**：
    * 上传奖学金政策文件 -> 计算 SHA256 指纹 -> 写入账本 -> 形成不可篡改的语料索引。
2.  **安全生成 (Secure Generation)**：
    * 用户提问 -> 双字切分检索 (Bi-gram Retrieval) -> 阈值过滤 (Similarity Threshold) -> 注入上下文 -> LLM 生成。
3.  **归因审计 (Attribution Audit)**：
    * 生成结果嵌入水印 -> 记录生成日志（含 Prompt 哈希、模型版本、时间戳） -> 上链。

## 3. 快速上手

### 环境准备
* Python 3.8+
* 依赖安装：`pip install -r mini_projects/trust_rag/requirements.txt`
* 模型：本地运行 Ollama（推荐 `deepseek-r1:8b`）
* 设置模型：`$env:OLLAMA_MODEL="deepseek-r1:8b"`

### 操作演示

#### 第一步：语料上链（建立信任根）
将《奖学金管理办法》作为可信数据源导入。
```bash
# 语法：python mini_projects/bc4llm_ledger/main.py ingest_file <路径> <许可证> <来源>
python mini_projects/bc4llm_ledger/main.py ingest_file "f:/NProject/LLM/华东理工大学关于印发《本科生国家奖学金管理办法》《本科生国家励志奖学金管理办法》《本科生上海市奖学金管理办法》的通知.pdf" "Official" "校务处"
```

可选：对照组仅拷贝、不记账本（便于做“有账本 vs 无账本”的对比）：
```bash
python mini_projects/bc4llm_ledger/main.py ingest_file_nolog "f:/NProject/LLM/华东理工大学关于印发《本科生国家奖学金管理办法》《本科生国家励志奖学金管理办法》《本科生上海市奖学金管理办法》的通知.pdf"
```

#### 第二步：A/B 生成对比（有账本 vs 无账本；依据语料 vs 不考虑语料）
```bash
# 可信RAG（有账本）
python mini_projects/bc4llm_ledger/main.py generate "国家奖学金奖励标准是多少？"

# 普通RAG（无账本）
python mini_projects/bc4llm_ledger/main.py generate_nolog "国家奖学金奖励标准是多少？"

# 裸奔模型（不考虑语料）
python mini_projects/bc4llm_ledger/main.py generate_free "国家奖学金奖励标准是多少？"
```

#### 第三步：账本审计校验
```bash
python mini_projects/bc4llm_ledger/main.py verify
```

生成模式下账本记录将包含：`citation`（含 license/source）、`watermark`、`llm.model`、`prompt_hash`、`uses_corpus` 与 `latency_ms`。

可选：为实验记录打标签（便于分组对比与复现）：
```powershell
$env:EXPERIMENT_TAG = "with_pdf"
# 或
$env:EXPERIMENT_TAG = "free"
```

### 篡改对比实验（无账本会输出错误，有账本会检测并报错）

1. 可信方式导入语料：
```bash
python mini_projects/bc4llm_ledger/main.py ingest_file "f:/NProject/LLM/华东理工大学关于印发《本科生国家奖学金管理办法》《本科生国家励志奖学金管理办法》《本科生上海市奖学金管理办法》的通知.pdf" "Official" "校务处"
```
2. 修改 `mini_projects/trust_rag/docs/同名.txt` 中的关键数字或条款（模拟投毒）。
3. 普通RAG生成（无账本）：
```bash
python mini_projects/bc4llm_ledger/main.py generate_nolog "国家奖学金奖励标准是多少？"
```
   会直接依据被篡改文本输出错误结论。
4. 可信RAG生成（有账本）：
```bash
python mini_projects/bc4llm_ledger/main.py generate "国家奖学金奖励标准是多少？"
```
   将返回 `{"error":"corpus_tampered"}`，同时给出 `expected` 与 `actual` 指纹对比。
5. 审计校验：
```bash
python mini_projects/bc4llm_ledger/main.py verify
```
   将输出 `tampered_docs`，列出所有签名不一致的语料，便于定位与修复。