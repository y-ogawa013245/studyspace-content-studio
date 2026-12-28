import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { adminApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { AdminSettings, RuntimeSettingsPatch } from '../../api/types';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { useToast } from '../../components/toastContext';
import { formatBytes } from '../../lib/format';

const ENV_LABELS: Record<string, string> = {
  ai_image_enabled: 'AI画像生成（環境側のマスタースイッチ）',
  image_generation_provider: '画像生成サービス',
  image_provider_available: '画像生成サービスの利用可否',
  image_generation_api_key_configured: '画像生成APIキー',
  ai_image_daily_limit: 'AI画像の1日あたり上限（ハード上限）',
  ai_monthly_budget_limit: 'AI月間予算（ハード上限）',
  transcription_provider: '音声認識エンジン',
  whisper_model: 'Whisperモデル',
  whisper_device: 'Whisper実行デバイス',
  worker_concurrency: 'ワーカー同時実行数',
  max_upload_bytes: 'アップロード上限',
  max_duration_seconds: '動画の最大長（秒）',
  tmp_retention_hours: '一時ファイルの保持時間（時間）',
};

function envValue(key: string, value: string | number | boolean | null): string {
  if (key.endsWith('_configured')) return value ? '設定済み' : '未設定';
  if (key.endsWith('_bytes') && typeof value === 'number') return formatBytes(value);
  if (typeof value === 'boolean') return value ? '有効' : '無効';
  if (value === null || value === '') return '未設定';
  if (key.endsWith('_limit') && value === 0) return '0（環境側の上限なし）';
  return String(value);
}

export function SettingsTab() {
  const settings = useQuery({ queryKey: keys.admin.settings, queryFn: adminApi.settings });
  if (settings.isLoading) return <Loading />;
  if (!settings.data) return <ErrorNotice error={settings.error} />;
  return <SettingsForm key={settings.dataUpdatedAt} settings={settings.data} />;
}

function SettingsForm({ settings }: { settings: AdminSettings }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const e = settings.effective;
  const env = settings.environment;
  const envAiEnabled = env.ai_image_enabled === true;

  const [form, setForm] = useState({
    frame_interval_seconds: String(e.frame_interval_seconds),
    max_frame_candidates: String(e.max_frame_candidates),
    ai_image_enabled: e.ai_image_enabled,
    ai_image_daily_limit: String(e.ai_image_daily_limit),
    ai_monthly_budget_limit: String(e.ai_monthly_budget_limit),
    ai_image_unit_cost: e.ai_image_unit_cost === null ? '' : String(e.ai_image_unit_cost),
    ai_currency: e.ai_currency,
    ai_max_concurrent_jobs: String(e.ai_max_concurrent_jobs),
    glossary: e.glossary.join('\n'),
    retention_days: e.retention_days === null ? '' : String(e.retention_days),
  });
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm({ ...form, [key]: value });

  const save = useMutation({
    mutationFn: (body: RuntimeSettingsPatch) => adminApi.patchSettings(body),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.admin.settings, saved);
      void queryClient.invalidateQueries({ queryKey: keys.admin.usage });
      void queryClient.invalidateQueries({ queryKey: ['images', 'preview'] });
      toast.success('設定を保存しました。');
    },
  });

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const glossary = [...new Set(form.glossary.split('\n').map((line) => line.trim()).filter(Boolean))];
    save.mutate({
      frame_interval_seconds: Number(form.frame_interval_seconds),
      max_frame_candidates: Number(form.max_frame_candidates),
      ai_image_enabled: form.ai_image_enabled,
      ai_image_daily_limit: Number(form.ai_image_daily_limit),
      ai_monthly_budget_limit: Number(form.ai_monthly_budget_limit),
      ai_image_unit_cost: form.ai_image_unit_cost.trim() === '' ? null : Number(form.ai_image_unit_cost),
      ai_currency: form.ai_currency.trim() || 'JPY',
      ai_max_concurrent_jobs: Number(form.ai_max_concurrent_jobs),
      glossary,
      retention_days: form.retention_days.trim() === '' ? null : Number(form.retention_days),
    });
  };

  return (
    <div className="stack">
      <form className="stack" onSubmit={onSubmit} data-testid="settings-form">
        <fieldset className="fieldset">
          <legend>静止画の自動抽出</legend>
          <div className="form-grid">
            <label className="field">
              <span>抽出間隔（秒）</span>
              <input type="number" min={1} max={3600} required value={form.frame_interval_seconds} onChange={(ev) => set('frame_interval_seconds', ev.target.value)} />
            </label>
            <label className="field">
              <span>動画1本あたりの候補上限（枚）</span>
              <input type="number" min={1} max={1000} required value={form.max_frame_candidates} onChange={(ev) => set('max_frame_candidates', ev.target.value)} />
            </label>
          </div>
        </fieldset>

        <fieldset className="fieldset">
          <legend>AI画像生成</legend>
          {!envAiEnabled && (
            <Notice kind="info">
              サーバーの環境設定（AI_IMAGE_ENABLED）で無効化されているため、ここでは有効にできません。外部APIの選定・費用・個人情報の取り扱いの承認後に、環境側で有効化してください。
            </Notice>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={form.ai_image_enabled}
              disabled={!envAiEnabled}
              onChange={(ev) => set('ai_image_enabled', ev.target.checked)}
              data-testid="setting-ai-enabled"
            />
            AI画像生成を有効にする
          </label>
          <div className="form-grid">
            <label className="field">
              <span>1日あたりの生成上限（枚）※0 = すべて拒否</span>
              <input type="number" min={0} step={1} required value={form.ai_image_daily_limit} onChange={(ev) => set('ai_image_daily_limit', ev.target.value)} data-testid="setting-ai-daily-limit" />
            </label>
            <label className="field">
              <span>月間予算</span>
              <input type="number" min={0} step="any" required value={form.ai_monthly_budget_limit} onChange={(ev) => set('ai_monthly_budget_limit', ev.target.value)} />
            </label>
            <label className="field">
              <span>1枚あたりの概算単価（空欄 = 概算不明）</span>
              <input type="number" min={0} step="any" value={form.ai_image_unit_cost} onChange={(ev) => set('ai_image_unit_cost', ev.target.value)} data-testid="setting-ai-unit-cost" />
            </label>
            <label className="field">
              <span>通貨</span>
              <input value={form.ai_currency} maxLength={10} onChange={(ev) => set('ai_currency', ev.target.value)} />
            </label>
            <label className="field">
              <span>画像生成ジョブの同時実行数</span>
              <input type="number" min={1} max={10} required value={form.ai_max_concurrent_jobs} onChange={(ev) => set('ai_max_concurrent_jobs', ev.target.value)} />
            </label>
          </div>
          <p className="muted small">
            環境側にハード上限がある項目は、ここで大きな値を保存しても環境側の値までに制限されます。価格は提供元の公式情報で確認して入力してください。
          </p>
        </fieldset>

        <fieldset className="fieldset">
          <legend>文字起こし・保管</legend>
          <label className="field">
            <span>用語リスト（1行に1語。大学名・教材名・試験名など、音声認識のヒントとして使われます）</span>
            <textarea rows={5} value={form.glossary} onChange={(ev) => set('glossary', ev.target.value)} placeholder={'共通テスト\n過去問'} />
            <span className="muted small">個人名など個人を特定できる語は登録しないでください（最大500語）。</span>
          </label>
          <label className="field">
            <span>保管期間の目安（日）※空欄 = 未設定。記録のみで、自動削除は行われません</span>
            <input type="number" min={1} value={form.retention_days} onChange={(ev) => set('retention_days', ev.target.value)} />
          </label>
        </fieldset>

        <ErrorNotice error={save.error} />
        <div>
          <button type="submit" className="btn btn-primary" disabled={save.isPending} data-testid="save-settings">
            {save.isPending ? '保存中…' : '設定を保存'}
          </button>
        </div>
      </form>

      <section>
        <h3>環境側の設定（読み取り専用）</h3>
        <p className="muted small">
          サーバーの環境変数で管理される値です。APIキーなどの秘密情報は画面に表示されず、設定済みかどうかだけを示します。
        </p>
        <dl className="meta-list" data-testid="environment-settings">
          {Object.entries(env).map(([key, value]) => (
            <div key={key}>
              <dt>{ENV_LABELS[key] ?? key}</dt>
              <dd>{envValue(key, value)}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
