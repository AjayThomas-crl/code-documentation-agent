import { Suspense } from "react";

import { RepoView, RepoViewSkeleton } from "@/components/repo-view";
import { SiteHeader } from "@/components/site-header";

export default function RepoPage({ params }: PageProps<"/repos/[id]">) {
  return (
    <>
      <SiteHeader />
      {/* The id is request data, so the static shell shows a skeleton until it streams in. */}
      <Suspense fallback={<RepoViewSkeleton />}>
        <RepoView params={params} />
      </Suspense>
    </>
  );
}
