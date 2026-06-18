const MAX = 20;
const buffer: string[] = [];

function push(entry: string) {
  buffer.push(entry.slice(0, 1000));
  if (buffer.length > MAX) buffer.shift();
}

export function installConsoleBuffer(): void {
  const orig = console.error;
  console.error = (...args: unknown[]) => {
    try {
      push(args.map((a) => (a instanceof Error ? a.message : String(a))).join(' '));
    } catch {
      /* never let logging break logging */
    }
    orig(...args);
  };
  window.addEventListener('error', (e) => push(`window.onerror: ${e.message}`));
  window.addEventListener('unhandledrejection', (e) =>
    push(`unhandledrejection: ${String((e as PromiseRejectionEvent).reason)}`),
  );
}

export function getRecentErrors(): string[] {
  return [...buffer];
}
