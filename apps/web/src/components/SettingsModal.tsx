import React, { useCallback, useEffect, useState } from 'react';
import {
  X,
  AlertCircle,
  Loader2,
  KeyRound,
  Sparkles,
  Plus,
  Trash2,
  Sun,
  Moon,
  Monitor,
  Eye,
  EyeOff,
  ShieldCheck,
  Edit3,
  Languages,
  CheckSquare,
  Wand2,
  Cpu,
  Code2,
  Lightbulb,
  FileText,
  RotateCcw,
  Sliders,
  RefreshCw,
  Quote,
} from 'lucide-react';
import { useAppStore } from '../store/useAppStore';
import { t } from '../i18n';
import { useI18n } from '../i18n/useI18n';
import { PromptAction } from '../types';
import { AIService } from '../services/aiService';
import {
  createProvider,
  deleteProvider,
  listProviders,
  rebuildEmbeddings,
  testProvider,
  updateProvider,
} from '../services/api/client';
import { describeApiError } from '../services/api/errors';
import type {
  ProviderConfigInfo,
  ProviderConfigUpdateInput,
  ProviderTestResult,
} from '../services/api/types';

const AVAILABLE_ACTION_ICONS = [
  { name: 'Sparkles', label: '火花' },
  { name: 'Lightbulb', label: '类比' },
  { name: 'Cpu', label: '推导' },
  { name: 'Code2', label: '代码' },
  { name: 'Languages', label: '翻译' },
  { name: 'CheckSquare', label: '要点' },
  { name: 'Wand2', label: '润色' },
  { name: 'FileText', label: '文档' },
  { name: 'Quote', label: '引用' },
];

const QUICK_ACTION_PRESETS = [
  {
    label: '翻译',
    icon: 'Languages',
    prompt: '请将选中的内容翻译为地道流畅的中文，并对关键技术词汇给出注释与上下文说明。',
  },
  {
    label: '要点',
    icon: 'CheckSquare',
    prompt: '请精炼提炼选中内容的核心要点，以清晰的 3~5 条要点列表呈现其关键论据与结论。',
  },
  {
    label: '润色',
    icon: 'Wand2',
    prompt: '请对选中的段落进行文字润色与表达优化，提升专业性与可读性，并说明改进理由。',
  },
];

function renderActionIcon(iconName?: string, className = 'w-4 h-4') {
  switch (iconName) {
    case 'Lightbulb':
      return <Lightbulb className={`${className} text-amber-500`} />;
    case 'Cpu':
      return <Cpu className={`${className} text-cyan-500`} />;
    case 'Code2':
      return <Code2 className={`${className} text-emerald-500`} />;
    case 'Languages':
      return <Languages className={`${className} text-blue-500`} />;
    case 'FileText':
      return <FileText className={`${className} text-indigo-500`} />;
    case 'CheckSquare':
      return <CheckSquare className={`${className} text-teal-500`} />;
    case 'Wand2':
      return <Wand2 className={`${className} text-fuchsia-500`} />;
    case 'Quote':
      return <Quote className={`${className} text-fox-orange`} />;
    default:
      return <Sparkles className={`${className} text-fox-orange`} />;
  }
}

interface ProviderFormState {
  id: string | null;
  display_name: string;
  base_url: string;
  model_name: string;
  api_key: string;
  has_saved_key: boolean;
  clear_api_key: boolean;
  capabilities: { chat: boolean; embedding: boolean };
  embedding_dimension: string;
  is_default: boolean;
  is_default_embedding: boolean;
}

function blankProviderForm(): ProviderFormState {
  return {
    id: null,
    display_name: '',
    base_url: 'https://api.deepseek.com/v1',
    model_name: 'deepseek-chat',
    api_key: '',
    has_saved_key: false,
    clear_api_key: false,
    capabilities: { chat: true, embedding: false },
    embedding_dimension: '',
    is_default: false,
    is_default_embedding: false,
  };
}

const INPUT_CLASS =
  'w-full px-3 py-1.5 bg-neutral-50 dark:bg-neutral-800/50 border border-neutral-200 dark:border-neutral-700 rounded-lg text-xs focus:outline-none focus:border-fox-orange';
const LABEL_CLASS = 'block text-[11px] font-medium text-neutral-600 dark:text-neutral-400 mb-1';
const SMALL_BTN =
  'rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-[11px] font-medium text-neutral-700 dark:text-neutral-200 hover:border-fox-orange hover:text-fox-darkOrange disabled:opacity-50';

