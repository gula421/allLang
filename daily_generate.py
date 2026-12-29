import os
import json
import time
from datetime import date, timedelta
from supabase import create_client, Client
from google import genai
from google.genai import types

# 初始化 Supabase 與 Gemini
supabase: Client = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_SERVICE_KEY"]
)
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 語言配對表：FR↔IT, JP↔KR
PAIRED_LANG = {
    "fr": "it",
    "it": "fr",
    "jp": "kr",
    "kr": "jp",
}

# 模型優先順序清單（主模型忙碌時會自動切換下一個）
MODELS_TO_TRY = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]

# 避免觸及 RPM (Requests Per Minute) 限制的安全參數
REQUEST_INTERVAL_SEC = 6.0   # 每次成功請求後的固定間隔（每分鐘最多 10 次）
SWITCH_DELAY_SEC = 2.0       # 切換下一個模型前的短暫緩衝
MAX_ROUNDS = 3               # 所有模型都失敗時，最多重試幾輪
BASE_BACKOFF_SEC = 15.0      # 整輪失敗後的初始等待秒數（15s -> 30s -> 60s）


def fetch_unseen_words(lang: str, pos: str, limit: int = 3):
    """從資料庫抓取尚未存入的前 N 個高頻單字（本金新字）"""
    res = (
        supabase.table("langbank_words")
        .select("id, word, rank")
        .eq("lang", lang)
        .eq("pos", pos)
        .eq("status", "unseen")
        .order("rank")
        .limit(limit)
        .execute()
    )
    return res.data


def fetch_review_words(lang: str, pos: str, days_ago_list=(7, 30), limit: int = 1):
    """從資料庫抓取過去已存入的舊單字用來生「利息（複習句）」"""
    target_dates = [(date.today() - timedelta(days=d)).isoformat() for d in days_ago_list]

    # 1. 優先找剛好 7 天前或 30 天前存的字
    res = (
        supabase.table("langbank_words")
        .select("id, word, rank, saved_date, review_count")
        .eq("lang", lang)
        .eq("pos", pos)
        .eq("status", "saved")
        .in_("saved_date", target_dates)
        .order("review_count")
        .limit(limit)
        .execute()
    )
    if len(res.data) >= limit:
        return res.data

    # 2. 若當天剛好沒有 7/30 天前的字，改抓「至少 3 天前存過、且複習次數最少」的舊字
    cutoff = (date.today() - timedelta(days=3)).isoformat()
    res_fallback = (
        supabase.table("langbank_words")
        .select("id, word, rank, saved_date, review_count")
        .eq("lang", lang)
        .eq("pos", pos)
        .eq("status", "saved")
        .lte("saved_date", cutoff)
        .order("review_count")
        .order("saved_date")
        .limit(limit)
        .execute()
    )
    return res_fallback.data


def generate_paired_sentence(primary_lang: str, noun: str, verb: str, adj: str) -> dict:
    paired_lang = PAIRED_LANG[primary_lang]
    prompt = f"""
你是一位精通法文、義大利文、日文、韓文與繁體中文的語言學專家。
請根據我提供的 1 組目標語言 **{primary_lang}** 的三個詞：名詞「{noun}」、動詞「{verb}」、形容詞「{adj}」，
造一個自然、日常口語的簡單句子（約 6-12 個詞），並提供其姊妹語言 **{paired_lang}** 的對應自然翻譯。

【嚴格規則】
1. 若提供的三個詞搭配起來太奇怪，請優先保證句子自然，允許使用最基礎的介系詞、冠詞或代名詞。
2. 日文 (jp)：無論為主語言或對照語言，必須在 `reading` 欄位提供完整的平假名/片假名讀音。
3. 韓文 (kr)：無論為主語言或對照語言，句子中若有對應的漢字詞（Hanja），必須在 `hanja_notes` 陣列中列出 `word`, `hanja`, `meaning`。
4. 必須在 `cognate_tip` 用一句繁體中文點出這兩個語言在這句裡的相似處（同源詞、漢字詞或語序對應）。
5. 僅輸出合法的 JSON，不要包含任何額外說明文字。

【輸出 JSON 格式】
{{
  "primary_lang": "{primary_lang}",
  "primary": {{
    "sentence": "...",
    "reading": "...",
    "translation_zh": "..."
  }},
  "paired_lang": "{paired_lang}",
  "paired": {{
    "sentence": "...",
    "reading": "...",
    "hanja_notes": [
      {{"word": "...", "hanja": "...", "meaning": "..."}}
    ]
  }},
  "cognate_tip": "...",
  "grammar_note": "..."
}}
"""

    last_error = None

    for round_idx in range(1, MAX_ROUNDS + 1):
        for model_name in MODELS_TO_TRY:
            try:
                print(f"  -> 嘗試模型: {model_name} (第 {round_idx}/{MAX_ROUNDS} 輪)")
                response = ai_client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.4,
                    ),
                )
                return json.loads(response.text)

            except Exception as e:
                last_error = e
                err_msg = str(e)
                is_503 = "503" in err_msg or "UNAVAILABLE" in err_msg.upper() or "overloaded" in err_msg.lower()
                is_429 = "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg.upper()

                if is_503:
                    print(f"  [503] {model_name} 忙碌中，{SWITCH_DELAY_SEC}s 後切換下一個模型...")
                    time.sleep(SWITCH_DELAY_SEC)
                    continue
                elif is_429:
                    cooldown = 30.0
                    print(f"  [429] {model_name} 接近 RPM 上限，冷卻 {cooldown}s 後再試下一個模型...")
                    time.sleep(cooldown)
                    continue
                else:
                    print(f"  [ERR] {model_name} 發生錯誤: {err_msg}，切換下一個模型...")
                    time.sleep(SWITCH_DELAY_SEC)
                    continue

        if round_idx < MAX_ROUNDS:
            wait_sec = BASE_BACKOFF_SEC * (2 ** (round_idx - 1))
            print(f"  [WARN] 本輪所有模型皆失敗，等待 {wait_sec:.0f}s 後進行第 {round_idx + 1} 輪重試...")
            time.sleep(wait_sec)

    raise RuntimeError(f"已重試 {MAX_ROUNDS} 輪仍無法生成句子，最後錯誤: {last_error}")


