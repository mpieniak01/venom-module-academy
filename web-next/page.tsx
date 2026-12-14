"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";

import { AcademyDashboard } from "./components/academy/academy-dashboard";

function AcademyContent() {
  const values = useSearchParams()?.getAll("campaign");
  const campaignId = values?.length === 1 && /^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/.test(values[0])
    ? values[0]
    : undefined;

  return <AcademyDashboard key={campaignId} initialCampaignId={campaignId} />;
}

export default function AcademyPage() {
  return (
    <Suspense>
      <AcademyContent />
    </Suspense>
  );
}
