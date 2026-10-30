/**
 * 本文件用途：文件名展示拆分 —— 宽度受限时省略主体，但后缀必须保真。
 * 主要责任：把一个文件名拆成「可省略的主体」与「永不省略的后缀」。
 * 注意事项：点跟着后缀走（`.pdf` 而非 `pdf`），这样主体与后缀之间不需要留空隙，
 *   不会把 report.pdf 排成 "report .pdf"；`.gitignore` 这类整名即名的不认后缀。
 */

export interface FilenameParts {
  base: string;
  ext: string;
}

export function split_filename(name: string): FilenameParts {
  const dot = name.lastIndexOf('.')
  if (dot <= 0 || dot === name.length - 1) return { base: name, ext: '' }
  return { base: name.slice(0, dot), ext: name.slice(dot) }
}
