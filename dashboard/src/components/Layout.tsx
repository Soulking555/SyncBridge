import { useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api } from "../api";
import { useOperator } from "../auth";
import { ME } from "../queryClient";

const LINKS = [
  { to: "/", label: "Overview", end: true },
  { to: "/workflows", label: "Orders" },
  { to: "/failed-messages", label: "Failed messages" },
  { to: "/services", label: "Services" },
  { to: "/demo", label: "Demo order" },
];

export function Layout() {
  const operator = useOperator();
  const client = useQueryClient();
  const navigate = useNavigate();

  async function signOut() {
    try {
      await api.logout();
    } finally {
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== ME[0] });
      client.setQueryData(ME, null);
      navigate("/login", { replace: true });
    }
  }

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top">
        <span className="brand">SyncBridge</span>
        <nav aria-label="Main">
          <ul>
            {LINKS.map((link) => (
              <li key={link.to}>
                <NavLink to={link.to} end={link.end}>
                  {link.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <span className="who">
          {operator.data?.username}
          <button type="button" onClick={signOut}>
            Sign out
          </button>
        </span>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </>
  );
}
