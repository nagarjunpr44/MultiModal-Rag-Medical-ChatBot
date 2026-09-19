import { useLayoutEffect, useRef } from "react";

/** Grows a textarea with its content. The CSS max-height on the element caps it and then it scrolls. */
export function useTextareaResize(value: string) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px"; // collapse first so scrollHeight reflects the content, not the old height
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);

  return ref;
}
