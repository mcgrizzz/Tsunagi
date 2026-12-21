import type { RequestOptions } from "./types.js";

export async function pause(ms: number, options: RequestOptions = {}): Promise<void> {
  options.signal?.throwIfAborted();
  await new Promise<void>((resolve, reject) => {
    const done = () => {
      options.signal?.removeEventListener("abort", aborted);
      resolve();
    };
    const timer = setTimeout(done, ms);
    const aborted = () => {
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", aborted);
      reject(options.signal?.reason);
    };
    options.signal?.addEventListener("abort", aborted, { once: true });
    if (options.signal?.aborted) aborted();
  });
}
