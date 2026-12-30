import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  cancelJob,
  correctStructure,
  deleteDocument,
  getDocument,
  getDocumentPage,
  getJob,
  listAllDocumentBlocks,
  listDocumentStructures,
  listDocuments,
  listProviders,
  reprocessDocument,
  uploadDocument,
  validateStructure,
  getSystemInfo,
} from './client';
import { isDocumentActive, isJobActive } from './types';

export const documentKeys = {
  all: ['documents'] as const,
  detail: (documentId: string) => ['documents', documentId] as const,
  page: (documentId: string, pageNumber: number) =>
    ['documents', documentId, 'page', pageNumber] as const,
  blocks: (documentId: string) => ['documents', documentId, 'blocks'] as const,
  job: (jobId: string) => ['jobs', jobId] as const,
  structures: (documentId: string) => ['documents', documentId, 'structures'] as const,
  structure: (structureId: string) => ['structures', structureId] as const,
  notes: ['notes'] as const,
  system: ['system'] as const,
  providers: ['providers'] as const,
};

/**
 * Document library query. Polls only while at least one document is still
 * queued/processing, and stops automatically once everything settles.
 */
export function useDocuments() {
  return useQuery({
    queryKey: documentKeys.all,
    queryFn: ({ signal }) => listDocuments({ limit: 100, signal }),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.items.some((item) => isDocumentActive(item.status)) ? 1500 : false;
    },
  });
}

export function useDocument(documentId: string | null | undefined) {
  return useQuery({
    queryKey: documentKeys.detail(documentId ?? ''),
    queryFn: ({ signal }) => getDocument(documentId as string, signal),
    enabled: Boolean(documentId),
  });
}

export function useDocumentPage(documentId: string | null | undefined, pageNumber: number) {
  return useQuery({
    queryKey: documentKeys.page(documentId ?? '', pageNumber),
    queryFn: ({ signal }) => getDocumentPage(documentId as string, pageNumber, signal),
    enabled: Boolean(documentId) && pageNumber >= 1,
  });
}

export function useDocumentBlocks(documentId: string | null | undefined) {
  return useQuery({
    queryKey: documentKeys.blocks(documentId ?? ''),
    queryFn: ({ signal }) => listAllDocumentBlocks(documentId as string, signal),
    enabled: Boolean(documentId),
  });
}

/** Poll a parse job only while it is queued/running. */
export function useJobProgress(jobId: string | null | undefined) {
  return useQuery({
    queryKey: documentKeys.job(jobId ?? ''),
    queryFn: ({ signal }) => getJob(jobId as string, signal),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const job = query.state.data;
      return job && isJobActive(job.status) ? 1000 : false;
    },
  });
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File | Blob) => uploadDocument(file),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.all });
    },
  });
}

export function useReprocessDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => reprocessDocument(documentId),
    onSuccess: (_job, documentId) => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.all });
      void queryClient.invalidateQueries({ queryKey: documentKeys.detail(documentId) });
    },
  });
}

export function useDeleteDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => deleteDocument(documentId),
    onSuccess: (_result, documentId) => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.all });
      queryClient.removeQueries({ queryKey: documentKeys.detail(documentId) });
    },
  });
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => cancelJob(jobId),
    onSuccess: (job) => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.all });
      void queryClient.invalidateQueries({ queryKey: documentKeys.job(job.id) });
    },
  });
}


export function useDocumentStructures(documentId: string | null | undefined) {
  return useQuery({
    queryKey: documentKeys.structures(documentId ?? ''),
    queryFn: ({ signal }) => listDocumentStructures(documentId as string, signal),
    enabled: Boolean(documentId),
  });
}

export function useValidateStructure(documentId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (structureId: string) => validateStructure(structureId),
    onSuccess: (structure) => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.structures(documentId) });
      queryClient.setQueryData(documentKeys.structure(structure.id), structure);
    },
  });
}

export function useCorrectStructure(documentId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (vars: { structureId: string; smiles: string; note?: string | null }) =>
      correctStructure(vars.structureId, { smiles: vars.smiles, note: vars.note }),
    onSuccess: (structure) => {
      void queryClient.invalidateQueries({ queryKey: documentKeys.structures(documentId) });
      queryClient.setQueryData(documentKeys.structure(structure.id), structure);
    },
  });
}



export function useSystemInfo() {
  return useQuery({
    queryKey: documentKeys.system,
    queryFn: ({ signal }) => getSystemInfo(signal),
    staleTime: 60_000,
  });
}

export function useProviders() {
  return useQuery({
    queryKey: documentKeys.providers,
    queryFn: ({ signal }) => listProviders(signal),
    staleTime: 30_000,
  });
}
