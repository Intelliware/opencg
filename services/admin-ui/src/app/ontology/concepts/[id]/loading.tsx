import { PageSkeleton } from "@/components/PageSkeleton";

/** The parent crumb and a two-line title slot, then the section cards at their final height. */
export default function Loading() {
  return (
    <>
      <PageSkeleton variant="header" parent={{ label: "Ontology", href: "/ontology" }} titleLines={2} />
      <PageSkeleton variant="detail" announce={false} />
    </>
  );
}
