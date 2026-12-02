import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";

// Zones of one video: loads them, and wraps create/update/delete so the list stays in sync
// with what the server accepted (the server is the validator).
export function useZones(ownerId, scope = "video") {
  const camera = scope === "camera";
  const [zones, setZones] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setZones([]);
    setError(null);
    setLoading(true);
    (camera ? api.listCameraZones : api.listZones)(ownerId)
      .then((list) => !cancelled && setZones(list))
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [ownerId, camera]);

  const create = useCallback(
    async (zone) => {
      const created = await (camera ? api.createCameraZone : api.createZone)(ownerId, zone); // throws ApiError with the server's message
      setZones((prev) => [...prev, created]);
      return created;
    },
    [ownerId, camera]
  );

  const update = useCallback(async (id, changes) => {
    const updated = await api.updateZone(id, changes);
    setZones((prev) => prev.map((z) => (z.id === id ? updated : z)));
    return updated;
  }, []);

  const remove = useCallback(async (id) => {
    await api.deleteZone(id);
    setZones((prev) => prev.filter((z) => z.id !== id));
  }, []);

  return { zones, loading, error, create, update, remove };
}
