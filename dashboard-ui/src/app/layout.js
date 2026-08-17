import { LanguageProvider } from "@/context/LanguageContext";
import "./globals.css";

export const metadata = {
  title: "Tender-Trace · Indian Public Procurement Transparency & Watchdog Utility",
  description:
    "Civic-transparency watchdog analyzing 4.5M+ CPPP procurement records for market concentration, monopoly scoring, and automated RTI request generation. Built by Suryanshu Chaturvedi.",
  authors: [{ name: "Suryanshu Chaturvedi", url: "https://suryanshu.space" }],
  creator: "Suryanshu Chaturvedi",
  keywords: [
    "Civic Tech",
    "Public Procurement",
    "CPPP Data",
    "Tender Analytics",
    "RTI Automation",
    "Suryanshu Chaturvedi",
    "Policy Research",
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <LanguageProvider>
          {children}
        </LanguageProvider>
      </body>
    </html>
  );
}