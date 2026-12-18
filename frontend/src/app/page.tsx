import { RepoList } from "@/components/repo-list";
import { RepoUrlForm } from "@/components/repo-url-form";
import { SiteHeader } from "@/components/site-header";

export default function Home() {
  return (
    <>
      <SiteHeader />
      <main className="mx-auto w-full max-w-3xl flex-1 space-y-14 px-4 py-12 sm:px-6 sm:py-16">
        <section className="space-y-8">
          <div className="space-y-4">
            <h1 className="max-w-[18ch] text-4xl leading-[1.05] font-semibold tracking-tight text-balance sm:text-[3.25rem]">
              Ask a codebase how it works.
            </h1>
            <p className="max-w-[60ch] text-lg leading-relaxed text-muted-foreground">
              Point it at a public GitHub repository. Once it&apos;s indexed, ask questions in plain language and
              every answer links to the files and lines it came from.
            </p>
          </div>
          <RepoUrlForm />
        </section>
        <RepoList />
      </main>
    </>
  );
}
