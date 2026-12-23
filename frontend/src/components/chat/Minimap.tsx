import { memo, useRef, useState } from "react";
import type { TurnHeader } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * A rail of prompt ticks down the left edge, one per turn. The whole rail is
 * the target: the pointer picks the nearest turn, a label shows its prompt,
 * and a click jumps there (loading older turns on the way).
 */
export const Minimap = memo(function Minimap({
  turns,
  onJump,
}: {
  turns: TurnHeader[];
  onJump: (index: number) => void;
}) {
  const rail = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<{ index: number; top: number } | null>(null);
  if (turns.length < 4) return null;
  const last = turns.length - 1;

  const pick = (clientY: number) => {
    const box = rail.current?.getBoundingClientRect();
    if (!box) return null;
    const ratio = Math.min(1, Math.max(0, (clientY - box.top) / box.height));
    const index = Math.round(ratio * last);
    return { index, top: (index / last) * box.height };
  };
  const turn = hover ? turns[hover.index] : undefined;

  return (
    <nav
      aria-label="Turns in this chat"
      className="absolute inset-y-4 left-0 z-10 hidden w-5 sm:block"
    >
      <div
        ref={rail}
        role="presentation"
        className="relative h-full cursor-pointer"
        onPointerMove={(event) => setHover(pick(event.clientY))}
        onPointerLeave={() => setHover(null)}
        onClick={(event) => {
          const picked = pick(event.clientY);
          if (picked) onJump(turns[picked.index].index);
        }}
      >
        {turns.map((t) => (
          <span
            key={t.index}
            aria-hidden
            style={{ top: `${(t.index / last) * 100}%` }}
            className={cn(
              "pointer-events-none absolute left-1.5 h-[2px] -translate-y-1/2 rounded-full bg-muted-foreground/35",
              t.counts.agents > 0 ? "w-2.5" : "w-1.5",
              t.status === "error" && "bg-destructive/70",
              t.compacted_before && "bg-muted-foreground/70",
              hover?.index === t.index && "w-3 bg-foreground",
            )}
          />
        ))}
        {turn && hover && (
          <div
            className="pointer-events-none absolute left-5 z-20 w-max max-w-[22rem] -translate-y-1/2 rounded-md border border-border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-md"
            style={{ top: hover.top }}
          >
            <span className="mr-1.5 tabular-nums text-muted-foreground">{turn.index + 1}</span>
            <span className="line-clamp-2">{turn.prompt || "(no prompt)"}</span>
          </div>
        )}
      </div>
      {/* Keyboard users get one button per turn. */}
      <div className="sr-only">
        {turns.map((t) => (
          <button key={t.index} type="button" onClick={() => onJump(t.index)}>
            Turn {t.index + 1}: {t.prompt}
          </button>
        ))}
      </div>
    </nav>
  );
});
