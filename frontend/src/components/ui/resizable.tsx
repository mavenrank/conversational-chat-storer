import type { ComponentProps } from "react";
import { GripVertical } from "lucide-react";
import { Group, Panel, Separator } from "react-resizable-panels";
import { cn } from "@/lib/utils";

// shadcn/ui's resizable composition, using the v4 panel primitives.
export function ResizablePanelGroup({
  className,
  ...props
}: ComponentProps<typeof Group>) {
  return (
    <Group
      data-slot="resizable-panel-group"
      className={cn("h-full w-full min-w-0", className)}
      {...props}
    />
  );
}

/**
 * The library's panel scrolls its own content (`overflow: auto`). Pages and
 * chats scroll inside themselves, so a panel that could scroll too let a wheel
 * at the end of a chat move the whole page away. Panels never scroll here.
 */
export function ResizablePanel({ style, ...props }: ComponentProps<typeof Panel>) {
  return <Panel style={{ overflow: "hidden", ...style }} {...props} />;
}

export function ResizableHandle({
  className,
  withHandle = false,
  ...props
}: ComponentProps<typeof Separator> & { withHandle?: boolean }) {
  return (
    <Separator
      data-slot="resizable-handle"
      className={cn(
        "resize-handle relative z-10 flex w-[0.3125rem] shrink-0 items-center justify-center bg-border/60",
        "transition-colors hover:bg-ring/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
      {...props}
    >
      {withHandle && (
        <span className="grid h-8 w-[0.6875rem] place-items-center rounded-full border border-border bg-background text-muted-foreground">
          <GripVertical size={11} />
        </span>
      )}
    </Separator>
  );
}
