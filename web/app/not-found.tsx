import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-2xl px-5 py-24 sm:px-8">
      <p className="text-sm text-signal-300">404</p>
      <h1 className="mt-3 font-display text-5xl text-mist-50">This point in the sky is empty.</h1>
      <p className="mt-4 text-mist-300">
        The page you asked for does not exist. It may belong to a different report snapshot.
      </p>
      <div className="mt-8 flex flex-wrap gap-x-6 gap-y-3">
        <Link
          href="/"
          className="rounded-full bg-signal-400 px-5 py-2.5 text-sm font-bold text-night-950 transition-colors hover:bg-signal-300"
        >
          Back to the survey
        </Link>
        <Link href="/worlds" className="link-underline self-center text-sm font-semibold text-mist-100">
          Newly confirmed worlds
        </Link>
      </div>
    </div>
  );
}
