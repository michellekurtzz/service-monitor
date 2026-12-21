import type { ReactNode } from "react";
import Icon, { type IconName } from "../icons/Icon";

type EmptyStateProps = {
  icon: IconName;
  title: string;
  description: string;
  action?: ReactNode;
  compact?: boolean;
};

export default function EmptyState({
  icon,
  title,
  description,
  action,
  compact = false,
}: EmptyStateProps) {
  return (
    <div className={`empty-state${compact ? " empty-state--compact" : ""}`}>
      <span className="empty-state-icon">
        <Icon name={icon} size={21} />
      </span>
      <div className="empty-state-copy">
        <h3>{title}</h3>
        <p>{description}</p>
        {action && <div className="empty-state-action">{action}</div>}
      </div>
    </div>
  );
}
