import { Hourglass } from "lucide-react";
import { EmptyState, PageHeader } from "../components/ui";

// Honest empty state for pages whose feature is not built yet.
export default function PlaceholderPage({ title, description, milestone }) {
  return (
    <div>
      <PageHeader title={title} description={description} />
      <EmptyState icon={Hourglass} title="Not implemented yet" className="py-16">
        {milestone && milestone !== "-" ? <>Planned for a later milestone ({milestone}).</> : "This page does not exist."}
      </EmptyState>
    </div>
  );
}
