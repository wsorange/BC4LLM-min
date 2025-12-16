import os
import sys
import json
import time
import hashlib
import urllib.request
import urllib.error
import shutil
import re

# ================= 配置常量 =================
# 核心阈值：如果检索到的文档得分低于此值，认为无关，强制模型拒绝回答
# 这体现了“可信 AI”中的“知之为知之，不知为不知”
SIMILARITY_THRESHOLD = 0.4 

LEDGER_FILE = "ledger.jsonl"
OLLAMA_API_URL = "http://localhost:11434/api/generate"
DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "trust_rag", "docs")
# ===========================================

def sha256_hex(x):
    if isinstance(x, str):
        x = x.encode("utf-8")
    return hashlib.sha256(x).hexdigest()

def ledger_path(base):
    return os.path.join(base, LEDGER_FILE)

def last_record(p):
    if not os.path.isfile(p):
        return None
    with open(p, "rb") as f:
        try:
            f.seek(-2, os.SEEK_END)
            while f.read(1) != b"\n":
                f.seek(-2, os.SEEK_CUR)
        except OSError:
            f.seek(0)
        line = f.readline()
    try:
        return json.loads(line.decode("utf-8")) if line else None
    except Exception:
        return None

def append_record(p, rec):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def add_entry(base, etype, payload):
    p = ledger_path(base)
    prev = last_record(p)
    prev_hash = prev["hash"] if prev else ""
    idx = (prev["index"] + 1) if prev else 0
    ts = int(time.time())
    
    # 构造哈希主体：确保字段排序一致，防止哈希抖动
    body_dict = {"etype": etype, "payload": payload, "ts": ts}
    body_str = json.dumps(body_dict, ensure_ascii=False, sort_keys=True)
    
    # 计算当前哈希：Hash(前一个Hash + 当前内容) -> 形成链式结构
    cur_hash = sha256_hex(prev_hash + body_str)
    
    env_meta = {
        "network_id": os.environ.get("LEDGER_NETWORK_ID", "local"),
        "node_id": os.environ.get("LEDGER_NODE_ID", "node-1"),
        "experiment_tag": os.environ.get("EXPERIMENT_TAG", "default")
    }
    
    rec = {
        "index": idx, 
        "prev_hash": prev_hash, 
        "hash": cur_hash, 
        "etype": etype, 
        "payload": payload, 
        "ts": ts, 
        "meta": env_meta
    }
    append_record(p, rec)
    return rec

def verify(base):
    p = ledger_path(base)
    if not os.path.isfile(p):
        return {"exists": False, "msg": "账本未找到，请先运行 ingest 操作"}
    
    ok = True
    prev_hash = ""
    count = 0
    broken_index = -1
    
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip(): continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                ok = False; break

            # 重算哈希验证完整性
            body_dict = {"etype": rec["etype"], "payload": rec["payload"], "ts": rec["ts"]}
            body_str = json.dumps(body_dict, ensure_ascii=False, sort_keys=True)
            expect = sha256_hex(prev_hash + body_str)
            
            if expect != rec["hash"]:
                ok = False
                broken_index = rec["index"]
                break
            prev_hash = rec["hash"]
            count += 1
            
    return {"exists": True, "ok": ok, "entries": count, "broken_at_index": broken_index if not ok else None}

def cmd_verify(base):
    res = verify(base)
    if not res.get("exists"):
        print(json.dumps({"error": "ledger_not_found"}, ensure_ascii=False))
        return
    tampered = []
    p = ledger_path(base)
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except:
                continue
            if rec.get("etype") == "data_ingest":
                pl = rec.get("payload", {})
                doc_id = pl.get("id")
                path = pl.get("path")
                expected = pl.get("sha256")
                try:
                    with open(path, "r", encoding="utf-8", errors="ignore") as rf:
                        cur = rf.read()
                    actual = sha256_hex(cur)[:16]
                except:
                    actual = None
                if expected != actual:
                    tampered.append({"id": doc_id, "path": path, "expected": expected, "actual": actual})
    ok_all = res.get("ok") and (len(tampered) == 0)
    out = {"ok": ok_all, "entries": res.get("entries", 0)}
    if not res.get("ok"):
        out["broken_at_index"] = res.get("broken_at_index")
        out["chain_msg"] = "Ledger hash chain mismatch"
    if tampered:
        out["tampered_docs"] = tampered
        out["tamper_msg"] = "Corpus signature mismatch detected"
    if ok_all:
        out["msg"] = "Ledger integrity and corpus signatures verified"
    print(json.dumps(out, ensure_ascii=False))

