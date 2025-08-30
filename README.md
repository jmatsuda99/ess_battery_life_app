# ESS Battery Life Estimator (Streamlit)

ブラウザで動く簡易アプリです。ローカルに Python を入れずに使う代表的な方法を2つ記載します。

---

## 1) Streamlit Community Cloud（GitHub 連携・無料枠）

1. このフォルダの **app.py** と **requirements.txt** を GitHub リポジトリに置く（ルート直下でOK）。
2. https://share.streamlit.io に GitHub 連携でログイン。
3. 「New app」→ リポジトリ/ブランチを選択 → **Main file path: `app.py`** を指定 → Deploy。
4. 数十秒で URL が払い出され、その URL をブラウザから利用できます。

> 企業アカウントや社内制約がある場合は、**Streamlit for Teams** などの有料・閉域向けオプションをご検討ください。

---

## 2) Hugging Face Spaces（無料枠）

1. https://huggingface.co/spaces で「Create New Space」→ **SDK: Streamlit** を選択。
2. 生成されたリポジトリで `app.py` と `requirements.txt` をアップロード（もしくはGitでpush）。
3. 数十秒でビルド→公開され、ブラウザだけでアクセス可能になります。

---

## 3) Docker（Cloud Run / Render / Fly.io など）

ローカルに Docker がない場合でも、CI/CD でクラウド側ビルド → 実行が可能です（例：Google Cloud Run）。
このリポジトリには `Dockerfile` が入っています。

### Cloud Run（例）
- GCPのプロジェクトを用意し、Artifact Registry を有効化。
- リポジトリのルートでビルド＆デプロイ（Cloud Build or GitHub Actions を使用）。
- 起動コマンドは Dockerfile に記載済み（port 8501）。
- 任意の URL が払い出され、ブラウザでアクセス可能。

### Render / Fly.io / Railway
- 新規 Web Service でリポジトリを指定。
- Build Command: `pip install -r requirements.txt`
- Start Command: `streamlit run app.py --server.port=${PORT} --server.address=0.0.0.0`
- PORT 環境変数を使う設定にしておけば自動で公開できます。

---

## リポジトリ構成（最小）

```
app.py
requirements.txt
Dockerfile      # （コンテナで動かす場合に使用）
```

## 注意
- 無料枠はスリープ・ビルド制限があります。安定稼働や社内公開にはクラウドの有料プランや社内インフラ（Kubernetes 等）の利用をご検討ください。
- 係数はプレースホルダです。運用前にセルベンダの耐久データでチューニングしてください。
