import { PageSkeleton } from "@/components/PageSkeleton";

// The record's number comes from the read, so the header waits as a
// placeholder of its final height: the parent crumb, one title line (an audit
// title never wraps) and the description.
export default function Loading() {
  return (
    <>
      <PageSkeleton variant="header" parent={{ label: "Queries", href: "/queries" }} titleLines={1} />
      <PageSkeleton variant="detail" announce={false} />
    </>
  );
}
