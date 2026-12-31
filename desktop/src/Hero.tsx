import artwork from "./inspector.svg";

export function Hero({ title }: { title: string }) {
  return (
    <header className="masthead">
      <img src={artwork} alt="" draggable={false} />
      <div className="mastheadTitle">
        <h1>{title}</h1>
        <p>Inspect before you execute.</p>
      </div>
    </header>
  );
}
