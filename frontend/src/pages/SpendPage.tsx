import { Page } from "@/components/Page";
import { SpendBody } from "@/components/Spend";

/** `/spend`: subscriptions paid, next to what the same usage is worth at API prices. */
export function SpendPage() {
  return (
    <Page
      title="Accounts and spending"
      subtitle="Subscriptions you paid, next to what the same usage would cost at API prices."
    >
      <SpendBody />
    </Page>
  );
}
