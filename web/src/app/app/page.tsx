import type { Metadata } from "next";
import { AdvisorDesk } from "../../components/advisor-desk";

export const metadata: Metadata = { title: "Advisor desk" };

export default function AdvisorPage() {
  return <AdvisorDesk />;
}
