import { listProviders } from './api/client';
import { useAppStore } from '../store/useAppStore';

/**
 * Load the backend's unified provider configuration into the store mirror.
 * Failures (e.g. static preview without backend) are ignored so legacy local
 * state keeps working.
 */
export async function bootstrapBackendProviders(): Promise<void> {
  try {
    const providers = await listProviders();
    useAppStore.getState().syncBackendProviders(providers);
  } catch {
    // Backend unavailable: keep whatever provider state the store already has.
  }
}
