import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="mx-auto w-full max-w-3xl px-4 pt-6 sm:px-6">
      <Link
        href="/"
        className="rounded-sm text-sm font-semibold tracking-tight outline-none focus-visible:ring-3 focus-visible:ring-ring/40"
      >
        Code Documentation Agent
      </Link>
    </header>
  );
}
