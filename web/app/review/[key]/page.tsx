import type { Metadata } from "next";
import { ReviewQueueClient } from "@/components/ReviewQueueClient";

export const metadata: Metadata = {
  title: "Single-transit candidate review | OpenSpace Observatory",
  description:
    "Separate review page for one new single-transit candidate with its pixel verdict and not-a-confirmation guard.",
};

export default async function ReviewCandidatePage({
  params,
  searchParams,
}: {
  params: Promise<{ key: string }>;
  searchParams: Promise<{ fixture?: string | string[] }>;
}) {
  const { key } = await params;
  const query = await searchParams;
  const fixture = Array.isArray(query.fixture) ? query.fixture[0] : query.fixture;
  return <ReviewQueueClient entryKey={key} fixture={fixture} />;
}
