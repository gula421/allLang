import json
from pathlib import Path
from typing import Dict, List, Set
from tqdm import tqdm

# ==========================================
# 1. 讀取通用詞頻表 (格式: "word count")
# ==========================================
def load_frequency_list(filepath: str, max_lines: int = 50000) -> List[str]:
    """
    讀取詞頻表，只回傳依頻率排序的單字列表。
    """
    words = []
    with open(filepath, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= max_lines:
                break
            parts = line.strip().split()
            if len(parts) >= 1:
                word = parts[0].strip()
                if not word.isdigit() and len(word) > 0:
                    words.append(word)
    return words


# ==========================================
# 2. 各語言 NLP 處理器
# ==========================================

def extract_spacy(words: List[str], model_name: str, target_count: int = 1000) -> Dict[str, List[str]]:
    """處理法文 (fr) 與義大利文 (it)"""
    import spacy
    nlp = spacy.load(model_name, disable=["parser", "ner"])

    result = {"nouns": [], "verbs": [], "adjectives": []}
    seen: Dict[str, Set[str]] = {"nouns": set(), "verbs": set(), "adjectives": set()}

    pos_map = {
        "NOUN": "nouns",
        "VERB": "verbs",
        "ADJ": "adjectives",
    }

    pbar = tqdm(total=len(words), desc=f"spaCy ({model_name})", unit="word")
    for doc in nlp.pipe(words, batch_size=500):
        pbar.update(1)
        if all(len(result[k]) >= target_count for k in result):
            break
        if len(doc) != 1:
            continue
        token = doc[0]
        if token.pos_ in pos_map and token.is_alpha:
            category = pos_map[token.pos_]
            lemma = token.lemma_.lower()
            if lemma not in seen[category] and len(result[category]) < target_count:
                seen[category].add(lemma)
                result[category].append(lemma)
                pbar.set_postfix(
                    N=len(result["nouns"]),
                    V=len(result["verbs"]),
                    Adj=len(result["adjectives"]),
                )
    pbar.close()
    return result


def extract_japanese(words: List[str], target_count: int = 1000) -> Dict[str, List[str]]:
    """處理日文 (jp) - 使用 Janome，並將な形容詞（形容動詞語幹）歸入 adjectives"""
    from janome.tokenizer import Tokenizer
    tokenizer = Tokenizer()

    result = {"nouns": [], "verbs": [], "adjectives": []}
    seen: Dict[str, Set[str]] = {"nouns": set(), "verbs": set(), "adjectives": set()}

    pbar = tqdm(words, desc="Janome (JP)", unit="word")
    for word in pbar:
        if all(len(result[k]) >= target_count for k in result):
            break
        tokens = list(tokenizer.tokenize(word))
        if len(tokens) != 1:
            continue
        token = tokens[0]
        pos_parts = token.part_of_speech.split(",")
        main_pos = pos_parts[0]
        sub_pos = pos_parts[1]
        base_form = token.base_form if token.base_form != "*" else token.surface

        if main_pos == "名詞" and sub_pos in ("一般", "サ変接続"):
            cat = "nouns"
        elif main_pos == "動詞" and sub_pos == "自立":
            cat = "verbs"
        elif (main_pos == "形容詞" and sub_pos == "自立") or (
            main_pos == "名詞" and sub_pos == "形容動詞語幹"
        ):
            cat = "adjectives"
        else:
            continue

        if base_form not in seen[cat] and len(result[cat]) < target_count:
            seen[cat].add(base_form)
            result[cat].append(base_form)
            pbar.set_postfix(
                N=len(result["nouns"]),
                V=len(result["verbs"]),
                Adj=len(result["adjectives"]),
            )
    pbar.close()
    return result


def extract_korean(words: List[str], target_count: int = 1000) -> Dict[str, List[str]]:
    """處理韓文 (kr) - 使用 kiwipiepy"""
    from kiwipiepy import Kiwi
    kiwi = Kiwi()

    result = {"nouns": [], "verbs": [], "adjectives": []}
    seen: Dict[str, Set[str]] = {"nouns": set(), "verbs": set(), "adjectives": set()}

    pbar = tqdm(words, desc="Kiwi (KR)", unit="word")
    for word in pbar:
        if all(len(result[k]) >= target_count for k in result):
            break
        tokens = kiwi.tokenize(word)
        if len(tokens) == 0:
            continue
        token = tokens[0]
        tag = token.tag
        form = token.form

        if tag == "NNG":
            cat = "nouns"
            lemma = form
        elif tag == "VV":
            cat = "verbs"
            lemma = form + "다"
        elif tag == "VA":
            cat = "adjectives"
            lemma = form + "다"
        else:
            continue

        if lemma not in seen[cat] and len(result[cat]) < target_count:
            seen[cat].add(lemma)
            result[cat].append(lemma)
            pbar.set_postfix(
                N=len(result["nouns"]),
                V=len(result["verbs"]),
                Adj=len(result["adjectives"]),
            )
    pbar.close()
    return result


# ==========================================
# 3. 格式化並輸出 JSON (對應資料庫/前端結構)
# ==========================================
def save_as_json(lang: str, data: Dict[str, List[str]], output_dir: str = "output"):
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    out_path = Path(output_dir) / f"vocab_{lang}.json"

    structured = {
        "lang": lang,
        "nouns": [
            {"word": w, "pos": "noun", "rank": idx + 1, "status": "unseen"}
            for idx, w in enumerate(data["nouns"])
        ],
        "verbs": [
            {"word": w, "pos": "verb", "rank": idx + 1, "status": "unseen"}
            for idx, w in enumerate(data["verbs"])
        ],
        "adjectives": [
            {"word": w, "pos": "adjective", "rank": idx + 1, "status": "unseen"}
            for idx, w in enumerate(data["adjectives"])
        ],
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(structured, f, ensure_ascii=False, indent=2)

    print(
        f"[{lang.upper()}] 已輸出至 {out_path} | "
        f"N: {len(data['nouns'])}, V: {len(data['verbs'])}, Adj: {len(data['adjectives'])}\n"
    )


# ==========================================
# 4. 主程式入口
# ==========================================
if __name__ == "__main__":
    TARGET_COUNT = 3000  # 可自由調整，例如 3000

    configs = [
        ("fr", "data/fr_full.txt", lambda w, target_count=TARGET_COUNT: extract_spacy(w, "fr_core_news_sm", target_count)),
        ("it", "data/it_full.txt", lambda w, target_count=TARGET_COUNT: extract_spacy(w, "it_core_news_sm", target_count)),
        ("jp", "data/ja_full.txt", extract_japanese),
        ("kr", "data/ko_full.txt", extract_korean),
    ]

    for lang, filepath, processor in configs:
        if not Path(filepath).exists():
            print(f"[{lang.upper()}] 找不到檔案: {filepath}，跳過。")
            continue
        print(f"[{lang.upper()}] 正在處理 {filepath} (目標每類 {TARGET_COUNT} 字) ...")
        raw_words = load_frequency_list(filepath, max_lines=50000)
        extracted = processor(raw_words, target_count=TARGET_COUNT)
        save_as_json(lang, extracted)