import os
import re

def read_docs(base_dir):
    docs_dir = os.path.join(base_dir, "docs")
    items = []
    if os.path.isdir(docs_dir):
        for name in os.listdir(docs_dir):
            p = os.path.join(docs_dir, name)
            if os.path.isfile(p) and name.lower().endswith(".txt"):
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    t = f.read()
                items.append({"id": os.path.splitext(name)[0], "path": p, "text": t})
    return items

def tokenize(s):
    s = s.lower()
    s = re.sub(r"[\n\r\t]", " ", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    parts = [x for x in s.split(" ") if x]
    return parts

def jaccard(a, b):
    sa = set(a)
    sb = set(b)
    if not sa and not sb:
        return 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / union if union else 0.0

def best_doc(query, docs):
    qt = tokenize(query)
    best = None
    best_score = -1.0
    for d in docs:
        dt = tokenize(d["text"]) 
        sc = jaccard(qt, dt)
        if sc > best_score:
            best = d
            best_score = sc
    return best, best_score

def split_sentences(t):
    t = re.sub(r"[\r\n]+", "。", t)
    parts = re.split(r"[。！？.!?]", t)
    parts = [x.strip() for x in parts if x.strip()]
    return parts

def best_snippet(query, text):
    qt = tokenize(query)
    best = ""
    best_score = -1.0
    for s in split_sentences(text):
        st = tokenize(s)
        sc = jaccard(qt, st)
        if sc > best_score:
            best = s
            best_score = sc
    return best, best_score