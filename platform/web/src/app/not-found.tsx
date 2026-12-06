import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-3">
      <p className="text-sm text-cs-muted">That claim does not exist.</p>
      <Link href="/" className="text-sm text-cs-deep hover:underline">
        ← Claims queue
      </Link>
    </main>
  );
}
