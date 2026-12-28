import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { imageApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Preset, Video } from '../../api/types';
import { ErrorNotice, Loading, Notice } from '../../components/Feedback';
import { ConfirmDialog } from '../../components/Modal';
import { useToast } from '../../components/toastContext';
import { formatCost } from '../../lib/format';
import { AI_DISABLED_REASONS, AI_NOT_A_PHOTO_NOTE, CONSENT_LABELS, PRESET_LABELS, PRESETS } from '../../lib/labels';

interface AiGeneratePanelProps {
  video: Video;
  /** Controlled by the page so that text picked in the transcript can be brought in. */
  prompt: string;
  onPromptChange: (value: string) => void;
}

const NO_CONFIRMATIONS = { external: false, cost: false, personal: false };

export function AiGeneratePanel({ video, prompt, onPromptChange }: AiGeneratePanelProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [preset, setPreset] = useState<Preset>('wide_16_9');
  const [count, setCount] = useState(1);
  const [confirming, setConfirming] = useState(false);
  const [checks, setChecks] = useState(NO_CONFIRMATIONS);

  const preview = useQuery({
    queryKey: keys.preview(video.id, count),
    queryFn: () => imageApi.preview(video.id, count),
    staleTime: 0,
  });

  const generate = useMutation({
    mutationFn: () =>
      imageApi.generate(video.id, {
        prompt: prompt.trim(),
        preset,
        count,
        confirm_external_send: checks.external,
        confirm_cost: checks.cost,
        confirm_no_personal_info: checks.personal,
      }),
    onSuccess: () => {
      toast.success('AI画像生成を受け付けました。完了すると画像ギャラリーに追加されます。');
      setConfirming(false);
      setChecks(NO_CONFIRMATIONS);
      void queryClient.invalidateQueries({ queryKey: keys.jobs(video.id) });
      void queryClient.invalidateQueries({ queryKey: ['images', 'preview', video.id] });
    },
  });

  if (preview.isLoading) return <Loading />;
  if (preview.error || !preview.data) return <ErrorNotice error={preview.error} />;
  const p = preview.data;

  if (!p.enabled) {
    return (
      <Notice kind="info" testId="ai-disabled">
        <p>
          <strong>AI画像生成は現在利用できません。</strong>
        </p>
        <p>{AI_DISABLED_REASONS[p.disabled_reason ?? ''] ?? `理由: ${p.disabled_reason ?? '不明'}`}</p>
        <p className="small">動画の再生、文字起こし、静止画の抽出、ダウンロードなど他の機能はそのまま利用できます。</p>
      </Notice>
    );
  }

  const maxCount = Math.max(1, Math.min(10, p.max_per_request));
  const remainingToday = Math.max(0, p.daily_limit - p.images_today);
  const remainingBudget = Math.max(0, p.monthly_budget - p.cost_this_month);
  const consentBlocked = p.sends_data_externally && p.external_ai_consent !== 'GRANTED';
  const overDaily = count > remainingToday;
  const overBudget = (p.estimated_cost ?? 0) > 0 && (p.estimated_cost ?? 0) > remainingBudget;
  const canOpen = video.can_edit && prompt.trim().length > 0 && !consentBlocked && !overDaily && !overBudget;
  const allChecked = checks.external && checks.cost && checks.personal;

  return (
    <div className="stack" data-testid="ai-panel">
      <Notice kind="warn">
        {AI_NOT_A_PHOTO_NOTE}
        生成した画像には「AI生成」の表示が付き、動画由来の静止画とは区別して管理されます。実在の出演者を再現する画像は作成しないでください。
      </Notice>

      <dl className="meta-list small">
        <div>
          <dt>生成サービス</dt>
          <dd>
            {p.provider ?? '—'}
            {p.model ? `（${p.model}）` : ''}
          </dd>
        </div>
        <div>
          <dt>外部送信</dt>
          <dd>{p.sends_data_externally ? 'あり（指示文を外部AIサービスへ送信します）' : 'なし（サーバー内で処理されます）'}</dd>
        </div>
        <div>
          <dt>この動画の外部AI処理の許可</dt>
          <dd>{CONSENT_LABELS[p.external_ai_consent]}</dd>
        </div>
        <div>
          <dt>本日の残り枚数</dt>
          <dd>
            {remainingToday} 枚（上限 {p.daily_limit} 枚・本日 {p.images_today} 枚使用）
          </dd>
        </div>
        <div>
          <dt>今月の利用額</dt>
          <dd>
            {formatCost(p.cost_this_month, p.currency)} / 予算 {formatCost(p.monthly_budget, p.currency)}
          </dd>
        </div>
      </dl>

      {consentBlocked && (
        <Notice kind="error">
          この生成サービスは外部へデータを送信しますが、この動画の「外部AI処理」の許可が「{CONSENT_LABELS[p.external_ai_consent]}
          」のため実行できません。許可を確認できた場合は「動画情報・共有」タブで記録を更新してください。
        </Notice>
      )}
      {overDaily && <Notice kind="warn">本日の残り枚数（{remainingToday} 枚）を超えるため、この枚数では実行できません。</Notice>}
      {overBudget && <Notice kind="warn">概算費用が今月の残り予算を超えるため実行できません。</Notice>}
      {!video.can_edit && <Notice>この動画は閲覧のみ許可されているため、画像生成は実行できません。</Notice>}

      <label className="field">
        <span>画像の指示文（記事テーマやイメージを、個人が特定されない表現で記入）</span>
        <textarea
          value={prompt}
          onChange={(event) => onPromptChange(event.target.value)}
          maxLength={2000}
          rows={5}
          placeholder="例: 机に参考書とノートを広げ、朝の光の中で英単語を覚える高校生のイラスト"
          data-testid="ai-prompt"
        />
        <span className="muted small">
          {prompt.length} / 2000 文字。文字起こしから取り込んだ文章には氏名・学校名・成績などが含まれる場合があります。必ず読み直し、匿名化してください。
        </span>
      </label>
      <div className="form-row">
        <label className="field">
          <span>用途・サイズ</span>
          <select value={preset} onChange={(event) => setPreset(event.target.value as Preset)} data-testid="ai-preset">
            {PRESETS.map((value) => {
              const size = p.presets[value];
              return (
                <option key={value} value={value}>
                  {PRESET_LABELS[value]}
                  {size ? `（${size[0]}×${size[1]}）` : ''}
                </option>
              );
            })}
          </select>
        </label>
        <label className="field">
          <span>枚数（1回あたり最大 {maxCount} 枚）</span>
          <input
            type="number"
            min={1}
            max={maxCount}
            value={count}
            onChange={(event) => {
              const value = Math.round(Number(event.target.value));
              setCount(Number.isFinite(value) ? Math.min(maxCount, Math.max(1, value)) : 1);
            }}
            data-testid="ai-count"
          />
        </label>
        <div className="field">
          <span>概算費用</span>
          <strong>{formatCost(p.estimated_cost, p.currency)}</strong>
        </div>
      </div>

      <div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canOpen}
          onClick={() => {
            setChecks(NO_CONFIRMATIONS);
            generate.reset();
            setConfirming(true);
          }}
          data-testid="ai-open-confirm"
        >
          内容を確認して生成へ進む
        </button>
      </div>

      {confirming && (
        <ConfirmDialog
          title="AI画像生成の確認"
          confirmLabel={`${count} 枚を生成する`}
          busy={generate.isPending}
          confirmDisabled={!allChecked}
          onConfirm={() => generate.mutate()}
          onCancel={() => setConfirming(false)}
        >
          <dl className="meta-list" data-testid="ai-confirm-summary">
            <div>
              <dt>生成枚数</dt>
              <dd>
                {count} 枚（{PRESET_LABELS[preset]}）
              </dd>
            </div>
            <div>
              <dt>外部送信</dt>
              <dd>
                {p.sends_data_externally
                  ? `あり：指示文を外部AIサービス（${p.provider ?? '—'}）へ送信します`
                  : 'なし：外部サービスへは送信されません'}
              </dd>
            </div>
            <div>
              <dt>概算費用</dt>
              <dd>{formatCost(p.estimated_cost, p.currency)}</dd>
            </div>
            <div>
              <dt>実行後の残り</dt>
              <dd>
                本日あと {Math.max(0, remainingToday - count)} 枚／今月の残り予算{' '}
                {formatCost(Math.max(0, remainingBudget - (p.estimated_cost ?? 0)), p.currency)}
              </dd>
            </div>
          </dl>
          <div className="field">
            <span>送信する指示文</span>
            <p className="prompt-preview prewrap">{prompt.trim()}</p>
          </div>
          <Notice kind="warn">{p.cancel_note}</Notice>
          <label className="check">
            <input
              type="checkbox"
              checked={checks.external}
              onChange={(event) => setChecks({ ...checks, external: event.target.checked })}
              data-testid="confirm-external"
            />
            {p.sends_data_externally
              ? '上記の指示文が外部AIサービスへ送信されることを確認した'
              : '外部送信の有無（上記）を確認した'}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={checks.cost}
              onChange={(event) => setChecks({ ...checks, cost: event.target.checked })}
              data-testid="confirm-cost"
            />
            生成枚数と概算費用（{formatCost(p.estimated_cost, p.currency)}）を確認した
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={checks.personal}
              onChange={(event) => setChecks({ ...checks, personal: event.target.checked })}
              data-testid="confirm-personal"
            />
            指示文に氏名・学校名・成績などの個人情報を含めていない
          </label>
          <ErrorNotice error={generate.error} />
        </ConfirmDialog>
      )}
    </div>
  );
}
