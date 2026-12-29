import type { Metadata } from "next";
import { Bricolage_Grotesque, Geist, Geist_Mono, Inter } from "next/font/google";
import "./globals.css";
import { Toaster } from "@/components/Toast";
import { ExplainTexts } from "@/components/Explain";
import { ASKED, explained } from "@/lib/guide";
import { FILES } from "@/lib/guide-files";
import { SCRIPT } from "@/lib/theme";

const TEXTS = Object.fromEntries(Object.entries(ASKED).map(([name, slug]) => [name, explained(FILES[slug])]));

// All are SIL Open Font License. next/font downloads them at build time and
// serves them from our own files, so the page never calls Google at runtime.
const bricolage = Bricolage_Grotesque({ subsets: ["latin"], variable: "--font-bricolage", weight: ["500", "700", "800"] });
const geist = Geist({ subsets: ["latin"], variable: "--font-geist" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono" });
const inter = Inter({ subsets: ["latin"], variable: "--font-inter" }); // the dark theme's

export const metadata: Metadata = {
  title: "wellkept",
  description: "Your Claude Code setup, well kept.",
  referrer: "no-referrer",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${bricolage.variable} ${geist.variable} ${geistMono.variable} ${inter.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: SCRIPT }} />
      </head>
      <body className="min-h-screen bg-bg text-fg">
        <ExplainTexts texts={TEXTS}>{children}</ExplainTexts>
        <Toaster />
      </body>
    </html>
  );
}
