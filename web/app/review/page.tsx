import type { Metadata } from "next";
import { ReviewQueueClient } from "@/components/ReviewQueueClient";

export const metadata: Metadata = {
  title: "Review queue | OpenSpace Observatory",
  description:
    "Guarded review queue of new single-transit dips with pixel verdicts and common-mode maps. Follow-up targets only, not planet confirmations.",
};

export default function ReviewQueuePage() {
  return <ReviewQueueClient />;
}
