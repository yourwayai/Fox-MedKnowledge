import React from 'react';
import { BookOpen, FileText, ShieldAlert, StickyNote } from 'lucide-react';
import { useI18n } from '../i18n/useI18n';

export type WorkspaceMode = 'markdown' | 'pdf';

interface TopBarProps {
  mode: WorkspaceMode;
  onModeChange: (mode: WorkspaceMode) => void;
  onOpenNotes: () => void;
}

/**
 * Slim application bar: product brand, the Markdown/PDF workspace switch and
 * the persistent educational-use disclaimer in the corner (never a modal).
 */
export const TopBar: React.FC<TopBarProps> = ({ mode, onModeChange, onOpenNotes }) => {
  const { t } = useI18n();

  const tabClass = (active: boolean) =>
    `flex items-center gap-1 h-7 px-2 rounded-md text-xs font-medium whitespace-nowrap transition-colors ${
      active
        ? 'bg-orange-50 text-fox-darkOrange dark:bg-orange-950/40 dark:text-fox-orange'
        : 'text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-100'
    }`;

  return (
    <header className="fox-topbar flex items-center gap-2 h-10 px-2 sm:px-3 border-b border-neutral-200 dark:border-neutral-800 bg-white dark:bg-[#141416] shrink-0 min-w-0">
      <div className="flex items-center gap-1.5 shrink-0 min-w-0">
        <img src="/fox.png" alt="" className="w-5 h-5 rounded" />
        <span className="text-sm font-semibold tracking-tight text-neutral-800 dark:text-neutral-100 whitespace-nowrap">
          Fox-MedKnowledge
        </span>
      </div>

      <nav aria-label={t('工作区模式')} className="flex items-center gap-1 shrink-0">
        <button
          type="button"
          aria-pressed={mode === 'markdown'}
          onClick={() => onModeChange('markdown')}
          className={tabClass(mode === 'markdown')}
        >
          <BookOpen className="w-3.5 h-3.5" />
          <span>{t('Markdown 伴读')}</span>
        </button>
        <button
          type="button"
          aria-pressed={mode === 'pdf'}
          onClick={() => onModeChange('pdf')}
          className={tabClass(mode === 'pdf')}
        >
          <FileText className="w-3.5 h-3.5" />
          <span>{t('PDF 文献库')}</span>
        </button>
      </nav>

      <button
        type="button"
        data-notes-open="true"
        onClick={onOpenNotes}
        title={t('学习笔记')}
        className="ml-1 flex items-center gap-1 h-7 px-2 rounded-md text-xs font-medium whitespace-nowrap text-neutral-600 hover:bg-neutral-100 hover:text-neutral-900 dark:text-neutral-300 dark:hover:bg-neutral-800 dark:hover:text-neutral-100 shrink-0"
      >
        <StickyNote className="w-3.5 h-3.5" />
        <span className="hidden sm:inline">{t('学习笔记')}</span>
      </button>

      <div
        className="ml-auto hidden md:flex items-center gap-1 min-w-0 text-[11px] leading-none text-neutral-500 dark:text-neutral-400"
        title={t('本工具仅用于学习与科研参考，不能替代临床诊断、处方或用药决策')}
      >
        <ShieldAlert className="w-3.5 h-3.5 shrink-0 text-amber-500" />
        <span className="truncate">{t('仅供学习参考 · 非临床决策依据')}</span>
      </div>
    </header>
  );
};
