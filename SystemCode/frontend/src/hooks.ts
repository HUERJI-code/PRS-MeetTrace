import { useEffect, useState } from 'react';
import { ApiError, api, describeError } from './api/client';
import type { HealthResponse } from './api/contracts';

export type Load<T> = { state: 'loading' } | { state: 'ready'; value: T } | { state: 'error'; error: ApiError };

export function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError('invalid_response', describeError('invalid_response'), null);
}

/** Server health once per mount; used for the "processing not connected" notice. */
export function useHealth(): Load<HealthResponse> {
  const [health, setHealth] = useState<Load<HealthResponse>>({ state: 'loading' });
  useEffect(() => {
    let active = true;
    api.health().then(
      (value) => active && setHealth({ state: 'ready', value }),
      (error: unknown) => active && setHealth({ state: 'error', error: asApiError(error) }),
    );
    return () => { active = false; };
  }, []);
  return health;
}
