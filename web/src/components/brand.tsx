import Link from "next/link";

export function Brand({ href = "/" }: { href?: string }) {
  return <Link href={href} className="brand" aria-label="GaadiDesk home">
    <span className="brand-mark" aria-hidden="true"><span /><i /></span>
    <span>GaadiDesk<span className="brand-dot">.</span></span>
  </Link>;
}