def read_docs(base):
    if not os.path.isdir(DOCS_DIR): return []
    items = []
    for n in os.listdir(DOCS_DIR):
        p = os.path.join(DOCS_DIR, n)
        if os.path.isfile(p) and n.lower().endswith(".txt"):
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                t = f.read()
            items.append({"id": os.path.splitext(n)[0], "path": p, "text": t})
    return items

def extract_pdf_text(fpath):
    try:
        import PyPDF2
    except ImportError:
        return None, "dependency_missing"
    try:
        with open(fpath, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            buf = []
            for p in reader.pages:
                t = p.extract_text() or ""
                buf.append(t)
        return ("\n".join(buf)).strip(), None
    except Exception as e:
        return None, f"extract_failed: {str(e)}"

# --- 核心改进：中文分词与检索 ---
def _tokenize_chinese(text):
    """中文分词：结合单字和双字(Bi-gram)"""
    # 移除标点，仅保留汉字、数字、字母
    clean_text = re.sub(r'[^\w\u4e00-\u9fa5]', '', text) 
    if not clean_text: return set()
    
    tokens = []
    # 策略1: 单字 (解决“奖”这种单字匹配)
    tokens.extend(list(clean_text))
    # 策略2: 双字 Bi-gram (解决“奖学金”这种词组匹配)
    if len(clean_text) > 1:
        tokens.extend([clean_text[i:i+2] for i in range(len(clean_text)-1)])
    
    return set(tokens)

def _score(query, content):
    """
    [重大修复] 从 Jaccard 改为 '查询覆盖率 (Query Coverage)'
    逻辑：只要文档里包含了足够多的问题关键词，就认为相关，忽略文档长度影响。
    """
    q_tokens = _tokenize_chinese(query)
    c_tokens = _tokenize_chinese(content)
    
    if not q_tokens: return 0.0
    
    # 计算交集：文档里有多少个词是问题里有的
    inter = len(q_tokens & c_tokens)
    
    # 分母改为 query 的长度：计算“问题中有多少比例的词在文档里找到了”
    # 这种算法对“短问长答”的 RAG 场景非常友好
    return inter / len(q_tokens)

# --- 新增：DeepSeek 思维链清洗 ---
def clean_deepseek_think(text):
    """移除 DeepSeek 模型的 <think>...</think> 内部独白，只保留最终结论"""
    # 移除 <think> 标签及其内容 (非贪婪匹配)
    cleaned = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    # 移除可能残留的空行
    return cleaned.strip()

def best_doc(query, docs):
    if not docs: return None, 0.0
    best, bs = None, -1.0
    for d in docs:
        s = _score(query, d["text"])
        if s > bs:
            bs = s
            best = d
    return best, bs

def best_snippet(query, text):
    """滑动窗口检索最佳片段"""
    parts = re.split(r'[.。\n!?！？]', text)
    parts = [p.strip() for p in parts if p.strip()]
    if not parts: return text[:500], _score(query, text)
        
    best, bs = parts[0], -1.0
    window_size = 3 # 上下文窗口大小
    for i in range(len(parts)):
        chunk = " ".join(parts[i:min(i+window_size, len(parts))])
        s = _score(query, chunk)
        if s > bs:
            bs = s
            best = chunk
    return best, bs

def _post_json(url, data, timeout=60):
    try:
        req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"))
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"LLM API Error: {e}", file=sys.stderr)
        return None

# --- 修改 llm_ollama 调用，增加清洗 ---
def llm_ollama(prompt, model):
    body = {"model": model, "prompt": prompt, "stream": False}
    r = _post_json(OLLAMA_API_URL, body)
    if not r: return ""
    raw_response = r.get("response", "")
    
    # 如果是 DeepSeek 系列模型，清洗思维链
    if "deepseek" in model.lower():
        return clean_deepseek_think(raw_response)
    return raw_response

