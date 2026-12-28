# 運用手順

## 監視

| 対象 | 方法 |
| --- | --- |
| API・DB の生存 | `GET /api/v1/health`（認証不要、DB 接続を確認。失敗時 503） |
| ジョブ滞留・ワーカー停止・ディスク | `GET /api/v1/admin/health`（ADMIN）: 直近 24 時間の状態別件数、最古の待機ジョブの経過秒、lease 切れの実行中ジョブ数、最後の heartbeat 時刻、空き容量 |
| 容量 | `GET /api/v1/admin/storage` |
| 外部 AI 利用量 | `GET /api/v1/admin/usage`（見積 `estimated_cost` と実績 `actual_cost` を分けて記録） |
| ジョブ履歴・失敗 | `GET /api/v1/admin/jobs?status=FAILED` |

外部の監視ツールからの定期確認とアラート通知は未設定（導入先の仕組みに合わせて追加する）。

ログは標準出力。`メソッド ルート -> ステータス 所要時間 rid=…` の 1 行で、クエリ文字列・本文・文字起こし・プロンプト・認証情報は出さない。ジョブの失敗理由は `error_code` のみを保存する。

## ユーザー管理

- 最初の管理者: `python -m app.cli create-admin <login_id>`（既存 ID に対して実行するとパスワード再設定＋ADMIN 化）。
- 以降は管理画面、または `POST /api/v1/admin/users`。自由登録はない。
- パスワード変更・権限変更・無効化をすると、そのユーザーの他のセッションは失効する。

## 設定の優先順位

1. **環境変数が常に優先**: 秘密情報（`SESSION_SECRET`, `IMAGE_GENERATION_API_KEY`, DB 接続）、ハード上限（`MAX_UPLOAD_BYTES`, `MAX_DURATION_SECONDS`, `MAX_STORAGE_BYTES`, `MIN_FREE_DISK_BYTES`）、`AI_IMAGE_ENABLED`（マスタースイッチ）、プロバイダー選択、Whisper モデル。
2. **管理画面（`app_settings`）**: 抽出間隔、候補枚数、AI 画像の有効/無効、日次上限、月次予算、1 枚あたりの見積単価、通貨、同時実行数、用語リスト。
   - `AI_IMAGE_ENABLED=false` の環境では、管理画面から有効にできない。
   - `AI_IMAGE_DAILY_LIMIT` / `AI_MONTHLY_BUDGET_LIMIT` が環境変数で 1 以上なら、管理画面の値はそれ以下にしかならない。
   - 日次上限が 0 の間は、AI 画像生成の依頼はすべて拒否される。

価格はコードに持たない。見積単価は管理画面の `ai_image_unit_cost` に入力する。

## バックアップとリストア

対象は 2 つ。**両方を同じ時点で**取る（DB が参照するファイルが欠けないように、DB → ストレージの順で取り、復元は逆順）。

```bash
# バックアップ
docker compose exec -T db pg_dump -U studio -Fc studio > backup/studio-$(date +%F).dump
docker run --rm -v studyspace-content-studio_storage:/data:ro -v "$PWD/backup":/backup alpine \
  tar czf /backup/storage-$(date +%F).tgz -C /data projects

# リストア（空の環境へ）
docker compose up -d db
docker compose exec -T db pg_restore -U studio -d studio --clean --if-exists < backup/studio-YYYY-MM-DD.dump
docker run --rm -v studyspace-content-studio_storage:/data -v "$PWD/backup":/backup alpine \
  tar xzf /backup/storage-YYYY-MM-DD.tgz -C /data
docker compose up -d        # migrate が不足分のマイグレーションを適用
```

- `tmp/` はバックアップ不要。
- バックアップには生徒の映像・発言が含まれる。保存先はアプリ本体と同等以上にアクセス制限し、暗号化する。
- **削除した素材はバックアップに残る。** バックアップの保持期間 = 削除済み素材が残る最長期間になるので、運用方針として期間を決める（未決事項）。
- ローカルで確認済みなのは `pg_dump -Fc` → 別 DB へ `pg_restore` → 件数・マイグレーション版の一致と `alembic check` まで。ストレージボリュームの tar 手順と本番環境でのリストア演習は未実施。

## 一時データの回収

ワーカーが 10 分ごとに実行する（手動: `python -m app.cli maintenance`）。

- `tmp/{job_id}/`: 最終更新から `TMP_RETENTION_HOURS`（既定 24 時間）を過ぎ、かつ実行中ジョブのものでないディレクトリ
- `tmp/uploads/`: 同じ時間を過ぎたアップロード残骸
- 期限切れのエクスポート ZIP（作成から 24 時間、`EXPORT_TTL_HOURS`）
- 期限切れセッション、前日以前のログイン試行記録

**元動画・文字起こし・画像は自動削除しない。** 保管期限は運用方針の確定後に実装する。

## 障害時

| 症状 | 対応 |
| --- | --- |
| ジョブが `WAITING` のまま | ワーカーが動いているか確認（`/admin/health` の heartbeat）。再起動すれば続きから処理される |
| ジョブが `RUNNING` のまま進まない | ワーカー停止の可能性。lease（既定 60 秒）切れ後、次にワーカーがジョブを取るときに自動回収される |
| `FAILED (WORKER_LOST)` | 3 回連続でワーカーが落ちた。メモリ不足を疑い、ワーカーのメモリ上限・モデルサイズを見直してから再実行 |
| `FAILED (EXTERNAL_OUTCOME_UNKNOWN)` | 外部 API に届いたか不明。**プロバイダーの管理画面で課金・生成結果を確認してから**再実行する。利用量は `UNKNOWN` として上限に算入されたまま |
| 動画が `DELETE_FAILED` | ファイル削除の失敗（権限・ロック）。原因を除いてから、もう一度削除するかジョブを再実行 |
| 507 でアップロード不可 | 空き容量が `MIN_FREE_DISK_BYTES` を下回った。不要な動画を削除するか容量を増やす |
| ログインがロックされた | 15 分待つ。急ぐ場合は `login_attempts` の該当行を削除 |

ロックは攻撃者が他人のログイン ID を意図的にロックできる点に注意（少人数の内部利用を前提とした簡易な対策）。

## 依存関係の更新

- CI が PR ごとに `pip-audit` と `npm audit --omit=dev --audit-level=high` を実行する。
- 更新は `uv lock --upgrade-package <name>` / `npm update <name>` → テスト → PR。
- **faster-whisper を更新するときは実際に文字起こしを 1 本通すこと。** 2026-12 時点の最新版同士（faster-whisper と PyAV）でファイル読み込みが例外になる非互換があり、本アプリは自前で抽出した PCM を直接渡すことで回避している（[phase0.md](phase0.md)）。
