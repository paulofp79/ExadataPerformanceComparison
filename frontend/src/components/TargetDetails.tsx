import { ACCESS_LABELS, TargetInfo } from "../api/client";
import { cellsText, racText } from "../lib/format";

/** What a probe found: version, instance, host, RAC, cells, and the privilege checks. */
export default function TargetDetails({ info }: { info: TargetInfo }) {
  return (
    <div className="details">
      <dl className="facts">
        <dt>Database</dt>
        <dd>
          {info.db_name} · {info.version}
        </dd>
        <dt>Instance / host</dt>
        <dd>
          {info.instance} on {info.host}
        </dd>
        <dt>Cluster</dt>
        <dd>{racText(info.rac_instances)}</dd>
        <dt>Storage cells</dt>
        <dd>{cellsText(info.cells, info.cell_version)}</dd>
        {info.cell_model && (
          <>
            <dt>Cell model</dt>
            <dd>{info.cell_model.replace(/^Oracle Corporation ORACLE SERVER /, "")}</dd>
          </>
        )}
        <dt>statistics_level</dt>
        <dd>{info.statistics_level ?? "unknown"}</dd>
        <dt>Connected as</dt>
        <dd>
          {info.user}
          {info.sysdba ? " (SYSDBA)" : ""}
        </dd>
      </dl>
      <ul className="access" aria-label="Privilege checks">
        {Object.entries(info.access).map(([k, ok]) => (
          <li key={k} className={ok ? "ok" : "no"}>
            <span aria-hidden>{ok ? "✓" : "✗"}</span> {ACCESS_LABELS[k] ?? k}
          </li>
        ))}
      </ul>
      {info.warnings.length > 0 && (
        <ul className="warnings">
          {info.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
