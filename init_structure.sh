#!/usr/bin/env bash
set -e

echo "正在建立 Language Bank 專案目錄結構..."

# 建立資料夾
mkdir -p .github/workflows
mkdir -p data
mkdir -p output
mkdir -p web

# 建立核心檔案（若已存在則不覆蓋內容）
touch build_vocab_lists.py
touch daily_generate.py
touch .github/workflows/daily_langbank.yml
touch web/index.html
touch README.md

# 建立 requirements.txt（若不存在）
if [ ! -f requirements.txt ]; then
cat << 'EOF' > requirements.txt
spacy
janome
kiwipiepy
tqdm
supabase
google-genai
EOF
fi

# 建立 .gitignore（避免把大型原始詞頻表或本地測試金鑰推上 GitHub）
if [ ! -f .gitignore ]; then
cat << 'EOF' > .gitignore
# Python
__pycache__/
*.py[cod]
.venv/
venv/
.env

# Raw frequency data & local outputs
data/*.txt
output/*.json

# OS
.DS_Store
Thumbs.db
EOF
fi

# 在空資料夾放 .gitkeep，確保 Git 會追蹤這些目錄
touch data/.gitkeep output/.gitkeep

echo ""
echo "建立完成！目前的專案結構："
if command -v tree &> /dev/null; then
    tree -a -I '.git|__pycache__|.venv'
else
    find . -maxdepth 4 -not -path '*/.git*' -not -path '*/__pycache__*' | sort
fi