import { ShieldOff } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";
import { EmptyState, PageHeader } from "../ui";

/** A route that needs a permission: others see an explanation instead of the page (the API refuses them as well). */
export default function RequirePermission({ permission, children }) {
  const { can } = useAuth();
  if (can(permission)) return children;
  return (
    <div>
      <PageHeader title="Not allowed" />
      <EmptyState icon={ShieldOff} title="Your role cannot open this page" className="py-16">Ask an administrator if you need access.</EmptyState>
    </div>
  );
}
