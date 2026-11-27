import { useState, useEffect } from "react";

export default function App() {
  const [status, setStatus] = useState<string>("connecting...");

  useEffect(() => {
    fetch("/api/v1/health")
      .then((r) => r.json())
      .then((d) => setStatus(`${d.service}: ${d.status}`))
      .catch(() => setStatus("backend unavailable"));
  }, []);

  return (
    <div>
      <h1>AI Autonomous Production Recovery</h1>
      <p>Backend status: {status}</p>
    </div>
  );
}
