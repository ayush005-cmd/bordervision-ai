import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";

// Lines of one video: loads them, and wraps create/update/delete so the list stays in sync
// with what the server accepted (the server is the validator).
export function useLines(ownerId, scope = "video") {
  const camera = scope === "camera";
  const [lines, setLines] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setLines([]);
    setError(null);
    setLoading(true);
    (camera ? api.listCameraLines : api.listLines)(ownerId)
      .then((list) => !cancelled && setLines(list))
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [ownerId, camera]);

  const create = useCallback(
    async (line) => {
      const created = await (camera ? api.createCameraLine : api.createLine)(ownerId, line); // throws ApiError with the server's message
      setLines((prev) => [...prev, created]);
      return created;
    },
    [ownerId, camera]
  );

  const update = useCallback(async (id, changes) => {
    const updated = await api.updateLine(id, changes);
    setLines((prev) => prev.map((z) => (z.id === id ? updated : z)));
    return updated;
  }, []);

  const remove = useCallback(async (id) => {
    await api.deleteLine(id);
    setLines((prev) => prev.filter((z) => z.id !== id));
  }, []);

  return { lines, loading, error, create, update, remove };
}
