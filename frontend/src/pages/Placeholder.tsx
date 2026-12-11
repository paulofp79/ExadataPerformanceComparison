export default function Placeholder({ title, milestone }: { title: string; milestone: string }) {
  return (
    <section className="page">
      <h1>{title}</h1>
      <p className="muted">This page arrives in milestone {milestone}.</p>
    </section>
  );
}
