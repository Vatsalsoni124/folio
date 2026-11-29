import { Sketchbook } from "@/components/sketchbook";

export default async function Page({ params }: { params: Promise<{ view?: string[] }> }) {
  const { view } = await params;
  return <Sketchbook key={view?.[0] ?? "home"} view={view?.[0] ?? "home"} />;
}
