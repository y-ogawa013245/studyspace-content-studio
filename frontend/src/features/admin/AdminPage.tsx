import { useState } from 'react';
import { Tabs } from '../../components/Tabs';
import { HealthTab, JobsTab, StorageTab, UsageTab } from './AdminStatusTabs';
import { SettingsTab } from './SettingsTab';
import { UsersTab } from './UsersTab';

type AdminTab = 'users' | 'storage' | 'jobs' | 'health' | 'usage' | 'settings';

export function AdminPage() {
  const [tab, setTab] = useState<AdminTab>('users');
  return (
    <div className="stack">
      <div className="page-head">
        <h1>管理</h1>
      </div>
      <section className="card">
        <Tabs<AdminTab>
          label="管理メニュー"
          active={tab}
          onChange={setTab}
          tabs={[
            { id: 'users', label: 'ユーザー・権限' },
            { id: 'storage', label: '容量' },
            { id: 'jobs', label: 'ジョブ履歴' },
            { id: 'health', label: '稼働状況' },
            { id: 'usage', label: 'AI利用量' },
            { id: 'settings', label: '設定' },
          ]}
        />
        <div className="tab-panel" role="tabpanel">
          {tab === 'users' && <UsersTab />}
          {tab === 'storage' && <StorageTab />}
          {tab === 'jobs' && <JobsTab />}
          {tab === 'health' && <HealthTab />}
          {tab === 'usage' && <UsageTab />}
          {tab === 'settings' && <SettingsTab />}
        </div>
      </section>
    </div>
  );
}
