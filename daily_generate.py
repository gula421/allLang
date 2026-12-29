import os
import json
import time
from datetime import date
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
    """從資料庫抓取尚未存入的前 N 個高頻單字"""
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


def generate_paired_sentence(primary_lang: str, noun: str, verb: str, adj: str) -> dict:
    paired_lang = PAIRED_LANG[primary_lang]
    prompt = f"""
你是一位精通法文、義大利文、日文、韓文與繁體中文的語言學專家。
請用目標語言 **{primary_lang}** 的三個詞：名詞「{noun}」、動詞「{verb}」、形容詞「{adj}」，
造一個自然、日常口語的簡單句子，並提供對應的 **{paired_lang}** 翻譯。

規則：
1. 若是日文（無論為主語言或對照語言），必須在 `reading` 欄位提供完整的平假名/片假名讀音。
2. 若是韓文（無論為主語言或對照語言），若有漢字詞，請在 `hanja_notes` 陣列中列出 `word`, `hanja`, `meaning`。
3. 在 `cognate_tip` 用繁體中文簡短點出這兩個語言在此句中的相似處（同源詞、漢字詞或語序）。
4. 嚴格以 JSON 格式回傳。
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
                    # 其他錯誤（例如 JSON 解析失敗或暫時性網路問題）也切換下一個模型試試
                    print(f"  [ERR] {model_name} 發生錯誤: {err_msg}，切換下一個模型...")
                    time.sleep(SWITCH_DELAY_SEC)
                    continue

        # 如果這一輪的所有模型都失敗了，等一段時間再重試下一輪
        if round_idx < MAX_ROUNDS:
            wait_sec = BASE_BACKOFF_SEC * (2 ** (round_idx - 1))
            print(f"  [WARN] 本輪所有模型皆失敗，等待 {wait_sec:.0f}s 後進行第 {round_idx + 1} 輪重試...")
            time.sleep(wait_sec)

    raise RuntimeError(f"已重試 {MAX_ROUNDS} 輪仍無法生成句子，最後錯誤: {last_error}")


def main():
    today_str = date.today().isoformat()

    for lang in ["fr", "it", "jp", "kr"]:
        nouns = fetch_unseen_words(lang, "noun", 3)
        verbs = fetch_unseen_words(lang, "verb", 3)
        adjs = fetch_unseen_words(lang, "adjective", 3)

        if not (len(nouns) == len(verbs) == len(adjs) == 3):
            print(f"[{lang.upper()}] 剩餘未存單字不足 3 組，跳過。")
            continue

        for i in range(3):
            n, v, a = nouns[i], verbs[i], adjs[i]
            print(f"[{lang.upper()}] 正在生成第 {i+1} 句: {n['word']} + {v['word']} + {a['word']}")

            generated = generate_paired_sentence(lang, n["word"], v["word"], a["word"])

            # 1. 寫入每日學習紀錄表
            supabase.table("langbank_daily_logs").insert({
                "log_date": today_str,
                "primary_lang": lang,
                "paired_lang": PAIRED_LANG[lang],
                "target_words": [n["word"], v["word"], a["word"]],
                "content_json": generated,
                "is_completed": False,
            }).execute()

            # 2. 將三個單字標記為已存入 (saved)
            word_ids = [n["id"], v["id"], a["id"]]
            supabase.table("langbank_words").update({
                "status": "saved",
                "saved_date": today_str
            }).in_("id", word_ids).execute()

            # 3. 固定間隔，確保絕不超過 RPM 限制
            print(f"  [OK] 已寫入資料庫，休息 {REQUEST_INTERVAL_SEC}s 後繼續下一句...")
            time.sleep(REQUEST_INTERVAL_SEC)

    print(f"完成！{today_str} 的 4 語言共 12 個雙語對照句子已入帳。")


if __name__ == "__main__":
    main()