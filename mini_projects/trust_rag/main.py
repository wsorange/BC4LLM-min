import sys
import json
import os
from retrieval import read_docs, best_doc, best_snippet
from signature import doc_signature
from watermark import embed, detect

def run(base_dir, query):
    docs = read_docs(base_dir)
    if not docs:
        print(json.dumps({"error":"no_docs"}, ensure_ascii=False))
        return
    d, score = best_doc(query, docs)
    snip, sscore = best_snippet(query, d["text"]) 
    sig = doc_signature(d["text"]) 
    raw = "根据来源 " + d["id"] + " 提供信息：" + snip
    wm = embed(raw, sig)
    det = detect(wm, sig)
    out = {
        "query": query,
        "answer": wm,
        "citation": {"id": d["id"], "path": d["path"], "sha256": sig[:16]},
        "scores": {"doc": round(score, 4), "snippet": round(sscore, 4), "watermark": round(det, 4)}
    }
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    if len(sys.argv) < 2:
        print(json.dumps({"usage":"python main.py <query>"}, ensure_ascii=False))
    else:
        q = sys.argv[1]
        run(base, q)