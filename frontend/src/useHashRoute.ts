import { useEffect, useState } from "react";
import { DEFAULT_MODULE } from "./navigation";

function current(): string {
  const raw = window.location.hash.replace(/^#\/?/, "");
  return raw || DEFAULT_MODULE;
}

export function useHashRoute(): [string, (id: string) => void] {
  const [route, setRoute] = useState(current);
  useEffect(() => {
    const onChange = () => setRoute(current());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  const navigate = (id: string) => {
    window.location.hash = `/${id}`;
    setRoute(id);
  };
  return [route, navigate];
}
