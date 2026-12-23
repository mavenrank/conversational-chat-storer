import { memo } from "react";
import type { TurnHeader } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * A thin rail of prompt ticks on the right edge: one per turn, in order.
 * Hover shows the prompt; click jumps there, loading older turns on the way.
 */
export const Minimap = memo(function Minimap({
  turns,
  onJump,
}: {
  turns: TurnHeader[];
  onJump: (index: number) => void;
}) {
  if (turns.length < 4) return null;
  return (
    <nav
      aria-label="Turns in this chat"
      className="group/minimap absolute inset-y-3 right-1.5 z-10 hidden w-3 sm:block"
    >
      {turns.map((turn) => (
        <button
          key={turn.index}
          type="button"
          onClick={() => onJump(turn.index)}
          title={`${turn.index + 1}. ${turn.prompt || "(no prompt)"}`}
          aria-label={`Turn ${turn.index + 1}: ${turn.prompt}`}
          style={{ top: `${(turn.index / Math.max(1, turns.length - 1)) * 100}%` }}
          className={cn(
            "absolute right-0 h-[3px] -translate-y-1/2 rounded-full bg-muted-foreground/30 transition-[width,background-color] hover:w-3 hover:bg-foreground",
            turn.counts.agents > 0 ? "w-2.5" : "w-1.5",
            turn.status === "error" && "bg-destructive/60",
            turn.compacted_before && "bg-muted-foreground/60",
          )}
        />
      ))}
    </nav>
  );
});
