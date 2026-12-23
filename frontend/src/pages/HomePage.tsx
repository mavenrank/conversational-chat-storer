import { TranscriptView } from "@/components/TranscriptView";
import { usePrefs } from "@/lib/prefs";

/** Until the overview page exists, `/` is the empty reader. */
export function HomePage() {
  const showApprovalReviews = usePrefs((p) => p.showApprovalReviews);
  return (
    <TranscriptView
      sessionId={null}
      onOpenSubagent={() => {}}
      showApprovalReviews={showApprovalReviews}
    />
  );
}
