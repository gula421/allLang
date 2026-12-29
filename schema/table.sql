-- 1. 單字庫資料表 (前綴: langbank_)
CREATE TABLE IF NOT EXISTS langbank_words (
    id BIGSERIAL PRIMARY KEY,
    lang TEXT NOT NULL CHECK (lang IN ('fr', 'it', 'jp', 'kr')),
    word TEXT NOT NULL,
    pos TEXT NOT NULL CHECK (pos IN ('noun', 'verb', 'adjective')),
    rank INT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unseen' CHECK (status IN ('unseen', 'saved', 'mastered')),
    saved_date DATE,
    review_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (lang, pos, word)
);

-- 建立加速抽字的索引
CREATE INDEX IF NOT EXISTS idx_langbank_words_lookup
    ON langbank_words (lang, pos, status, rank);

CREATE INDEX IF NOT EXISTS idx_langbank_words_review
    ON langbank_words (lang, pos, status, saved_date, review_count);


-- 2. 每日雙語對照句子紀錄表 (前綴: langbank_)
CREATE TABLE IF NOT EXISTS langbank_daily_logs (
    id BIGSERIAL PRIMARY KEY,
    log_date DATE NOT NULL,
    primary_lang TEXT NOT NULL CHECK (primary_lang IN ('fr', 'it', 'jp', 'kr')),
    paired_lang TEXT NOT NULL CHECK (paired_lang IN ('fr', 'it', 'jp', 'kr')),
    target_words JSONB NOT NULL,
    entry_type TEXT NOT NULL DEFAULT 'principal' CHECK (entry_type IN ('principal', 'interest')),
    content_json JSONB NOT NULL,
    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 建立加速日期查詢的索引
CREATE INDEX IF NOT EXISTS idx_langbank_logs_date
    ON langbank_daily_logs (log_date DESC, primary_lang);


-- 3. Row-Level Security (RLS) 設定
ALTER TABLE langbank_words ENABLE ROW LEVEL SECURITY;
ALTER TABLE langbank_daily_logs ENABLE ROW LEVEL SECURITY;

-- 允許前端 (anon) 讀取兩張表的資料
CREATE POLICY "Allow anon read langbank_words"
    ON langbank_words FOR SELECT
    USING (true);

CREATE POLICY "Allow anon read langbank_daily_logs"
    ON langbank_daily_logs FOR SELECT
    USING (true);

-- 允許前端 (anon) 將今日卡片標記為已完成 (is_completed)
CREATE POLICY "Allow anon update langbank_daily_logs"
    ON langbank_daily_logs FOR UPDATE
    USING (true)
    WITH CHECK (true);