// Sign-in form. Users are created with `python -m api.create_user` (see docker-compose.yml).
import { signIn } from "./actions";
import { redirect } from "next/navigation";
import { loginEnabled } from "@/lib/api";

export const dynamic = "force-dynamic";

const input =
  "h-9 w-full rounded-md border border-line bg-surface px-2 text-sm text-ink focus:outline-2 focus:outline-accent";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  if (!loginEnabled) redirect("/");
  const failed = Boolean((await searchParams).error);
  return (
    <form
      action={signIn}
      className="mx-auto mt-16 max-w-sm space-y-4 rounded-lg border border-line bg-surface p-6"
    >
      <h1 className="text-xl font-semibold tracking-tight">Sign in</h1>
      {failed ? (
        <p role="alert" className="text-sm">
          Wrong email or password, or too many attempts. Try again in a few minutes.
        </p>
      ) : null}
      <label className="block space-y-1 text-xs text-ink-2">
        Email
        <input type="email" name="email" required autoComplete="username" className={input} />
      </label>
      <label className="block space-y-1 text-xs text-ink-2">
        Password
        <input
          type="password"
          name="password"
          required
          autoComplete="current-password"
          className={input}
        />
      </label>
      <button
        type="submit"
        className="h-9 w-full rounded-md bg-accent px-3 text-sm font-medium text-accent-ink"
      >
        Sign in
      </button>
    </form>
  );
}
