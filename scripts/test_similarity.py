# coding=utf-8
"""测试去重相似度算法（含词袋相似度优化）"""
from difflib import SequenceMatcher
import re

def normalize_title(title):
    title = re.sub(r'\[.*?\]', '', title)
    title = re.sub(r'[^\w\u4e00-\u9fff]', '', title)
    return title.lower().strip()

def tokenize(text):
    tokens = set()
    english_words = re.findall(r'[a-z0-9]+', text)
    tokens.update(english_words)
    chinese_chars = re.findall(r'[\u4e00-\u9fff]', text)
    for i in range(len(chinese_chars) - 1):
        tokens.add(chinese_chars[i] + chinese_chars[i + 1])
    tokens.update(chinese_chars)
    return tokens

def bag_of_words(text):
    tokens = set()
    english_words = re.findall(r'[a-z0-9]+', text)
    tokens.update(english_words)
    chinese_chars = re.findall(r'[\u4e00-\u9fff]', text)
    for i in range(len(chinese_chars) - 1):
        tokens.add(chinese_chars[i] + chinese_chars[i + 1])
    return tokens

def compute_similarity_v1(a, b):
    """旧版：SequenceMatcher + Jaccard"""
    if not a or not b: return 0.0
    if a == b: return 1.0
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if short in long and len(short) >= len(long) * 0.5: return 0.9
    seq_ratio = SequenceMatcher(None, a, b).ratio()
    words_a = tokenize(a)
    words_b = tokenize(b)
    if words_a and words_b:
        intersection = len(words_a & words_b)
        union = len(words_a | words_b)
        jaccard = intersection / union if union > 0 else 0.0
    else:
        jaccard = 0.0
    max_sim = max(seq_ratio, jaccard)
    avg_sim = (seq_ratio + jaccard) / 2
    if max_sim >= 0.85: return max_sim
    return max_sim * 0.6 + avg_sim * 0.4

def compute_similarity_v2(a, b):
    """新版：SequenceMatcher + Jaccard + 词袋相似度"""
    if not a or not b: return 0.0
    if a == b: return 1.0
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if short in long and len(short) >= len(long) * 0.5: return 0.9
    seq_ratio = SequenceMatcher(None, a, b).ratio()
    words_a = tokenize(a)
    words_b = tokenize(b)
    if words_a and words_b:
        intersection = len(words_a & words_b)
        union = len(words_a | words_b)
        jaccard = intersection / union if union > 0 else 0.0
    else:
        jaccard = 0.0
    bow_a = bag_of_words(a)
    bow_b = bag_of_words(b)
    if bow_a and bow_b:
        overlap = len(bow_a & bow_b)
        shorter_len = min(len(bow_a), len(bow_b))
        bow_sim = overlap / shorter_len if shorter_len > 0 else 0.0
    else:
        bow_sim = 0.0
    max_sim = max(seq_ratio, jaccard, bow_sim)
    avg_sim = (seq_ratio + jaccard + bow_sim) / 3
    if max_sim >= 0.85: return max_sim
    return max_sim * 0.6 + avg_sim * 0.4

tests = [
    ('OpenAI发布GPT-5', 'GPT-5正式发布OpenAI', True),
    ('苹果发布iPhone16', '华为发布Mate70', False),
    ('特斯拉股价大涨', '特斯拉股价暴跌', False),
    ('AI大模型最新进展', 'AI大模型最新进展汇总', True),
    ('Python3.13发布', 'Python3.12更新', False),
    ('[微博]OpenAI发布GPT-5', 'GPT-5正式发布！OpenAI再出大招', True),
    ('Claude4发布', 'Anthropic发布Claude4', True),
]

print("=== 旧版算法 (v1: seq+jaccard) ===")
for a, b, expected in tests:
    na, nb = normalize_title(a), normalize_title(b)
    sim = compute_similarity_v1(na, nb)
    status = 'PASS' if (sim >= 0.75) == expected else 'FAIL'
    print(f'{status}: "{a}" vs "{b}" -> sim={sim:.3f} (expect_dedup={expected})')

print("\n=== 新版算法 (v2: seq+jaccard+bow) ===")
for a, b, expected in tests:
    na, nb = normalize_title(a), normalize_title(b)
    sim = compute_similarity_v2(na, nb)
    status = 'PASS' if (sim >= 0.75) == expected else 'FAIL'
    print(f'{status}: "{a}" vs "{b}" -> sim={sim:.3f} (expect_dedup={expected})')