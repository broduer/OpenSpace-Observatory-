import type { Metadata } from "next";
import { ReviewQueueClient } from "@/components/ReviewQueueClient";

export const metadata: Metadata = {
  title: "Single-transit candidate review | OpenSpace Observatory",
  description:
    "Separate review page for one new single-transit candidate with its pixel verdict and not-a-confirmation guard.",
};

export default async function ReviewCandidatePage({
  params,
}: {
  params: Promise<{ key: string }>;
}) {
  const { key } = await params;
  return <ReviewQueueClient entryKey={key} />;
}
