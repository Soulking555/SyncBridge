import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { QueryState } from "../components/QueryState";
import { StatusBadge } from "../components/StatusBadge";

export function ServicesPage() {
  const health = useQuery({ queryKey: ["services"], queryFn: api.services, refetchInterval: 5000 });
  return (
    <>
      <h1>Service health</h1>
      <p className="muted">Checked every 5 seconds.</p>
      <QueryState query={health}>
        {(data) => (
          <table>
            <caption className="visually-hidden">Health of every part</caption>
            <thead>
              <tr>
                <th scope="col">Part</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.services.map((service) => (
                <tr key={service.name}>
                  <td>{service.name}</td>
                  <td>
                    <StatusBadge status={service.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </QueryState>
    </>
  );
}
