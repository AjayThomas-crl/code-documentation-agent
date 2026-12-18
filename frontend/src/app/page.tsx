import { BackendStatus } from "@/components/backend-status";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-4 py-16">
      <div className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">Code Documentation Agent</h1>
        <p className="text-muted-foreground">
          Paste a public GitHub repository and ask questions about its code. Every answer cites
          the files and lines it came from.
        </p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Setup check</CardTitle>
          <CardDescription>
            Repository indexing and chat arrive in later phases. For now this confirms the
            frontend can reach the API.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <BackendStatus />
        </CardContent>
      </Card>
    </main>
  );
}
