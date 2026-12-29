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

        # 2. 第 3 句：舊字（利息複習），若舊字不足則補新字
        rev_n = fetch_review_words(lang, "noun", limit=1)
        rev_v = fetch_review_words(lang, "verb", limit=1)
        rev_a = fetch_review_words(lang, "adjective", limit=1)

        is_review_combo = bool(rev_n and rev_v and rev_a)
        if not is_review_combo:
            # 初期還沒累積足夠舊字時，改從未存新字裡取第 3 組
            all_new_n = fetch_unseen_words(lang, "noun", 3)
            all_new_v = fetch_unseen_words(lang, "verb", 3)
            all_new_a = fetch_unseen_words(lang, "adjective", 3)
            if not (len(all_new_n) == len(all_new_v) == len(all_new_a) == 3):
                print(f"[{lang.upper()}] 舊字不足且新字不足 3 組，跳過第 3 句。")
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