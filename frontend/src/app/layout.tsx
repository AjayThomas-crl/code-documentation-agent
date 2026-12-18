import type { Metadata } from "next";
import { JetBrains_Mono, Schibsted_Grotesk } from "next/font/google";
import "./globals.css";

// Interface and headlines.
const sans = Schibsted_Grotesk({
  variable: "--font-sans",
  subsets: ["latin"],
});

// Only for content that is code: repository slugs, commit SHAs, file paths.
const mono = JetBrains_Mono({
  variable: "--font-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Code Documentation Agent",
  description: "Ask questions about a public GitHub repository and get answers with file and line citations.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${sans.variable} ${mono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
