export function devWarn(...args: unknown[]) {
  const env = (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env;
  if (!env?.DEV) return;
  console.warn(...args);
}