def main():
    today_str = date.today().isoformat()

    for lang in ["fr", "it", "jp", "kr"]:
        # 1. 前 2 句：新字（本金）
        new_nouns = fetch_unseen_words(lang, "noun", 2)
        new_verbs = fetch_unseen_words(lang, "verb", 2)
        new_adjs = fetch_unseen_words(lang, "adjective", 2)

        if not (len(new_nouns) == len(new_verbs) == len(new_adjs) == 2):
            print(f"[{lang.upper()}] 剩餘未存新字不足 2 組，跳過。")
            continue

        # 2. 第 3 句：舊字（利息複習），若舊字不足則補第 3 組新字
        rev_n = fetch_review_words(lang, "noun", limit=1)
        rev_v = fetch_review_words(lang, "verb", limit=1)
        rev_a = fetch_review_words(lang, "adjective", limit=1)

        is_review_combo = bool(rev_n and rev_v and rev_a)
        if not is_review_combo:
            all_new_n = fetch_unseen_words(lang, "noun", 3)
            all_new_v = fetch_unseen_words(lang, "verb", 3)
            all_new_a = fetch_unseen_words(lang, "adjective", 3)
            if not (len(all_new_n) == len(all_new_v) == len(all_new_a) == 3):
                print(f"[{lang.upper()}] 舊字不足且新字不足 3 組，只生成 2 句新字。")
                pairs = [
                    (new_nouns[0], new_verbs[0], new_adjs[0], "principal"),
                    (new_nouns[1], new_verbs[1], new_adjs[1], "principal"),
                ]
            else:
                pairs = [
                    (all_new_n[0], all_new_v[0], all_new_a[0], "principal"),
                    (all_new_n[1], all_new_v[1], all_new_a[1], "principal"),
                    (all_new_n[2], all_new_v[2], all_new_a[2], "principal"),
                ]
        else:
            pairs = [
                (new_nouns[0], new_verbs[0], new_adjs[0], "principal"),
                (new_nouns[1], new_verbs[1], new_adjs[1], "principal"),
                (rev_n[0], rev_v[0], rev_a[0], "interest"),
            ]

        # 3. 逐句呼叫 LLM 並寫入資料庫
        for idx, (n, v, a, entry_type) in enumerate(pairs, start=1):
            label = "利息複習" if entry_type == "interest" else "本金新字"
            print(f"[{lang.upper()}] 正在生成第 {idx} 句 ({label}): {n['word']} + {v['word']} + {a['word']}")

            generated = generate_paired_sentence(lang, n["word"], v["word"], a["word"])

            # 寫入每日學習紀錄表
            supabase.table("langbank_daily_logs").insert({
                "log_date": today_str,
                "primary_lang": lang,
                "paired_lang": PAIRED_LANG[lang],
                "target_words": [n["word"], v["word"], a["word"]],
                "entry_type": entry_type,
                "content_json": generated,
                "is_completed": False,
            }).execute()

            # 更新單字狀態或複習次數
            word_ids = [n["id"], v["id"], a["id"]]
            if entry_type == "principal":
                supabase.table("langbank_words").update({
                    "status": "saved",
                    "saved_date": today_str,
                    "review_count": 0,
                }).in_("id", word_ids).execute()
            else:
                for w in (n, v, a):
                    supabase.table("langbank_words").update({
                        "review_count": (w.get("review_count") or 0) + 1
                    }).eq("id", w["id"]).execute()

            # 固定間隔，確保絕不超過 RPM 限制
            print(f"  [OK] 已寫入資料庫，休息 {REQUEST_INTERVAL_SEC}s 後繼續下一句...")
            time.sleep(REQUEST_INTERVAL_SEC)

    print(f"完成！{today_str} 的 4 語言雙語對照句子已入帳。")


if __name__ == "__main__":
    main()