export const SettingsModal: React.FC = () => {
  const { language } = useI18n();
  const isSettingsOpen = useAppStore((s) => s.isSettingsOpen);
  const setIsSettingsOpen = useAppStore((s) => s.setIsSettingsOpen);
  const activeTab = useAppStore((s) => s.settingsTab);
  const setActiveTab = useAppStore((s) => s.setSettingsTab);
  const syncBackendProviders = useAppStore((s) => s.syncBackendProviders);
  const reduceMotion = useAppStore((s) => s.reduceMotion);
  const setReduceMotion = useAppStore((s) => s.setReduceMotion);
  const theme = useAppStore((s) => s.theme);
  const setTheme = useAppStore((s) => s.setTheme);
  const setLanguage = useAppStore((s) => s.setLanguage);
  const trustedImageDomains = useAppStore((s) => s.trustedImageDomains);
  const untrustImageDomain = useAppStore((s) => s.untrustImageDomain);
  const clearTrustedImageDomains = useAppStore((s) => s.clearTrustedImageDomains);
  const promptActions = useAppStore((s) => s.promptActions);
  const addPromptAction = useAppStore((s) => s.addPromptAction);
  const updatePromptAction = useAppStore((s) => s.updatePromptAction);
  const deletePromptAction = useAppStore((s) => s.deletePromptAction);
  const resetPromptActions = useAppStore((s) => s.resetPromptActions);

  // ── Backend provider configuration ──
  const [providers, setProviders] = useState<ProviderConfigInfo[]>([]);
  const [providersLoading, setProvidersLoading] = useState(false);
  const [providerError, setProviderError] = useState<string | null>(null);
  const [providerNotice, setProviderNotice] = useState<string | null>(null);
  const [form, setForm] = useState<ProviderFormState>(() => blankProviderForm());
  const [formError, setFormError] = useState<string | null>(null);
  const [showApiKey, setShowApiKey] = useState(false);
  const [savingProvider, setSavingProvider] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult | undefined>>({});
  const [rebuilding, setRebuilding] = useState(false);

  const refreshProviders = useCallback(async () => {
    try {
      const list = await listProviders();
      setProviders(list);
      syncBackendProviders(list);
    } catch (error) {
      setProviderError(describeApiError(error, t));
    }
  }, [syncBackendProviders]);

  const loadProviders = useCallback(async () => {
    setProvidersLoading(true);
    setProviderError(null);
    try {
      const list = await listProviders();
      setProviders(list);
      syncBackendProviders(list);
    } catch (error) {
      setProviderError(describeApiError(error, t));
    } finally {
      setProvidersLoading(false);
    }
  }, [syncBackendProviders]);

  // ── Prompt action form state ──
  const [isActionFormOpen, setIsActionFormOpen] = useState(false);
  const [editingActionId, setEditingActionId] = useState<string | null>(null);
  const [actionLabel, setActionLabel] = useState('');
  const [actionPrompt, setActionPrompt] = useState('');
  const [actionIcon, setActionIcon] = useState('Sparkles');

  useEffect(() => {
    if (!isSettingsOpen) return;
    setProviderNotice(null);
    setFormError(null);
    setTestResults({});
    setIsActionFormOpen(false);
    setEditingActionId(null);
    void loadProviders();
  }, [isSettingsOpen, loadProviders]);

  const handleEditProvider = (provider: ProviderConfigInfo) => {
    setFormError(null);
    setProviderNotice(null);
    setShowApiKey(false);
    setForm({
      id: provider.id,
      display_name: provider.display_name,
      base_url: provider.base_url || '',
      model_name: provider.model_name,
      api_key: '',
      has_saved_key: provider.has_api_key,
      clear_api_key: false,
      capabilities: {
        chat: provider.capabilities.includes('chat'),
        embedding: provider.capabilities.includes('embedding'),
      },
      embedding_dimension: provider.embedding_dimension ? String(provider.embedding_dimension) : '',
      is_default: provider.is_default,
      is_default_embedding: provider.is_default_embedding,
    });
  };

  const handleSaveProvider = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormError(null);
    setProviderNotice(null);

    const urlCheck = AIService.validateBaseUrl(form.base_url);
    if (!urlCheck.valid) {
      setFormError(urlCheck.message || t('Base URL 格式无效'));
      return;
    }
    if (!form.display_name.trim() || !form.model_name.trim()) {
      setFormError(t('请填写完整的配置名称与模型名称'));
      return;
    }
    if (!form.capabilities.chat && !form.capabilities.embedding) {
      setFormError(t('请至少选择一种能力（对话或向量）'));
      return;
    }
    const dimensionText = form.embedding_dimension.trim();
    const dimension = dimensionText ? Number(dimensionText) : null;
    if (dimension !== null && (!Number.isInteger(dimension) || dimension <= 0)) {
      setFormError(t('向量维度必须为正整数'));
      return;
    }

    const capabilities: string[] = [];
    if (form.capabilities.chat) capabilities.push('chat');
    if (form.capabilities.embedding) capabilities.push('embedding');

    setSavingProvider(true);
    try {
      if (form.id) {
        const update: ProviderConfigUpdateInput = {
          display_name: form.display_name.trim(),
          base_url: form.base_url.trim(),
          model_name: form.model_name.trim(),
          capabilities,
          is_default: form.capabilities.chat ? form.is_default : false,
          is_default_embedding: form.capabilities.embedding ? form.is_default_embedding : false,
          ...(form.clear_api_key
            ? { clear_api_key: true }
            : form.api_key.trim()
              ? { api_key: form.api_key.trim() }
              : {}),
          ...(form.capabilities.embedding && dimension !== null
            ? { embedding_dimension: dimension }
            : {}),
        };
        await updateProvider(form.id, update);
        setProviderNotice(t('配置已更新'));
      } else {
        await createProvider({
          provider: 'openai-compatible',
          display_name: form.display_name.trim(),
          base_url: form.base_url.trim(),
          model_name: form.model_name.trim(),
          api_key: form.api_key.trim() || null,
          capabilities,
          embedding_dimension: form.capabilities.embedding ? dimension : null,
          is_default: form.capabilities.chat ? form.is_default : false,
          is_default_embedding: form.capabilities.embedding ? form.is_default_embedding : false,
        });
        setProviderNotice(t('配置已保存'));
      }
      await refreshProviders();
      setForm(blankProviderForm());
      setShowApiKey(false);
    } catch (error) {
      setFormError(describeApiError(error, t));
    } finally {
      setSavingProvider(false);
    }
  };

  const handleDeleteProvider = async (providerId: string) => {
    setProviderError(null);
    setProviderNotice(null);
    try {
      await deleteProvider(providerId);
      if (form.id === providerId) setForm(blankProviderForm());
      await refreshProviders();
      setProviderNotice(t('配置已删除'));
    } catch (error) {
      setProviderError(describeApiError(error, t));
    }
  };

  const handleTestProvider = async (providerId: string) => {
    setTestingId(providerId);
    setTestResults((prev) => ({ ...prev, [providerId]: undefined }));
    try {
      const result = await testProvider(providerId);
      setTestResults((prev) => ({ ...prev, [providerId]: result }));
    } catch (error) {
      setTestResults((prev) => ({
        ...prev,
        [providerId]: {
          ok: false,
          message: describeApiError(error, t),
          error_code: 'request_failed',
          latency_ms: 0,
          model: null,
        },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const handleSetDefault = async (provider: ProviderConfigInfo, kind: 'chat' | 'embedding') => {
    setProviderError(null);
    setProviderNotice(null);
    try {
      await updateProvider(
        provider.id,
        kind === 'chat' ? { is_default: true } : { is_default_embedding: true }
      );
      await refreshProviders();
    } catch (error) {
      setProviderError(describeApiError(error, t));
    }
  };

  const handleRebuildEmbeddings = async () => {
    setProviderError(null);
    setProviderNotice(null);
    setRebuilding(true);
    try {
      const result = await rebuildEmbeddings();
      setProviderNotice(t('已为 {count} 篇文档提交重建索引任务', { count: result.documents }));
    } catch (error) {
      setProviderError(describeApiError(error, t));
    } finally {
      setRebuilding(false);
    }
  };

  const handleOpenAddAction = () => {
    setEditingActionId(null);
    setActionLabel('');
    setActionPrompt('');
    setActionIcon('Sparkles');
    setIsActionFormOpen(true);
  };

  const handleEditAction = (action: PromptAction) => {
    setEditingActionId(action.id);
    setActionLabel(t(action.label));
    setActionPrompt(t(action.prompt));
    setActionIcon(action.icon || 'Sparkles');
    setIsActionFormOpen(true);
  };

  const handleSaveActionForm = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanLabel = actionLabel.trim();
    const cleanPrompt = actionPrompt.trim();
    if (!cleanLabel || !cleanPrompt) return;
    if (editingActionId) {
      updatePromptAction(editingActionId, { label: cleanLabel, prompt: cleanPrompt, icon: actionIcon });
    } else {
      addPromptAction({ label: cleanLabel, prompt: cleanPrompt, icon: actionIcon, enabled: true });
    }
    setIsActionFormOpen(false);
    setEditingActionId(null);
    setActionLabel('');
    setActionPrompt('');
  };

  const handleAddQuickPreset = (preset: { label: string; icon: string; prompt: string }) => {
    addPromptAction({ label: preset.label, icon: preset.icon, prompt: preset.prompt, enabled: true });
  };

  if (!isSettingsOpen) return null;

  const chatDefault = providers.find(
    (provider) => provider.is_default && provider.capabilities.includes('chat')
  );
  const embeddingDefault = providers.find(
    (provider) => provider.is_default_embedding && provider.capabilities.includes('embedding')
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm select-none p-4">
      <div className="bg-white dark:bg-[#1C1C20] rounded-2xl shadow-2xl border border-neutral-200 dark:border-neutral-700 w-full max-w-lg max-h-[90vh] flex flex-col overflow-hidden fox-pop-in">
        <div className="px-5 py-3.5 border-b border-neutral-100 dark:border-neutral-800 flex items-center justify-between flex-shrink-0">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-fox-orange" />
            <h3 className="text-sm font-semibold text-neutral-800 dark:text-neutral-100">
              {t('Fox 偏好设置')}
            </h3>
          </div>
          <button
            type="button"
            onClick={() => setIsSettingsOpen(false)}
            className="p-1 text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex items-center border-b border-neutral-100 dark:border-neutral-800 px-5 bg-neutral-50/60 dark:bg-neutral-900/30 text-xs flex-shrink-0">
          {(
            [
              ['model', 'AI 模型与服务', KeyRound],
              ['actions', `划选指令预设 ({count})`, Sparkles],
              ['general', '外观与隐私', Sliders],
            ] as const
          ).map(([tab, label, Icon]) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveTab(tab)}
              className={`py-2.5 px-3 font-medium border-b-2 transition-colors flex items-center gap-1.5 ${
                activeTab === tab
                  ? 'border-fox-orange text-fox-darkOrange dark:text-fox-orange font-semibold'
                  : 'border-transparent text-neutral-500 hover:text-neutral-700 dark:hover:text-neutral-300'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{tab === 'actions' ? t(label, { count: promptActions.length }) : t(label)}</span>
            </button>
          ))}
        </div>

        <div className="p-5 space-y-4 text-xs text-neutral-700 dark:text-neutral-300 overflow-y-auto flex-1">
          {activeTab === 'model' && (
            <div className="space-y-4">
              <div className="rounded-lg bg-blue-50/70 dark:bg-blue-950/30 border border-blue-200/60 dark:border-blue-900/50 px-3 py-2 text-[11px] leading-relaxed text-blue-800 dark:text-blue-200">
                {t(
                  '模型配置统一保存在后端（API Key 加密存储，前端不回显明文）。调用外部模型时，相关文档内容或选区会发送至你配置的模型服务。'
                )}
              </div>

              {providerError && (
                <div
                  role="alert"
                  className="flex items-start gap-1.5 rounded-lg bg-red-50 dark:bg-red-950/40 px-3 py-2 text-[11px] text-red-700 dark:text-red-300"
                >
                  <AlertCircle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
                  <span className="flex-1">{providerError}</span>
                  <button type="button" onClick={() => void loadProviders()} className="font-semibold underline">
                    {t('重试')}
                  </button>
                </div>
              )}
              {providerNotice && (
                <div
                  role="status"
                  className="rounded-lg bg-emerald-50 dark:bg-emerald-950/40 px-3 py-2 text-[11px] text-emerald-700 dark:text-emerald-300"
                >
                  {providerNotice}
                </div>
              )}

              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-lg border border-neutral-200 dark:border-neutral-700 bg-neutral-50/70 dark:bg-neutral-800/40 p-2 min-w-0">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-neutral-400">
                    {t('对话模型 (Chat)')}
                  </div>
                  <div className="truncate text-xs font-medium text-neutral-800 dark:text-neutral-100">
                    {chatDefault ? chatDefault.display_name : t('未配置')}
                  </div>
                  {chatDefault && (
                    <div className="truncate text-[10px] text-neutral-400">{chatDefault.model_name}</div>
                  )}
                </div>
                <div className="rounded-lg border border-neutral-200 dark:border-neutral-700 bg-neutral-50/70 dark:bg-neutral-800/40 p-2 min-w-0">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-neutral-400">
                    {t('向量模型 (Embedding)')}
                  </div>
                  <div className="truncate text-xs font-medium text-neutral-800 dark:text-neutral-100">
                    {embeddingDefault ? embeddingDefault.display_name : t('未配置')}
                  </div>
                  {embeddingDefault && (
                    <div className="truncate text-[10px] text-neutral-400">
                      {embeddingDefault.model_name}
                      {embeddingDefault.embedding_dimension
                        ? ` · ${embeddingDefault.embedding_dimension}d`
                        : ''}
                    </div>
                  )}
                </div>
              </div>

              {providersLoading && (
                <p className="flex items-center gap-1.5 text-[11px] text-neutral-500 dark:text-neutral-400">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  {t('正在加载模型配置…')}
                </p>
              )}

              {providers.length > 0 && (
                <div className="space-y-2" data-provider-list="true">
                  {providers.map((provider) => {
                    const isChat = provider.capabilities.includes('chat');
                    const isEmbedding = provider.capabilities.includes('embedding');
                    const result = testResults[provider.id];
                    return (
                      <div
                        key={provider.id}
                        data-provider-id={provider.id}
                        className="rounded-xl border border-neutral-200 dark:border-neutral-700 bg-neutral-50/80 dark:bg-neutral-800/40 p-2.5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                                {provider.display_name}
                              </span>
                              {isChat && (
                                <span className="rounded bg-neutral-200 dark:bg-neutral-700 px-1 text-[10px]">
                                  {t('对话')}
                                </span>
                              )}
                              {isEmbedding && (
                                <span className="rounded bg-sky-100 dark:bg-sky-950/60 px-1 text-[10px] text-sky-700 dark:text-sky-300">
                                  {t('向量')}
                                </span>
                              )}
                              {provider.is_default && (
                                <span className="rounded bg-orange-100 dark:bg-orange-950/60 px-1 text-[10px] text-fox-darkOrange dark:text-fox-orange">
                                  {t('默认对话')}
                                </span>
                              )}
                              {provider.is_default_embedding && (
                                <span className="rounded bg-orange-100 dark:bg-orange-950/60 px-1 text-[10px] text-fox-darkOrange dark:text-fox-orange">
                                  {t('默认向量')}
                                </span>
                              )}
                            </div>
                            <div className="truncate text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5">
                              {provider.model_name} · {provider.base_url}
                            </div>
                            <div className="text-[10px] text-neutral-400 dark:text-neutral-500">
                              {provider.has_api_key
                                ? `${t('API Key')}: ${provider.api_key_masked || '••••••••'}`
                                : t('未设置 API Key')}
                            </div>
                          </div>
                          <div className="flex items-center gap-1 flex-shrink-0">
                            <button
                              type="button"
                              onClick={() => void handleTestProvider(provider.id)}
                              disabled={testingId === provider.id}
                              className={SMALL_BTN}
                            >
                              {testingId === provider.id ? t('正在测试…') : t('测试连接')}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleEditProvider(provider)}
                              title={t('编辑')}
                              className="p-1 text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 rounded hover:bg-neutral-200 dark:hover:bg-neutral-700"
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteProvider(provider.id)}
                              title={t('删除')}
                              className="p-1 text-neutral-400 hover:text-red-500 rounded hover:bg-neutral-200 dark:hover:bg-neutral-700"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>

                        <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
                          {isChat && !provider.is_default && (
                            <button
                              type="button"
                              onClick={() => void handleSetDefault(provider, 'chat')}
                              className="rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-0.5 text-[10px] font-medium text-neutral-600 dark:text-neutral-300 hover:border-fox-orange hover:text-fox-darkOrange"
                            >
                              {t('设为默认对话')}
                            </button>
                          )}
                          {isEmbedding && !provider.is_default_embedding && (
                            <button
                              type="button"
                              onClick={() => void handleSetDefault(provider, 'embedding')}
                              className="rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-0.5 text-[10px] font-medium text-neutral-600 dark:text-neutral-300 hover:border-fox-orange hover:text-fox-darkOrange"
                            >
                              {t('设为默认向量')}
                            </button>
                          )}
                          {isEmbedding && provider.is_default_embedding && (
                            <button
                              type="button"
                              onClick={() => void handleRebuildEmbeddings()}
                              disabled={rebuilding}
                              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-0.5 text-[10px] font-medium text-neutral-600 dark:text-neutral-300 hover:border-fox-orange hover:text-fox-darkOrange disabled:opacity-50"
                            >
                              <RefreshCw className={`w-3 h-3 ${rebuilding ? 'animate-spin' : ''}`} />
                              {rebuilding ? t('重建中…') : t('重建向量索引')}
                            </button>
                          )}
                        </div>

                        {result && (
                          <p
                            role="status"
                            className={`mt-1.5 text-[11px] ${
                              result.ok
                                ? 'text-emerald-600 dark:text-emerald-400'
                                : 'text-red-600 dark:text-red-400'
                            }`}
                          >
                            {result.ok ? `${t('连接成功')} (${result.latency_ms} ms)` : result.message}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <form
                onSubmit={handleSaveProvider}
                className="space-y-3 rounded-xl border border-neutral-200 dark:border-neutral-700 p-3"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-neutral-800 dark:text-neutral-100">
                    {form.id ? t('编辑配置') : t('添加配置')}
                  </span>
                  {form.id && (
                    <button
                      type="button"
                      onClick={() => {
                        setForm(blankProviderForm());
                        setFormError(null);
                      }}
                      className="text-[11px] text-neutral-500 hover:text-neutral-800 dark:text-neutral-400 dark:hover:text-neutral-200"
                    >
                      {t('取消编辑')}
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className={LABEL_CLASS}>{t('配置显示名称')}</label>
                    <input
                      type="text"
                      value={form.display_name}
                      onChange={(e) => setForm({ ...form, display_name: e.target.value })}
                      placeholder={t('例如：DeepSeek 默认')}
                      className={INPUT_CLASS}
                    />
                  </div>
                  <div>
                    <label className={LABEL_CLASS}>{t('模型名称 (Model)')}</label>
                    <input
                      type="text"
                      value={form.model_name}
                      onChange={(e) => setForm({ ...form, model_name: e.target.value })}
                      placeholder="deepseek-chat"
                      className={`${INPUT_CLASS} font-mono`}
                    />
                  </div>
                </div>

                <div>
                  <label className={LABEL_CLASS}>{t('API Base URL (OpenAI 兼容端点)')}</label>
                  <input
                    type="text"
                    value={form.base_url}
                    onChange={(e) => {
                      setForm({ ...form, base_url: e.target.value });
                      if (formError) setFormError(null);
                    }}
                    placeholder="https://api.deepseek.com/v1"
                    className={`${INPUT_CLASS} font-mono`}
                  />
                </div>

                <div>
                  <label className={LABEL_CLASS}>{t('API Key（可选，后端加密保存）')}</label>
                  <div className="flex items-center gap-1.5">
                    <input
                      type={showApiKey ? 'text' : 'password'}
                      value={form.api_key}
                      onChange={(e) => setForm({ ...form, api_key: e.target.value })}
                      placeholder={form.has_saved_key ? t('留空则保持现有密钥不变') : 'sk-...'}
                      autoComplete="off"
                      className={`${INPUT_CLASS} flex-1 font-mono`}
                    />
                    <button
                      type="button"
                      onClick={() => setShowApiKey((visible) => !visible)}
                      title={showApiKey ? t('隐藏 API Key') : t('显示 API Key')}
                      className="p-1.5 text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200"
                    >
                      {showApiKey ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                    </button>
                  </div>
                  {form.has_saved_key && (
                    <label className="mt-1 flex items-center gap-1.5 text-[11px] text-neutral-500 dark:text-neutral-400">
                      <input
                        type="checkbox"
                        checked={form.clear_api_key}
                        onChange={(e) => setForm({ ...form, clear_api_key: e.target.checked })}
                      />
                      {t('清除已保存的 API Key')}
                    </label>
                  )}
                </div>

                <div>
                  <span className={LABEL_CLASS}>{t('能力')}</span>
                  <div className="flex items-center gap-4">
                    <label className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={form.capabilities.chat}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            capabilities: { ...form.capabilities, chat: e.target.checked },
                          })
                        }
                      />
                      {t('对话 (Chat)')}
                    </label>
                    <label className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={form.capabilities.embedding}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            capabilities: { ...form.capabilities, embedding: e.target.checked },
                          })
                        }
                      />
                      {t('向量 (Embedding)')}
                    </label>
                  </div>
                </div>

                {form.capabilities.embedding && (
                  <div>
                    <label className={LABEL_CLASS}>
                      {t('向量维度（可选，首次索引时自动检测）')}
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={form.embedding_dimension}
                      onChange={(e) => setForm({ ...form, embedding_dimension: e.target.value })}
                      placeholder="1536"
                      className={`${INPUT_CLASS} font-mono`}
                    />
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-4">
                  {form.capabilities.chat && (
                    <label className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={form.is_default}
                        onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
                      />
                      {t('设为默认对话模型')}
                    </label>
                  )}
                  {form.capabilities.embedding && (
                    <label className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={form.is_default_embedding}
                        onChange={(e) =>
                          setForm({ ...form, is_default_embedding: e.target.checked })
                        }
                      />
                      {t('设为默认向量模型')}
                    </label>
                  )}
                </div>

                <div className="flex items-center justify-between gap-2 pt-1">
                  <span className="text-[10px] text-neutral-400 dark:text-neutral-500 leading-tight">
                    {t('测试连接会发送一条短消息，可能产生少量费用')}
                  </span>
                  <button
                    type="submit"
                    disabled={savingProvider}
                    className="flex-shrink-0 px-4 py-1.5 text-xs font-medium bg-fox-orange hover:bg-fox-darkOrange text-white rounded-lg transition-colors disabled:opacity-50"
                  >
                    {savingProvider
                      ? t('正在保存…')
                      : form.id
                        ? t('保存配置')
                        : t('保存并使用')}
                  </button>
                </div>
              </form>
            </div>
          )}

          {activeTab === 'actions' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <span className="font-semibold text-xs text-neutral-800 dark:text-neutral-100 block">
                    {t('划选伴读工具条指令')}
                  </span>
                  <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5">
                    {t('选中正文时浮现的伴读指令。支持自由增删、修改提示词与控制显示开关。')}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={resetPromptActions}
                    className="flex items-center gap-1 px-2 py-1 text-[11px] rounded text-neutral-500 dark:text-neutral-400 hover:text-neutral-800 dark:hover:text-neutral-200 transition-colors"
                    title={t('恢复内置默认 5 套伴读指令')}
                  >
                    <RotateCcw className="w-3 h-3" />
                    <span>{t('恢复默认')}</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleOpenAddAction}
                    className="flex items-center gap-1 px-2.5 py-1 text-[11px] font-medium rounded-lg bg-fox-orange text-white hover:bg-fox-darkOrange transition-colors shadow-sm"
                  >
                    <Plus className="w-3 h-3" />
                    <span>{t('新建指令')}</span>
                  </button>
                </div>
              </div>

              <div className="p-2.5 rounded-xl bg-orange-50/60 dark:bg-orange-950/20 border border-orange-200/60 dark:border-orange-900/40">
                <span className="text-[10px] font-semibold text-fox-darkOrange dark:text-fox-orange mb-1.5 block">
                  {t('💡 常用指令灵感推荐（点击一键添加）：')}
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {QUICK_ACTION_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => handleAddQuickPreset(preset)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-white dark:bg-neutral-800 border border-orange-200 dark:border-orange-800/80 text-[11px] font-medium text-neutral-700 dark:text-neutral-200 hover:bg-orange-100/60 dark:hover:bg-orange-900/40 transition-colors"
                      title={t(preset.prompt)}
                    >
                      {renderActionIcon(preset.icon, 'w-3 h-3')}
                      <span>+ {t(preset.label)}</span>
                    </button>
                  ))}
                </div>
              </div>

              {isActionFormOpen && (
                <form
                  onSubmit={handleSaveActionForm}
                  className="p-3.5 rounded-xl border border-fox-orange/80 bg-neutral-50 dark:bg-neutral-800/80 space-y-3 fox-pop-in shadow-md"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-xs text-neutral-800 dark:text-neutral-100">
                      {editingActionId ? t('编辑伴读指令') : t('新建伴读指令')}
                    </span>
                    <button
                      type="button"
                      onClick={() => setIsActionFormOpen(false)}
                      className="text-neutral-400 hover:text-neutral-600 dark:hover:text-neutral-300"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className={LABEL_CLASS}>{t('指令名称 (Button Label)')}</label>
                      <input
                        type="text"
                        value={actionLabel}
                        onChange={(e) => setActionLabel(e.target.value)}
                        placeholder={t('例如：翻译 / 总结')}
                        maxLength={8}
                        required
                        className={`${INPUT_CLASS} bg-white dark:bg-neutral-900`}
                      />
                    </div>
                    <div>
                      <label className={LABEL_CLASS}>{t('图标选择')}</label>
                      <div className="flex items-center gap-1.5 flex-wrap">
                        {AVAILABLE_ACTION_ICONS.map((ic) => (
                          <button
                            key={ic.name}
                            type="button"
                            onClick={() => setActionIcon(ic.name)}
                            className={`p-1.5 rounded-md border transition-colors ${
                              actionIcon === ic.name
                                ? 'bg-orange-100 dark:bg-orange-950/80 border-fox-orange'
                                : 'bg-white dark:bg-neutral-900 border-neutral-200 dark:border-neutral-700'
                            }`}
                            title={t(ic.label)}
                          >
                            {renderActionIcon(ic.name, 'w-3.5 h-3.5')}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div>
                    <label className={LABEL_CLASS}>{t('发送给 AI 的指令模板 (Prompt)')}</label>
                    <textarea
                      value={actionPrompt}
                      onChange={(e) => setActionPrompt(e.target.value)}
                      rows={3}
                      placeholder={t('例如：请将选中的内容翻译为地道流利的中文，并附带专业术语对照。')}
                      required
                      className={`${INPUT_CLASS} bg-white dark:bg-neutral-900 leading-relaxed`}
                    />
                  </div>
                  <div className="flex items-center justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setIsActionFormOpen(false)}
                      className="px-3 py-1 text-xs text-neutral-600 dark:text-neutral-400 hover:bg-neutral-200 dark:hover:bg-neutral-700 rounded-lg"
                    >
                      {t('取消')}
                    </button>
                    <button
                      type="submit"
                      className="px-3.5 py-1 text-xs font-medium bg-fox-orange hover:bg-fox-darkOrange text-white rounded-lg transition-colors"
                    >
                      {t('保存指令')}
                    </button>
                  </div>
                </form>
              )}

              <div className="space-y-2">
                {promptActions.map((action) => {
                  const isEnabled = action.enabled !== false;
                  return (
                    <div
                      key={action.id}
                      className={`p-2.5 rounded-xl border transition-colors flex items-center justify-between gap-3 ${
                        isEnabled
                          ? 'bg-neutral-50/80 dark:bg-neutral-800/40 border-neutral-200 dark:border-neutral-700'
                          : 'bg-neutral-100/50 dark:bg-neutral-900/30 border-neutral-200/50 dark:border-neutral-800 opacity-60'
                      }`}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="p-1.5 rounded-lg bg-neutral-200/60 dark:bg-neutral-700/60 shrink-0">
                          {renderActionIcon(action.icon, 'w-4 h-4')}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-xs text-neutral-900 dark:text-neutral-100">
                              {t(action.label)}
                            </span>
                            <span
                              className={`text-[10px] px-1 rounded ${
                                action.builtin
                                  ? 'bg-neutral-200 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300'
                                  : 'bg-amber-100 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300'
                              }`}
                            >
                              {action.builtin ? t('内置') : t('自定义')}
                            </span>
                          </div>
                          <p
                            className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5 truncate max-w-[280px]"
                            title={t(action.prompt)}
                          >
                            {t(action.prompt)}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          role="switch"
                          aria-checked={isEnabled}
                          onClick={() => updatePromptAction(action.id, { enabled: !isEnabled })}
                          className={`relative inline-flex h-4 w-7 flex-shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ${
                            isEnabled ? 'bg-fox-orange' : 'bg-neutral-300 dark:bg-neutral-700'
                          }`}
                          title={isEnabled ? t('已在划选工具栏显示（点击隐藏）') : t('已隐藏（点击显示）')}
                        >
                          <span
                            className={`pointer-events-none inline-block h-3 w-3 transform rounded-full bg-white shadow-sm transition duration-200 ${
                              isEnabled ? 'translate-x-3' : 'translate-x-0'
                            }`}
                          />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleEditAction(action)}
                          className="p-1 text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 rounded hover:bg-neutral-200 dark:hover:bg-neutral-700"
                          title={t('编辑提示词或名称')}
                        >
                          <Edit3 className="w-3.5 h-3.5" />
                        </button>
                        {!action.builtin && (
                          <button
                            type="button"
                            onClick={() => deletePromptAction(action.id)}
                            className="p-1 text-neutral-400 hover:text-red-500 rounded hover:bg-neutral-200 dark:hover:bg-neutral-700"
                            title={t('删除自定义指令')}
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {activeTab === 'general' && (
            <div className="space-y-4">
              <div>
                <span className="text-[11px] font-medium text-neutral-500 dark:text-neutral-400 mb-1.5 block">
                  {t('界面语言：')}
                </span>
                <div className="grid grid-cols-2 gap-2">
                  {(['zh', 'en'] as const).map((lang) => (
                    <button
                      key={lang}
                      type="button"
                      onClick={() => setLanguage(lang)}
                      aria-pressed={language === lang}
                      className={`flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg border text-xs font-medium transition-colors ${
                        language === lang
                          ? 'bg-orange-50 dark:bg-orange-950/40 border-fox-orange text-fox-darkOrange dark:text-fox-orange font-semibold'
                          : 'bg-neutral-50 dark:bg-neutral-800/60 border-neutral-200 dark:border-neutral-700 text-neutral-600 dark:text-neutral-400'
                      }`}
                    >
                      <Languages className="w-3.5 h-3.5" />
                      <span>{lang === 'zh' ? '中文' : 'English'}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <span className="text-[11px] font-medium text-neutral-500 dark:text-neutral-400 mb-1.5 block">
                  {t('外观主题模式：')}
                </span>
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      ['system', '跟随系统', Monitor],
                      ['light', '浅色模式', Sun],
                      ['dark', '深色模式', Moon],
                    ] as const
                  ).map(([value, label, Icon]) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setTheme(value)}
                      className={`flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg border text-xs font-medium transition-colors ${
                        theme === value
                          ? 'bg-orange-50 dark:bg-orange-950/40 border-fox-orange text-fox-darkOrange dark:text-fox-orange font-semibold'
                          : 'bg-neutral-50 dark:bg-neutral-800/60 border-neutral-200 dark:border-neutral-700 text-neutral-600 dark:text-neutral-400'
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5" />
                      <span>{t(label)}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="pt-3 border-t border-neutral-100 dark:border-neutral-800 flex items-center justify-between">
                <div>
                  <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-fox-orange" />
                    <span>{t('减少动画与动态干扰 (Reduce Motion)')}</span>
                  </label>
                  <p className="text-[10px] text-neutral-400 dark:text-neutral-500 mt-0.5">
                    {t('开启后停用狐狸呼吸动效，并禁用文档平滑滚动过渡。')}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={reduceMotion}
                  onClick={() => setReduceMotion(!reduceMotion)}
                  className={`relative inline-flex h-5 w-9 flex-shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ${
                    reduceMotion ? 'bg-fox-orange' : 'bg-neutral-300 dark:bg-neutral-700'
                  }`}
                >
                  <span
                    className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-sm transition duration-200 ${
                      reduceMotion ? 'translate-x-4' : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>

              <div className="pt-3 border-t border-neutral-100 dark:border-neutral-800">
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                    {t('受信任的外链图片域名')}
                  </span>
                  {trustedImageDomains.length > 0 && (
                    <button
                      type="button"
                      onClick={clearTrustedImageDomains}
                      className="text-[10px] text-neutral-400 hover:text-red-500 transition-colors"
                    >
                      {t('清空列表')}
                    </button>
                  )}
                </div>
                <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mb-2 leading-relaxed">
                  {t('为防范图片信标（Image Beacon）隐式探测 IP 与阅读行为，未信任域名的远程图片默认需手动确认加载。')}
                </p>
                {trustedImageDomains.length === 0 ? (
                  <div className="text-[11px] text-neutral-400 dark:text-neutral-500 italic bg-neutral-50 dark:bg-neutral-800/40 p-2 rounded-md">
                    {t('当前无信任域名。在阅读文档时点击拦截占位条上的“信任域名”即可添加。')}
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {trustedImageDomains.map((domain) => (
                      <span
                        key={domain}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-neutral-100 dark:bg-neutral-800 text-[11px] font-mono text-neutral-700 dark:text-neutral-300 border border-neutral-200 dark:border-neutral-700"
                      >
                        <span>{domain}</span>
                        <button
                          type="button"
                          onClick={() => untrustImageDomain(domain)}
                          className="text-neutral-400 hover:text-red-500 transition-colors ml-0.5"
                          title={t('取消信任 {domain}', { domain })}
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {formError && (
          <div
            role="alert"
            className="px-5 py-2 bg-red-50 dark:bg-red-950/40 border-t border-red-200 dark:border-red-900 text-[11px] text-red-600 dark:text-red-400 flex items-start gap-1.5 flex-shrink-0"
          >
            <AlertCircle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
            <span className="leading-relaxed">{formError}</span>
          </div>
        )}

        <div className="px-5 py-2.5 bg-neutral-100/70 dark:bg-neutral-900/50 border-t border-neutral-100 dark:border-neutral-800 text-[10px] text-neutral-500 dark:text-neutral-400 leading-relaxed flex items-center gap-1.5 flex-shrink-0">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 flex-shrink-0" />
          <span>
            <strong>{t('隐私说明')}</strong>
            {t('：API Key 由后端加密保存，浏览器只显示掩码提示；模型请求由后端服务端发起。')}
          </span>
        </div>

        <div className="px-5 py-3.5 bg-neutral-50 dark:bg-[#151518] border-t border-neutral-100 dark:border-neutral-800 flex items-center justify-end flex-shrink-0">
          <button
            type="button"
            onClick={() => setIsSettingsOpen(false)}
            className="px-4 py-1.5 text-xs font-medium bg-fox-orange hover:bg-fox-darkOrange text-white rounded-lg transition-colors"
          >
            {t('完成')}
          </button>
        </div>
      </div>
    </div>
  );
};
