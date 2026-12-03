import React from "react";
import { Link, useLocation } from "react-router-dom";
import { MessageSquare, Users, Compass, User } from "lucide-react";
import { cn } from "@/lib/utils";
import { useEdenStore } from "~/store/useEdenStore";
import { UnreadCountBadge } from "@/components/ui/UnreadCountBadge";

export function MobileNav() {
  const location = useLocation();
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);
  const unreadCounts = useEdenStore((state) => state.unreadCounts);
  const totalUnreadCount = Object.values(unreadCounts).reduce((sum, count) => sum + count, 0);

  const menuItems = [
    { icon: MessageSquare, label: "聊天", path: "/chatroom" },
    { icon: Users, label: "AI", path: "/agents" },
    { icon: Compass, label: "发现", path: "/timeline" },
    { icon: User, label: "我的", path: "/mine" },
  ];

  return (
    <nav 
      className="h-[72px] flex items-center justify-around px-2 border-t fixed bottom-0 left-0 right-0 z-50 md:hidden pb-2"
      style={{ 
        backgroundColor: 'var(--color-background)',
        borderTopColor: 'var(--color-border)',
      }}
    >
      {menuItems.map((item) => (
        <MobileNavItem 
          key={item.path} 
          item={item} 
          isActive={location.pathname === item.path} 
          totalUnreadCount={totalUnreadCount}
          onClick={() => {
            if (item.path === "/chatroom") {
              setActiveSessionId(null);
            }
          }}
        />
      ))}
    </nav>
  );
}

function MobileNavItem({ item, isActive, onClick, totalUnreadCount }) {
  return (
    <Link to={item.path} onClick={onClick} className="flex-1 flex flex-col items-center justify-center py-1">
      <div
        className={cn(
          "p-1.5 rounded-xl transition-all duration-300 relative",
          isActive ? "bg-[var(--color-primary)]/15" : ""
        )}
        style={{
          color: isActive ? 'var(--color-primary)' : 'var(--color-muted-foreground)',
        }}
      >
        <item.icon className="h-5 w-5" />
        {item.path === "/chatroom" && totalUnreadCount > 0 && (
          <UnreadCountBadge
            count={totalUnreadCount}
            className="absolute -top-1.5 -right-1.5 z-10"
          />
        )}
      </div>
      <span
        className="text-[11px] font-semibold mt-0.5 transition-colors duration-300"
        style={{
          color: isActive ? 'var(--color-primary)' : 'var(--color-muted-foreground)',
        }}
      >
        {item.label}
      </span>
    </Link>
  );
}
