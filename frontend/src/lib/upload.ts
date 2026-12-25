/** Split a big drop into uploads of at most 20 files or 50 MB, so none hits the server's size limit. A larger file goes alone. */
export function uploadBatches<F extends { size: number }>(files: F[], maxFiles = 20, maxBytes = 50 * 1024 * 1024): F[][] {
  const out: F[][] = [];
  let bytes = 0;
  for (const f of files) {
    const last = out[out.length - 1];
    if (last && last.length < maxFiles && bytes + f.size <= maxBytes) { last.push(f); bytes += f.size; }
    else { out.push([f]); bytes = f.size; }
  }
  return out;
}
