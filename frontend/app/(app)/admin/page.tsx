import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Notice, Panel } from "@/components/ui";
import { api, type AdminOverview, type Result } from "@/lib/api";
import { ago } from "@/lib/format";

export const metadata: Metadata = { title: "Admin", robots: { index: false } };

// The (app) layout already streams this inside Suspense, so the check can run before anything renders.
export default async function AdminPage() {
  const res = await api<AdminOverview>("/api/v1/admin/overview");
  if (!res.ok && res.status === 403) notFound(); // non-admins don't learn the page exists
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Admin</h1>
        <p className="text-muted">Admins only. Accounts and data-pipeline health. Roles are managed from the server with <code>python -m app.admin</code>.</p>
      </div>
      <Overview res={res} />
    </div>
  );
}

function Overview({ res }: { res: Result<AdminOverview> }) {
  if (!res.ok) return <Notice>Couldn&apos;t load the admin overview: {res.error}</Notice>;
  const { users, pipeline } = res.data;

  return (
    <>
      <Panel title="Data pipeline">
        <div className="grid gap-3 p-3 sm:grid-cols-3">
          {pipeline.map((p) => (
            <div key={p.market} className="rounded border border-line p-3">
              <div className="flex items-baseline justify-between">
                <span className="font-semibold">{p.market}</span>
                <span className={`num text-xs ${p.errors_24h ? "text-down" : "text-up"}`}>
                  {p.errors_24h ? `${p.errors_24h} errors / 24h` : "No errors / 24h"}
                </span>
              </div>
              <p className="mt-1 text-xs text-muted">
                {p.instruments} instruments · last good fetch {p.last_ok_at ? ago(p.last_ok_at) : "never"}
              </p>
              {p.recent_errors.length > 0 && (
                <ul className="mt-2 space-y-0.5 text-xs text-down">
                  {p.recent_errors.map((e) => <li key={e.symbol + e.at}>{e.symbol} · {ago(e.at)}</li>)}
                </ul>
              )}
            </div>
          ))}
        </div>
      </Panel>

      <Panel title={`Accounts (${users.length})`}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted">
              <tr><th className="px-3 py-2">Name</th><th className="px-3 py-2">Email</th><th className="px-3 py-2">Role</th>
                <th className="px-3 py-2">Signed in on</th><th className="px-3 py-2">Joined</th></tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-t border-line">
                  <td className="px-3 py-2">{u.name}</td>
                  <td className="px-3 py-2">{u.email}</td>
                  <td className="px-3 py-2">
                    {u.role === "super_admin" ? <span className="text-accent">Super admin</span>
                      : u.role === "admin" ? <span className="text-accent">Admin · 2-step</span> : "User"}
                  </td>
                  <td className="num px-3 py-2">{u.live_sessions} device{u.live_sessions === 1 ? "" : "s"}</td>
                  <td className="px-3 py-2 text-muted">{ago(u.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}
