import { useLayoutEffect, useState, type RefObject } from "react";

export function useGraphFrame(
  ref: RefObject<SVGSVGElement | null>,
  selection: string,
  notices: boolean
) {
  const [frame, setFrame] = useState({
    width: 1200,
    height: 760,
    left: 0,
    top: 0,
    right: 1200,
    bottom: 760
  });
  useLayoutEffect(() => {
    const svg = ref.current;
    const stage = svg?.parentElement;
    if (!svg || !stage) return;
    const card = stage.querySelector(".context-card");
    const warning = stage.querySelector(".stage-notices");
    const measure = () => {
      const box = svg.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const panel = card?.getBoundingClientRect();
      const bounds = {
        width: box.width,
        height: box.height,
        top: warning ? warning.getBoundingClientRect().bottom - box.top + 6 : 0,
        left: 0,
        right: box.width,
        bottom: box.height
      };
      if (panel && panel.right > box.left && panel.top < box.bottom) {
        if (panel.width > box.width / 2) bounds.bottom = panel.top - box.top - 4;
        else bounds.left = panel.right - box.left + 6;
      }
      setFrame((old) =>
        Object.entries(bounds).every(([k, v]) => old[k as keyof typeof old] === v) ? old : bounds
      );
    };
    measure();
    // Label widths measured during a cold load can use fallback metrics.
    let disposed = false;
    if (document.fonts && !document.fonts.check('600 12px "Mona Sans"')) {
      document.fonts.ready.then(() => {
        if (!disposed) setFrame((old) => ({ ...old }));
      });
    }
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(svg);
    if (card) observer.observe(card);
    if (warning) observer.observe(warning);
    return () => {
      disposed = true;
      observer.disconnect();
    };
  }, [ref, selection, notices]);
  return frame;
}
