import { Link } from "react-router-dom";
import { Status, TARGETS } from "../api/client";
import ParamTable from "../components/ParamTable";
import TargetDetails from "../components/TargetDetails";
import { SIDE_LONG } from "../lib/theme";

export default function Home({ status }: { status: Status }) {
  return (
    <section className="page">
      <h1>Overview</h1>
      <p className="muted">
        Both sides are connected{status.demo ? " to demo data" : ""}. Next: <Link to="/setup">create the test table</Link>{" "}
        on both, then <Link to="/run">run a query</Link> and <Link to="/compare">compare</Link>.
      </p>
      <div className="cards2">
        {TARGETS.map((t) => {
          const info = status.targets[t].info!;
          return (
            <section key={t} className={`card target-card ${t}`}>
              <h2>
                <i className={`sw ${t}`} /> {SIDE_LONG[t]}
              </h2>
              <p className="ok-line">
                {info.user}@{info.dsn}
              </p>
              <TargetDetails info={info} />
            </section>
          );
        })}
      </div>
      <ParamTable />
    </section>
  );
}
