import React, { Suspense } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';

import { useI18n } from '../../i18n/useI18n';
import { usePdfWorkspaceStore } from '../../store/pdfWorkspaceStore';
import { DocumentLibrary } from './DocumentLibrary';

// PDF.js and the reader UI are split into their own lazy chunk: switching to
// the library does not download the PDF engine, only opening a document does.
const PdfReader = React.lazy(() => import('./PdfReader'));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 0,
    },
  },
});

const PdfWorkspace: React.FC = () => {
  const { t } = useI18n();
  const openDocumentId = usePdfWorkspaceStore((s) => s.openDocumentId);
  const openDocument = usePdfWorkspaceStore((s) => s.openDocument);

  return (
    <QueryClientProvider client={queryClient}>
      {openDocumentId ? (
        <Suspense
          fallback={
            <div className="flex h-full min-w-0 flex-1 items-center justify-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('正在加载 PDF 阅读器…')}
            </div>
          }
        >
          <PdfReader documentId={openDocumentId} onBack={() => openDocument(null)} />
        </Suspense>
      ) : (
        <DocumentLibrary onOpen={openDocument} />
      )}
    </QueryClientProvider>
  );
};

export default PdfWorkspace;
