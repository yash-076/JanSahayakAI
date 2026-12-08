export default function TrendChart({
  data,
  receivedLabel = "Received",
  resolvedLabel = "Resolved",
}) {
  const width = 700,
    height = 220,
    padding = 28,
    max = Math.max(1, ...data.map((r) => Math.max(r.received, r.resolved))),
    x = (i) =>
      padding + (i * (width - 2 * padding)) / Math.max(data.length - 1, 1),
    y = (v) => height - padding - (v * (height - 2 * padding)) / max;
  const line = (key) =>
    data.map((row, i) => `${x(i)},${y(row[key])}`).join(" ");
  return (
    <div className="trend-chart">
      <div className="chart-legend">
        <span>
          <i className="legend-received" />
          {receivedLabel}
        </span>
        <span>
          <i className="legend-resolved" />
          {resolvedLabel}
        </span>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${receivedLabel} and ${resolvedLabel} tasks over time`}
      >
        <title>Daily task arrivals and closures</title>
        {[0, 0.5, 1].map((r) => (
          <g key={r}>
            <line
              x1={padding}
              x2={width - padding}
              y1={y(max * r)}
              y2={y(max * r)}
              stroke="#e8edeb"
            />
            <text
              x={padding - 8}
              y={y(max * r) + 4}
              textAnchor="end"
              fill="#697671"
              fontSize="12"
            >
              {Math.round(max * r)}
            </text>
          </g>
        ))}
        <polyline
          points={line("received")}
          fill="none"
          stroke="#18715b"
          strokeWidth="3"
          strokeLinejoin="round"
        />
        <polyline
          points={line("resolved")}
          fill="none"
          stroke="#c59b59"
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeDasharray="5 4"
        />
        {data.map((row, i) => (
          <circle
            key={row.date}
            cx={x(i)}
            cy={y(row.received)}
            r={3}
            fill="#18715b"
          >
            <title>
              {row.date}: {row.received} received, {row.resolved} resolved
            </title>
          </circle>
        ))}
      </svg>
      <div className="chart-dates">
        <span>{data[0]?.date}</span>
        <span>{data.at(-1)?.date}</span>
      </div>
      <details className="chart-data">
        <summary>View accessible data table</summary>
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>{receivedLabel}</th>
              <th>{resolvedLabel}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.date}>
                <td>{row.date}</td>
                <td>{row.received}</td>
                <td>{row.resolved}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