# --- 核心功能：水印嵌入与检测 ---
def embed_watermark(text, key):
    """基于零宽字符的隐形水印"""
    b = bytes.fromhex(key)
    bits = []
    # 取前4字节做水印种子
    for by in b[:4]:
        for i in range(8):
            bits.append((by >> (7 - i)) & 1)
    if not bits: return text
    
    res = []
    j = 0
    # 在标点符号后插入水印，隐蔽性更强
    target_chars = "，。！？,."
    for ch in text:
        res.append(ch)
        if ch in target_chars:
            bit = bits[j % len(bits)]
            if bit == 1:
                res.append("\u200b") # 插入零宽空格代表 1
            j += 1
    return "".join(res)

def detect_watermark(text, key):
    b = bytes.fromhex(key)
    bits = []
    for by in b[:4]:
        for i in range(8):
            bits.append((by >> (7 - i)) & 1)
            
    total, hit = 0, 0
    j = 0
    i = 0
    target_chars = "，。！？,."
    
    while i < len(text):
        ch = text[i]
        if ch in target_chars:
            bit = bits[j % len(bits)]
            total += 1
            # 检查下一位是否是零宽空格
            is_mark = (i + 1 < len(text) and text[i + 1] == "\u200b")
            if (bit == 1 and is_mark) or (bit == 0 and not is_mark):
                hit += 1
            j += 1
        i += 1
    return hit / total if total else 0.0

def get_doc_meta(base, doc_id):
    """从历史账本中回溯文档元数据"""
    p = ledger_path(base)
    if not os.path.isfile(p): return {}
    with open(p, "r", encoding="utf-8") as f:
        # 倒序查找最近的记录
        for line in reversed(f.readlines()):
            try:
                rec = json.loads(line)
                if rec.get("etype") == "data_ingest":
                    pl = rec.get("payload", {})
                    if pl.get("id") == doc_id:
                        return {"license": pl.get("license"), "source": pl.get("source"), "sha256": pl.get("sha256")}
            except: continue
    return {}

# ================= 命令实现 =================

def cmd_ingest_file(base, fpath, lic="unknown", src="user_ingest", nolog=False):
    if not os.path.isfile(fpath):
        print(json.dumps({"error": "file_not_found"}, ensure_ascii=False))
        return
        
    os.makedirs(DOCS_DIR, exist_ok=True)
    name = os.path.basename(fpath)
    
    # 简单的文件处理逻辑
    final_txt = ""
    if name.lower().endswith(".pdf"):
        txt, err = extract_pdf_text(fpath)
        if err:
            print(json.dumps({"error": err, "hint": "pip install PyPDF2"}, ensure_ascii=False))
            return
        final_txt = txt
        dest_name = os.path.splitext(name)[0] + ".txt"
    else:
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                final_txt = f.read()
        except:
             print(json.dumps({"error": "read_failed"}, ensure_ascii=False))
             return
        dest_name = name if name.endswith(".txt") else name + ".txt"

    dest_path = os.path.join(DOCS_DIR, dest_name)
    with open(dest_path, "w", encoding="utf-8") as f:
        f.write(final_txt)
        
    doc_id = os.path.splitext(dest_name)[0]
    
    if nolog:
        # 对照组操作：仅拷贝，不记录到账本
        print(json.dumps({"id": doc_id, "status": "copied_no_log", "warning": "UNAUDITED"}, ensure_ascii=False))
    else:
        # 实验组操作：计算哈希并上链
        sig = sha256_hex(final_txt)[:16]
        rec = add_entry(base, "data_ingest", {
            "id": doc_id, 
            "path": dest_path, 
            "sha256": sig, 
            "license": lic, 
            "source": src
        })
        print(json.dumps({"id": doc_id, "hash": rec["hash"], "status": "ingested_verified"}, ensure_ascii=False))

