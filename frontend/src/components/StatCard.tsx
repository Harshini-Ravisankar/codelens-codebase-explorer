interface StatCardProps {
  label: string;
  value: string | number;
  detail?: string;
  tone?: "teal" | "blue" | "amber";
}

export default function StatCard({ label, value, detail, tone = "teal" }: StatCardProps) {
  return (
    <div className="stat-card">
      <div className={`stat-accent stat-accent-${tone}`} />
      <div>
        <p className="stat-label">{label}</p>
        <p className="stat-value">{value}</p>
        {detail && <p className="stat-detail">{detail}</p>}
      </div>
    </div>
  );
}
