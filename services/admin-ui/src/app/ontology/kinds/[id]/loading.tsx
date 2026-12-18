import { PageSkeleton } from "@/components/PageSkeleton";

export default function Loading() {
  return (
    <>
      <PageSkeleton variant="header" parent={{ label: "Ontology", href: "/ontology" }} titleLines={1} />
      <PageSkeleton variant="detail" announce={false} />
    </>
  );
}
