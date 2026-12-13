import { PageSkeleton } from "@/components/PageSkeleton";

// The title comes from the read, so the header waits as a placeholder of its
// final height: the parent crumb, two title lines and the description.
export default function Loading() {
  return (
    <>
      <PageSkeleton variant="header" parent={{ label: "Entities", href: "/entities" }} />
      <PageSkeleton variant="detail" announce={false} />
    </>
  );
}
