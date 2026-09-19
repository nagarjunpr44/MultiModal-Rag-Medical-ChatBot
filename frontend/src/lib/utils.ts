import { type ClassValue, clsx } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** "Medical_book.pdf" reads as "Medical book" in the UI; the filename stays the citation link target. */
export const bookTitle = (filename: string) => filename.replace(/\.pdf$/i, "").replace(/[_-]+/g, " ");