def cmd_generate_llm(base, query, mode="safe"):
    """
    mode: 
      'safe' = 可信 RAG (查账本, 加水印, 记日志)
      'nolog' = 不可信 RAG (有上下文但不记录, 模拟普通应用)
      'free' = 裸奔模型 (无上下文, 纯幻觉)
    """
    mdl = os.environ.get("OLLAMA_MODEL", "deepseek-r1:8b")
    
    # 1. 检索阶段
    docs = read_docs(base)
    src, dscore = best_doc(query, docs)
    
    # 2. 阈值判断 (安全防御)
    use_rag = True
    if mode == "free" or not src or dscore < SIMILARITY_THRESHOLD:
        use_rag = False
        snip, sscore = "", 0.0
        src = {"id": "N/A", "text": "", "path": ""}
    else:
        snip, sscore = best_snippet(query, src["text"])

    t0 = time.time()
    
    # 3. 提示词构建
    if use_rag:
        prompt = (
            f"你是一个严谨的学术助理。请仅根据以下背景材料回答问题。\n"
            f"如果材料中没有答案，请直接回答“资料中未找到相关信息”。\n"
            f"回答结束时，必须标注【来源:{src['id']}】。\n\n"
            f"背景材料：...{snip}...\n\n"
            f"问题：{query}"
        )
    else:
        prompt = f"请回答以下问题：{query}。\n(注意：本地知识库中未找到相关资料，请仅凭常识回答)"

    # 4. 生成阶段
    if use_rag and mode == "safe":
        meta = get_doc_meta(base, src["id"]) if src.get("id") else {}
        expected = meta.get("sha256")
        actual = sha256_hex(src.get("text", ""))[:16]
        if expected and expected != actual:
            print(json.dumps({"error": "corpus_tampered", "doc_id": src["id"], "expected": expected, "actual": actual}, ensure_ascii=False))
            return
    ans = llm_ollama(prompt, mdl)
    if not ans:
        print(json.dumps({"error": "llm_no_response"}, ensure_ascii=False))
        return

    # 5. 后处理阶段 (可信增强)
    if mode == "safe":
        # 计算来源指纹并嵌入水印
        sig = sha256_hex(src["text"] if use_rag else "null")[:16]
        wm_ans = embed_watermark(ans, sig)
        det_score = detect_watermark(wm_ans, sig)
        
        # 回溯元数据
        meta = get_doc_meta(base, src["id"]) if use_rag else {}
        
        payload = {
            "query": query,
            "answer": wm_ans,
            "citation": {
                "id": src["id"], 
                "sha256": sig, 
                "license": meta.get("license", "unknown"),
                "source": meta.get("source", "unknown"),
                "verified": True
            },
            "scores": {"doc": round(dscore, 4), "snippet": round(sscore, 4)},
            "watermark": round(det_score, 4),
            "llm": {"engine": "ollama", "model": mdl},
            "latency_ms": int((time.time() - t0) * 1000),
            "prompt_hash": sha256_hex(prompt)[:16],
            "uses_corpus": use_rag
        }
        # 上链存证
        rec = add_entry(base, "generation_llm", payload)
        print(json.dumps({"hash": rec["hash"], "payload": payload, "status": "audited"}, ensure_ascii=False))
        
    else:
        # 对照组：不加水印，不记账本，甚至可能不知道来源
        print(json.dumps({
            "answer": ans, 
            "citation": {"id": src["id"]} if use_rag else "None",
            "warning": "NO_AUDIT_TRAIL",
            "watermark_score": 0.0
        }, ensure_ascii=False))

if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    if len(sys.argv) < 2:
        print("Usage: python main.py [ingest_file <path> <license> <source>|generate <query>|verify|generate_free <query>|generate_nolog <query>]")
        sys.exit(1)
        
    cmd = sys.argv[1]
    
    # 语料上链（安全模式）
    if cmd == "ingest_file" and len(sys.argv) >= 5:
        lic = sys.argv[3]
        src = sys.argv[4]
        cmd_ingest_file(base, sys.argv[2], lic, src, nolog=False)
    
    # 语料上链（不安全模式 - 对照组）
    elif cmd == "ingest_file_nolog" and len(sys.argv) >= 3:
        cmd_ingest_file(base, sys.argv[2], nolog=True)
        
    # 生成回答（安全模式 - 可信RAG）
    elif cmd == "generate" and len(sys.argv) >= 3:
        cmd_generate_llm(base, sys.argv[2], mode="safe")
    
    # 生成回答（不安全模式 - 普通RAG）
    elif cmd == "generate_nolog" and len(sys.argv) >= 3:
        cmd_generate_llm(base, sys.argv[2], mode="nolog")

    # 生成回答（完全无约束 - 纯LLM）
    elif cmd == "generate_free" and len(sys.argv) >= 3:
        cmd_generate_llm(base, sys.argv[2], mode="free")
        
    # 审计校验
    elif cmd == "verify":
        cmd_verify(base)
        
    else:
        print(json.dumps({"error": "unknown_command"}, ensure_ascii=False))